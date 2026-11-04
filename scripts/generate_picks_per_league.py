"""Genera picks (candidatos EV>0) para fixtures de HOY usando el sistema
de 29 ligas (scripts/predict_per_league.py) + cuotas reales ya ingeridas
con scripts/ingest_live_odds.py.

ADVERTENCIA (no cosmetica, ver scripts/generate_picks.py del pipeline
viejo, reports/21/25 del proyecto original): la MISMA regla de seleccion
(EV>0 sobre cuota cruda = p_modelo * cuota - 1) tuvo ROI NEGATIVO en el
backtest walk-forward de ese pipeline, en los 3 mercados:
    - 1X2 (goles): -12.61% (n=26,191 apuestas)
    - Corners Over/Under: -4.91% (n=10,604 partidos)
    - Cards Over/Under: -2.99%/-2.49% (CI 95% bootstrap enteramente negativo)
Un "pick" de este script es "el modelo cree tener ventaja aca", NO "esto
es rentable". Nuestros modelos por liga son DISTINTOS (entrenados y
calibrados por separado, no el pool compartido viejo), pero no hay
evidencia todavia de que el patron cambie -- por eso este script loguea
cada corrida en picks_log/ para medir el ROI REAL hacia adelante
(scripts/settle_picks.py, una vez que los partidos se jueguen), en vez de
asumir nada.

Uso:
    python scripts/generate_picks_per_league.py --date 2026-10-23
"""

import argparse
import json
from datetime import datetime
from pathlib import Path

import duckdb

from scripts.predict_per_league import LEAGUE_REGISTRY, predict_match
from scripts.lima_day import lima_day_window
from scripts.telegram_notify import MissingTelegramConfigError, build_daily_summary, send_message

REPO_ROOT = Path(__file__).resolve().parents[1]
DB_PATH = REPO_ROOT / "data" / "football.duckdb"
PICKS_LOG_DIR = REPO_ROOT / "picks_log"

CORNERS_TOTAL_LINES = [6.5, 7.5, 8.5, 9.5, 10.5, 11.5, 12.5, 13.5]
CARDS_TOTAL_LINES = [1.5, 2.5, 3.5, 4.5, 5.5, 6.5]

# Decision 2026-10-26: 1X2 (goles) queda DESACTIVADO globalmente para la
# generacion de picks en vivo. Acumulado real de 4 dias (462 picks,
# picks_log/performance_summary.json): 1X2 ROI -7.48% (n=157), el peor de
# los 3 mercados junto a Cards, y el "draw" que domina el volumen esta en
# -43.26%. El foco pasa a Corners (+0.22% acumulado, casi breakeven) y
# Cards. No se borran los overrides de 1X2 por liga (exclude_1x2_sides) por
# si se reactiva el mercado mas adelante con mas evidencia.
DISABLE_1X2 = True

BACKTEST_ROI_WARNING = {
    "1X2 (goles)": "-12.61% ROI a staking plano (pipeline original, n=26,191 apuestas)",
    "Corners Over/Under": "-4.91% ROI a staking plano (pipeline original, n=10,604 partidos)",
    "Cards Over/Under": "-2.99%/-2.49% ROI, CI 95% bootstrap enteramente negativo (pipeline original)",
}

# Exclusiones de seleccion especificas por liga, encontradas en el proceso
# "liga por liga" (backtest sin leakage, validado en ventanas disjuntas --
# ver picks_log/DIAGNOSTICO_<LIGA>_<ID>.md de cada liga para el detalle).
# No tocar sin la misma validacion (2-3 ventanas disjuntas, ver
# picks_log/DIAGNOSTICO_LA_LIGA_564.md "Leccion metodologica").
LEAGUE_SELECTION_OVERRIDES: dict[int, dict] = {
    9: {  # Championship (Inglaterra) -- picks_log/DIAGNOSTICO_CHAMPIONSHIP_9.md
        "exclude_markets": {"Corners Over/Under"},  # negativo en 3 ventanas disjuntas, ambos lados
        "exclude_1x2_sides": {"away"},  # negativo en las 2 ventanas con cuota 1X2 disponible
    },
    72: {  # Eredivisie (Holanda) -- picks_log/DIAGNOSTICO_EREDIVISIE_72.md
        # Corners y 1X2 (goles) negativos en pooled en TODAS las ventanas
        # disponibles (3 para Corners, 2 para 1X2) y en todos los
        # lados/sublados; ninguna de las 4 features prestadas de la
        # Ronda 2 los rescata. No se excluye un lado especifico de 1X2
        # porque home/draw/away fueron los 3 negativos en ambas ventanas.
        "exclude_markets": {"Corners Over/Under", "1X2 (goles)"},
    },
    82: {  # Bundesliga (Alemania) -- picks_log/DIAGNOSTICO_BUNDESLIGA_82.md
        # Mismo patron que Eredivisie: Corners y 1X2 (goles) negativos en
        # pooled en todas las ventanas disponibles, sin un lado estable;
        # las 4 features prestadas de la Ronda 2 no rescatan nada (varias
        # empeoran notablemente). Cards sin cambios (la regla global
        # "solo Under" ya deja esta liga cerca de breakeven).
        "exclude_markets": {"Corners Over/Under", "1X2 (goles)"},
    },
    208: {  # Pro League / Belgica -- picks_log/DIAGNOSTICO_PROLEAGUE_208.md
        # Mismo patron que Eredivisie/Bundesliga: 1X2 negativo en los 3
        # lados en ambas ventanas; Corners inconsistente entre ventanas
        # (positivo solo en 1 de 3) y la mas reciente sigue muy negativa
        # incluso con las 4 features de la Ronda 2. Cards sin cambios
        # (solo 1 ventana de cuota; una mejora con "tiros bloqueados" es
        # prometedora pero no validada).
        "exclude_markets": {"Corners Over/Under", "1X2 (goles)"},
    },
    271: {  # Superliga / Dinamarca -- picks_log/DIAGNOSTICO_SUPERLIGA_271.md
        # 1X2: los 3 lados negativos en ambas ventanas con cuota -> se
        # excluye el mercado completo, igual que 72/82/208. Corners: a
        # diferencia de esas 3 ligas, aqui SI hay un lado estable --
        # "Over" perdio fuerte en las 3 ventanas (-19.35%, -7.22%,
        # -19.41%) mientras "Under" quedo cerca de breakeven en las 3
        # (-4.80%, -4.06%, -0.65%) -- por eso solo se excluye el lado
        # Over, no el mercado completo.
        "exclude_markets": {"1X2 (goles)"},
        "exclude_corners_sides": {"over"},
    },
    292: {  # Veikkausliiga / Finlandia -- picks_log/DIAGNOSTICO_VEIKKAUSLIIGA_292.md
        # Mismo patron que 72/82/208: Corners sin ningun lado estable en
        # las 3 ventanas ("Over" se invierte de +18.49% a muy negativo;
        # "Under" negativo sin magnitud estable) y 1X2 negativo pooled en
        # ambas ventanas sin lado estable. Las 4 features de la Ronda 2
        # no rescatan nada. Cards no genera picks EV>0 en el periodo
        # evaluado, con o sin features -- no aplica ningun cambio ahi.
        "exclude_markets": {"Corners Over/Under", "1X2 (goles)"},
    },
    301: {  # Ligue 1 / Francia -- picks_log/DIAGNOSTICO_LIGUE1_301.md
        # Corners: Over negativo en las 3 ventanas y Under tambien
        # negativo (-8.09%/-3.84%/-2.31%); el scan de lineas 2026-10-28
        # no encontro ninguna linea/combo Under positiva en las 3
        # ventanas. Sin linea positiva validada, se excluye Corners entero.
        # 1X2: "home" es la UNICA senal
        # positiva real y consistente encontrada en todo el proceso
        # hasta ahora (+4.06%, +3.52% en las 2 ventanas con cuota) --
        # se restringe 1X2 a servir solo ese lado, excluyendo draw
        # (se invierte violentamente) y away (negativo en ambas).
        "exclude_markets": {"Corners Over/Under"},
        "exclude_1x2_sides": {"draw", "away"},
    },
    345: {  # Besta deild / Islandia -- picks_log/DIAGNOSTICO_BESTADEILD_345.md
        # Corners: pooled negativo en las 3 ventanas, sin lado estable
        # (Over mejora con el tiempo pero no llega a consolidar
        # positivo) -> se excluye el mercado completo. 1X2: "away"
        # negativo y extremadamente estable (-34.25%, -33.14%),
        # identico en las 4 variantes de la Ronda 2 -> se excluye solo
        # ese lado, home/draw se mantienen sin evidencia de sesgo.
        "exclude_markets": {"Corners Over/Under"},
        "exclude_1x2_sides": {"away"},
    },
    384: {  # Serie A / Italia -- picks_log/DIAGNOSTICO_SERIEA_384.md
        # Corners: "Over" negativo y consistente en las 3 ventanas
        # (-18.52%, -16.14%, -12.04%) -> se excluye solo ese lado;
        # "Under" se mantiene (positivo 2/3 veces, sin evidencia
        # suficiente para excluirlo). 1X2: los 3 lados negativos en
        # ambas ventanas con cuota -> se excluye el mercado completo.
        # Nota: "crosses" (Ronda 2) mejoro el ROI pooled de Corners en
        # ambas ventanas, pero el lado que se beneficia se invierte
        # entre ventanas -- descartado por inconsistencia, ver
        # picks_log/DIAGNOSTICO_SERIEA_384.md.
        # XI/alineacion titular (2026-10-29): sweep de 18 configs (6
        # half-lives x 3 presets LightGBM) sobre Corners encontro que la
        # linea 10.5 Under es positiva en las 3 ventanas en el 100% de
        # los half-lives con el preset "reg" (6/6) -- la robustez cruzada
        # mas alta del proyecto (supera el 6/8 de Noruega/444). 3 de 5
        # bootstraps (10k resamples) no tocan cero; se eligio hl=90 (el
        # mas limpio, CI=[+1.00%,+16.39%], n=491, roi=+8.73%). Ablacion
        # confirma que sin XI esta linea fallaba solo en W2 (-5.61%) y
        # XI la rescata en los 6 half-lives sin excepcion, solo con el
        # preset "reg" (no con "default", sin regularizar). Retrain
        # aplicado via scripts/train_serie_a_production.py
        # (build_corners_rows_with_xi) + corners_builder actualizado en
        # scripts/predict_per_league.py. Detalle completo en
        # picks_log/DIAGNOSTICO_SERIEA_384.md.
        "exclude_markets": {"1X2 (goles)"},
        "exclude_corners_sides": {"over"},
        "corners_lines_allowed": {10.5},
    },
    444: {  # Eliteserien / Noruega -- picks_log/DIAGNOSTICO_ELITESERIEN_444.md
        # Corners: "Over" negativo y empeorando en las 3 ventanas
        # (-1.08%, -8.69%, -14.16%), confirmado con las 4 features de
        # la Ronda 2 (SOT lo empeora aun mas) -> se excluye ese lado.
        # Round-2 deep dive (2026-10-27): busqueda de linea sobre
        # "Under" encontro que la linea 7.5 SOLA es positiva en las 3
        # ventanas sin excepcion con el half_life de produccion (180):
        # +15.42%/+48.60%/+18.32% (n=57/41/138) -- y esto se repite en
        # 6 de 8 half-lives probados (20-250) y en 2+ half-lives del
        # builder "passes" (Ligue1/301), no es un acierto de una sola
        # config. El bootstrap de la config de produccion queda al
        # borde (IC 95% [-1.72%, +48.39%], apenas toca cero) pero la
        # robustez cruzada de half-life es mucho mayor que cualquier
        # otro hallazgo de linea del proyecto (Uruguay/770, China/989)
        # -- aplicado con esta salvedad explicita, vigilar de cerca en
        # settlement real. 1X2: draw y home severamente negativos en
        # ambas ventanas; "away" solo es "la menos mala" (+0.01%/
        # -5.29%, no una senal positiva real como la de Ligue1/301) ->
        # se excluye el mercado completo.
        "exclude_corners_sides": {"over"},
        "corners_lines_allowed": {7.5},
        "exclude_markets": {"1X2 (goles)"},
    },
    462: {  # Liga Portugal -- picks_log/DIAGNOSTICO_LIGAPORTUGAL_462.md
        # Corners: la señal se invierte por completo entre ventanas
        # (-8.30%, +4.54%, -15.00% pooled), sin lado estable, y las 2
        # features prestadas aplicables (SOT, crosses) no corrigen la
        # inversión -> se excluye el mercado completo. 1X2: los 3 lados
        # severamente negativos en ambas ventanas, ni siquiera "home"
        # (el menos malo) se acerca a breakeven -> se excluye tambien.
        "exclude_markets": {"Corners Over/Under", "1X2 (goles)"},
    },
    567: {  # La Liga 2 -- picks_log/DIAGNOSTICO_LALIGA2_567.md
        # Corners: "Over" negativo en las 3 ventanas (magnitud variable
        # pero sin excepcion), no mejora con la feature de crosses ->
        # se excluye solo ese lado. 1X2: "away" negativo y severo en
        # ambas ventanas -> se excluye solo ese lado; home/draw se
        # mantienen (sin evidencia suficiente de sesgo).
        "exclude_corners_sides": {"over"},
        "exclude_1x2_sides": {"away"},
    },
    573: {  # Allsvenskan / Suecia -- picks_log/DIAGNOSTICO_ALLSVENSKAN_573.md
        # Corners: Under negativo en las 3 ventanas; Over mixto y ninguna
        # linea/combo del baseline fue positiva en las 3. Los candidatos
        # de busqueda multiconfiguracion dieron IC bootstrap cruzando cero
        # y ninguno usa el modelo de produccion (HL=120, features genericas).
        # Se excluye Corners completo por falta de lado/linea validado.
        # 1X2: "draw" negativo en las 2 ventanas con cuota (-58.29%,
        # -7.26%) -> se excluye; "home" y "away" se mantienen, ambos
        # positivos en ambas ventanas (igual que Ligue1/301 pero con 2
        # lados positivos en vez de 1). Cards sin picks EV>0 en ninguna
        # ventana -- no aplica cambio ahi.
        "exclude_markets": {"Corners Over/Under"},
        "exclude_1x2_sides": {"draw"},
    },
    600: {  # Super Lig / Turquia -- picks_log/DIAGNOSTICO_SUPERLIG_600.md
        # Corners: ambos lados negativos en las 3 ventanas disjuntas sin
        # excepcion (Over -9.39%/-5.03%/-3.24%, Under -2.67%/-5.24%/
        # -5.63%) -> se excluye el mercado completo. 1X2: los 3 lados
        # severamente negativos en ambas ventanas con cuota (home entre
        # -58% y -61%, draw entre -31% y -43%, away entre -30% y -32%) --
        # la exclusion de mercado completo mas severa del proyecto hasta
        # ahora -> se excluye tambien. Ninguna de las 4 features
        # prestadas de la Ronda 2 rescata nada (SOT y crosses empeoran
        # Corners en al menos una ventana). Cards sin cambios (solo 1
        # ventana con muestra, n=89, insuficiente para decidir).
        "exclude_markets": {"Corners Over/Under", "1X2 (goles)"},
    },
    636: {  # Argentina -- picks_log/DIAGNOSTICO_ARGENTINA_636.md
        # Corners: "Under" negativo en las 3 ventanas sin excepcion
        # (-6.09%/-5.65%/-1.05%) -> se excluye. "Over" es mixto (+1.00%
        # en la ventana mas pequena, pero -15.21%/-21.44% en las 2
        # grandes) -- no cumple el criterio de "negativo en TODAS las
        # ventanas", se mantiene (SOT prestada de La Liga2/567 lo
        # mejora en ambas ventanas grandes sin rescatarlo a positivo,
        # no cambia la decision). 1X2: "away" negativo en ambas
        # ventanas con cuota (-21.37%/-0.57%) -> se excluye; "home"
        # positivo en ambas (+3.83%/+8.70%) y "draw" inconsistente se
        # mantienen. Cards sin cambios (solo 1 ventana con odds).
        # 2026-10-30 (auditoria a cuota 1xbet, re-entreno anual,
        # picks_log/DIAGNOSTICO_AUDITORIA_PRODUCCION_2026-10-30.md): el
        # "Over" que quedaba pierde en las 5 temporadas (-1.5/-34.7/-27.5/
        # -16.4/-14.8%, n=3274, IC95% [-24.4,-8.3]) -> Corners completo fuera.
        "exclude_markets": {"Corners Over/Under"},
        "exclude_corners_sides": {"under"},
        "exclude_1x2_sides": {"away"},
    },
    648: {  # Brasil -- picks_log/DIAGNOSTICO_BRASIL_648.md
        # Corners: ningun lado estable -- Over y Under invierten de
        # signo COMPLETAMENTE entre ventanas (Over +0.09%/+1.62%/
        # -18.94%, Under -6.83%/-7.43%/+5.01%), confirmado sin rescate
        # con SOT/crosses (Ronda 2, ambas reproducen la misma
        # inversion) -> se excluye el mercado completo. 1X2: los 3
        # lados negativos en ambas ventanas con cuota (home -3.41%/
        # -9.36%, draw -15.27%/-12.12%, away -17.90%/-22.95%) -> se
        # excluye tambien. Cards sin cambios (solo 1 ventana con
        # odds, n=557).
        "exclude_markets": {"Corners Over/Under", "1X2 (goles)"},
    },
    651: {  # Serie B / Brasil -- picks_log/DIAGNOSTICO_SERIEB_651.md
        # Corners: "Over" negativo en las 3 ventanas sin excepcion
        # (-12.72%/-7.58%/-2.65%) -> se excluye, confirmado sin rescate
        # con SOT/crosses (Ronda 2). "Under" mixto (negativo 2/3,
        # positivo en la mas reciente), tampoco se estabiliza con la
        # Ronda 2 -> se mantiene. Escaneo sistematico 2026-10-28
        # (tecnica de Uruguay/770, China/989, Noruega/444): busqueda de
        # linea sobre "Under" encontro que la linea 12.5 SOLA es
        # positiva en las 3 ventanas sin excepcion (+2.38%/+9.92%/
        # +6.15%, n=38/124/129) -- pooled n=291, roi=+7.26%, bootstrap
        # 95% CI=[+1.24%, +13.00%] (NO cruza cero, limpio). 1X2: "away"
        # negativo y consistente en ambas ventanas con cuota (-15.18%/
        # -14.78%) -> se excluye; "home" positivo en ambas pero con
        # muestra minuscula (n=17, n=51) y "draw" inconsistente se
        # mantienen. Cards sin cambios (solo 1 ventana con odds, n=211).
        "exclude_corners_sides": {"over"},
        "corners_lines_allowed": {12.5},
        "exclude_1x2_sides": {"away"},
    },
    663: {  # Chile -- picks_log/DIAGNOSTICO_CHILE_663.md
        # Corners: ambos lados negativos en las 3 ventanas sin
        # excepcion (Over -7.18%/-1.73%/-19.54%, Under -6.67%/-10.97%/
        # -5.40%), confirmado sin rescate con SOT/crosses (Ronda 2) ->
        # se excluye el mercado completo. 1X2: "away" y "home"
        # negativos en ambas ventanas con cuota (away -0.59%/-17.17%,
        # home -59.81%/-7.75%, muestra pequena) -> se excluyen ambos;
        # "draw" se mantiene (inconsistente, muestra minuscula, sin
        # evidencia de sesgo en ningun sentido -- queda habilitado por
        # exclusion de los otros 2, no por senal positiva propia).
        # Cards sin cambios (nunca genera picks EV>0 en esta liga).
        "exclude_markets": {"Corners Over/Under"},
        "exclude_1x2_sides": {"away", "home"},
    },
    672: {  # BetPlay / Colombia -- picks_log/DIAGNOSTICO_BETPLAY_672.md
        # Corners: Over negativo en las 3 ventanas; Under mixto
        # (-5.64%/-5.66%/+3.16%) y ninguna linea/combo Under fue positiva
        # en el scan de 3 ventanas. Auditoria 1xbet anual: ROI +3.68%,
        # IC95% [-2.5,+9.9], signo mixto por temporada; no valida Under.
        # Sin evidencia positiva estable, se excluye Corners completo.
        # 1X2: "away" y "home"
        # ambos negativos en ambas ventanas con cuota (away -39.75%/
        # -13.04%, home -25.17%/-26.69%, n=56-478) -> se excluyen
        # ambos; "draw" inconsistente se mantiene. Cards sin cambios
        # (muestra infima, n=10).
        "exclude_markets": {"Corners Over/Under"},
        "exclude_1x2_sides": {"away", "home"},
    },
    743: {  # Liga MX / Mexico -- picks_log/DIAGNOSTICO_LIGAMX_743.md
        # Corners: Over negativo en las 3 ventanas; Under mixto
        # (-0.04%/-14.67%/+1.86%) y ninguna linea/combo Under fue positiva
        # en el scan de 3 ventanas. Auditoria 1xbet anual: ROI +3.92%,
        # IC95% [-2.7,+10.4], dos temporadas negativas y tres positivas;
        # el pooled no confirma edge estable. Se excluye Corners completo.
        # 1X2: "draw" negativo en ambas ventanas con
        # cuota (-41.89%/-21.65%) -> se excluye; "home" y "away" se
        # invierten de signo entre ventanas, sin evidencia de sesgo en
        # ningun sentido, se mantienen. Cards sin cambios (solo 1
        # ventana con odds, n=93).
        "exclude_markets": {"Corners Over/Under"},
        "exclude_1x2_sides": {"draw"},
    },
    764: {  # Peru -- picks_log/DIAGNOSTICO_PERU_764.md
        # Corners: "Over" negativo en las 3 ventanas sin excepcion
        # (-3.38%/-9.76%/-18.17%, empeorando) -> se excluye. "Under" no
        # es negativo en 2/3 ventanas (cerca de breakeven en la mas
        # antigua, positivo y mejorando en las 2 recientes) -> se
        # mantiene sin necesidad de Ronda 2. 1X2: los 3 lados negativos
        # en ambas ventanas con cuota (home -47.34%/-16.29%, draw
        # -48.47%/-38.88%, away -27.28%/-11.04%) -> se excluye el
        # mercado completo. Cards sin cambios (nunca genera picks
        # EV>0 en esta liga).
        # XI/alineacion titular (2026-10-29): sweep de 18 configs sobre
        # Corners encontro que la linea 8.5 Under es positiva en las 3
        # ventanas en el 100% de los half-lives (18/18) -- la robustez
        # cruzada mas alta de TODO el proyecto (supera el 6/8 de
        # Noruega/444 y el 6/6 de Serie A/384). 5 de 18 bootstraps no
        # tocan cero; se eligio hl=30/reg2 (el mas limpio,
        # CI=[+3.48%,+32.83%], n=336, roi=+18.09%). Ablacion confirma que
        # sin XI esta linea era NEGATIVA en W0 (-3.80%) y W1 (-2.95%) --
        # XI las da vuelta por completo, preservando W2 (+11.08%->
        # positivo en todas las configs). Retrain aplicado via
        # scripts/train_peru_production.py (build_corners_rows_with_xi) +
        # corners_builder actualizado en scripts/predict_per_league.py.
        # Detalle completo en picks_log/DIAGNOSTICO_PERU_764.md.
        "exclude_corners_sides": {"over"},
        "exclude_markets": {"1X2 (goles)"},
        "corners_lines_allowed": {8.5},
    },
    770: {  # Uruguay -- picks_log/DIAGNOSTICO_URUGUAY_770.md
        # Corners: "Over" negativo en las 3 ventanas sin excepcion
        # (-2.59%/-4.87%/-7.73%, empeorando) -> se excluye. "Under"
        # POSITIVO en las 3 ventanas sin excepcion (+1.53%/+7.18%/
        # +13.47%, mejorando) -> senal genuinamente positiva, se
        # mantiene. 1X2: los 3 lados negativos en ambas ventanas con
        # cuota (home -23.55%/-13.12%, draw -8.65%/-27.08%, away
        # -25.02%/-12.18%) -> se excluye el mercado completo. Cards
        # sin cambios (nunca genera picks EV>0 en esta liga, 21
        # fixtures con cuota en toda la base -- no es problema del
        # modelo, el mercado casi no cubre tarjetas en esta liga).
        #
        # Intento de mejora 2026-10-26/27 (pedido: "mejorar una liga
        # si o si"): se probo (a) barrer corners_form_half_life_days
        # (45/60/90/120/180/250 dias, scripts/experiment_uruguay_corners_halflife.py)
        # -- 120 (el valor de produccion) resulto ser el UNICO que da
        # ROI positivo en las 3 ventanas, ningun otro valor sobrevive;
        # (b) las 2 features prestadas de corners aplicables (SOT de
        # La Liga 2/567, crosses de Argentina/636,
        # scripts/experiment_uruguay_corners_borrowed.py) -- SOT
        # empeora fuerte en las 3 ventanas, crosses da resultado
        # IDENTICO al baseline en W0/W1 (sin cobertura de datos esa
        # tan atras) y empeora levemente en W2 -- ninguna mejora.
        # (c) desglose por LINEA especifica de "Under" SI encontro
        # una mejora real: las lineas 7.5 y 8.5 son las UNICAS
        # positivas en las 3 ventanas sin excepcion (7.5: +3.31%/
        # +15.96%/+24.64%; 8.5: +18.91%/+3.64%/+18.51%), mientras que
        # 9.5-13.5 son mixtas (negativas en al menos 1 ventana cada
        # una) y diluyen el ROI pooled. Restringir a solo 7.5+8.5 sube
        # el ROI en las 3 ventanas sin excepcion: +1.53%->+12.13% (W0),
        # +7.18%->+9.60% (W1), +13.47%->+21.64% (W2) -- se aplica.
        "exclude_corners_sides": {"over"},
        "corners_lines_allowed": {7.5, 8.5},
        "exclude_markets": {"1X2 (goles)"},
    },
    779: {  # MLS -- picks_log/DIAGNOSTICO_MLS_779.md
        # Corners: ningun lado estable en las 3 ventanas (Over
        # +1.82%/-5.44%/-9.67%, Under -2.56%/+0.46%/-3.24%), pooled
        # negativo en las 3, confirmado sin rescate con SOT/crosses
        # (Ronda 2, ambas empeoran "Over") -> se excluye el mercado
        # completo. 1X2: "draw" negativo en ambas ventanas con cuota
        # (-17.56%/-11.29%) -> se excluye; "home" y "away" se
        # invierten de signo entre ventanas, se mantienen. Cards sin
        # cambios (solo 1 ventana con odds, n=67).
        "exclude_markets": {"Corners Over/Under"},
        "exclude_1x2_sides": {"draw"},
    },
    944: {  # Arabia Saudita -- picks_log/DIAGNOSTICO_SAUDI_944.md
        # Corners: sin cambios. Ningun lado es negativo sin excepcion
        # en las 2 ventanas utilizables (Over +2.64%/-1.47%, Under
        # +0.53%/-8.55%, ambos cambian de signo), confirmado sin
        # estabilizar con SOT/crosses (Ronda 2). 1X2: los 3 lados
        # negativos y severos en ambas ventanas con cuota (home
        # -46.28%/-31.68%, draw -12.70%/-24.23%, away -25.32%/-24.68%)
        # -> se excluye el mercado completo. Cards sin cambios
        # (muestra infima en ambas ventanas).
        "exclude_markets": {"1X2 (goles)"},
    },
    968: {  # J1 League / Japon -- picks_log/DIAGNOSTICO_J1LEAGUE_968.md
        # Corners: "Over" negativo en las 3 ventanas sin excepcion
        # (-12.87%/-7.40%/-12.71%), confirmado sin rescate con
        # SOT/crosses (Ronda 2) -> se excluye. "Under" mixto
        # (-8.42%/+13.88%/-1.80%, positivo en la ventana intermedia),
        # SOT/crosses lo muestran negativo pero con una feature ajena
        # al baseline de produccion -> no se excluye. 1X2: "draw"
        # negativo y severo en ambas ventanas con cuota (-29.64%/
        # -34.77%) -> se excluye; "home" y "away" se invierten de
        # signo entre ventanas, se mantienen. Cards sin cambios
        # (nunca genera picks EV>0 en esta liga).
        "exclude_corners_sides": {"over"},
        "exclude_1x2_sides": {"draw"},
    },
    989: {  # China Super League -- picks_log/DIAGNOSTICO_CHINA_989.md
        # Corners (diagnostico original, half_life=30 produccion de
        # entonces): ningun lado individual negativo sin excepcion
        # (Over -16.13%/-12.56%/+5.02%, Under +2.97%/-1.23%/-9.30%),
        # pero el pooled SI es negativo en las 3 ventanas
        # (-5.53%/-4.83%/-7.58%), confirmado sin rescate con crosses
        # (Ronda 2; tiros bloqueados tampoco cambia nada) -> mercado
        # excluido del todo. 1X2: los 3 lados negativos y severos en
        # ambas ventanas con cuota (home -7.85%/-42.16%, draw
        # -15.91%/-12.09%, away -35.91%/-45.08%) -> se excluye (ahora
        # irrelevante, 1X2 esta apagado globalmente). Cards: desierto
        # de datos, solo 43/5029 fixtures con cuota en toda la base,
        # nunca genera picks EV>0 -- no es arreglable con el modelo.
        #
        # Reapertura 2026-10-27 (pedido: "China tiene que mejorar si o
        # si"): busqueda exhaustiva por combinaciones de linea (hasta
        # 5 lineas a la vez, fuerza bruta, ambos lados) con el
        # half_life=30 de produccion de entonces -> CERO combinaciones
        # positivas en las 3 ventanas. Barrido de half_life
        # (15/30/45/60/90/120/180, scripts/experiment_china_corners_halflife.py)
        # + combos de linea en cada uno -> SOLO half_life=120 abre
        # alguna combinacion positiva en las 3 ventanas sin excepcion;
        # la mejor y mas simple (menor riesgo de sobreajuste que un
        # combo de 2-3 lineas) es Under en la linea 10.5 sola:
        # +0.61%/+1.05%/+2.43% (n=757). Ablacion sin SOT a half_life=120
        # (scripts/experiment_china_corners_nosot.py): CERO
        # combinaciones sobreviven sin esa feature -- el SOT nativo es
        # necesario para este edge, no solo el half-life. Margen chico
        # (nada parecido al +12%/+21% de Uruguay/770), pero es el unico
        # punto que supero la regla de oro tras 2 rondas completas de
        # busqueda. **Aplicado a produccion**: se cambio
        # CORNERS_FORM_HALF_LIFE_DAYS de 30.0 a 120.0 en
        # scripts/train_china_superleague_production.py y se
        # reentreno el modelo real (nuevo artifact en artifacts/,
        # backup del anterior guardado fuera del repo antes de
        # sobrescribir). Corners ya no se excluye del todo: se
        # restringe a Under, linea 10.5 unicamente.
        "exclude_corners_sides": {"over"},
        "corners_lines_allowed": {10.5},
        "exclude_markets": {"1X2 (goles)"},
    },
    1034: {  # K League 1 / Corea del Sur -- picks_log/DIAGNOSTICO_KLEAGUE1_1034.md
        # Corners: "Over" negativo en las 3 ventanas sin excepcion
        # (-16.32%/-0.49%/-1.20%), confirmado sin rescate con
        # SOT/crosses (Ronda 2) -> se excluye. "Under" mixto
        # (-14.55%/+12.88%/-10.71%), tampoco se estabiliza -> se
        # mantiene. 1X2: "away" negativo en ambas ventanas con cuota
        # (-20.62%/-15.81%) -> se excluye; "home" positivo en ambas
        # (+7.81%/+7.55%, n=33/75) -> senal positiva real, se
        # mantiene; "draw" muestra infima e inconsistente, se
        # mantiene sin destacar. Cards sin cambios (nunca genera
        # picks EV>0 en esta liga).
        "exclude_corners_sides": {"over"},
        "exclude_1x2_sides": {"away"},
    },
    564: {  # La Liga (Espana) -- REABIERTA 2026-10-25, picks_log/DIAGNOSTICO_LA_LIGA_564.md
        # Liga cerrada originalmente sin override (7 intentos, ningun
        # edge sostenido). Al sumar una 3a ventana disjunta fresca
        # (2025-10-24 a 2026-10-25, n=1308) a las 2 ventanas grandes del
        # cierre original, 2 sesgos SI se sostienen negativos en las 3
        # ventanas sin excepcion (la version anterior solo tenia 2
        # ventanas y los califico de "ruido" por error -- ver nota en
        # el comentario de arriba de este dict, quedo desactualizada):
        # 1X2 "draw" -31.30%/-25.00%/-51.22% (n=127/232/66) y Corners
        # "over" -4.09%/-20.83%/-35.14% (n=795/887/295), este ultimo
        # empeorando con el tiempo. "away" en 1X2 sigue inconcluso
        # (+0.99%/-16.43%/-18.30%, 2/3 negativo pero no 3/3). Corners
        # "under" sigue inconcluso (-12.27%/-5.83%/+3.33%, mejorando).
        # Cards sigue sin decision (solo 2 ventanas con cuota util,
        # signos opuestos entre ellas: Under +4.86% en W2 pero -18.63%
        # en W3 -- justo lo opuesto a la regla global "Cards Under
        # solamente", no se toca por ahora, revisar con mas datos).
        # 2026-10-30 (auditoria a cuota 1xbet + re-entreno anual,
        # picks_log/DIAGNOSTICO_LA_LIGA_564.md "Ronda 4" y
        # DIAGNOSTICO_AUDITORIA_PRODUCCION_2026-10-30.md): el "under" que
        # quedaba es negativo en las 5 temporadas con los 7 half-lives
        # probados (-8.54% a cuota promedio, -5.01% a 1xbet, n=5174) ->
        # Corners completo fuera.
        "exclude_markets": {"Corners Over/Under"},
        "exclude_1x2_sides": {"draw"},
    },
    8: {  # Premier League -- picks_log/DIAGNOSTICO_PREMIER_8.md
        # Corners-Over: 1xbet -10.24% (n=2638, IC95% [-19.0,-1.8]).
        # Under 7.5 fue positivo en el scan baseline de 2 ventanas
        # (+16.49%, +5.68%), pero el chequeo anual a cuota 1xbet no
        # confirma estabilidad en 5 temporadas: +25.4/-9.0/-26.6/
        # +42.0/-3.4%, pooled +8.92%, IC95% [-4.3,+22.4].
        # Sin lado/linea estable, se excluye Corners completo.
        "exclude_markets": {"Corners Over/Under"},
    },
}


def load_fixtures(conn, date_str: str, league_ids: list[int]) -> list[dict]:
    placeholders = ",".join("?" * len(league_ids))
    rows = conn.execute(
        f"""
        SELECT fixture_id, league_id, home_team_id, away_team_id, starting_at, referee_id
        FROM fixtures
        WHERE starting_at >= ? AND starting_at < ? AND state_short_name = 'NS' AND league_id IN ({placeholders})
        ORDER BY starting_at
        """,
        [*lima_day_window(date_str)] + league_ids,
    ).fetchall()
    return [
        {"fixture_id": r[0], "league_id": r[1], "home_team_id": r[2], "away_team_id": r[3], "starting_at": r[4], "referee_id": r[5]}
        for r in rows
    ]


# Datos pre-partido que el modelo usa pero que pueden no estar publicados
# todavia cuando se generan los picks. Cada advertencia se agrega SOLO a los
# picks de los mercados que dependen de ese dato (el pick no se descarta: el
# modelo cae a su valor por defecto y el mensaje de Telegram lo avisa).
# Arbitro: sin referee_id, las tarjetas usan referee_card_rate=4.7 con
# muestra 0 (ver predict_per_league._build_residual_features_for_virtual).
# Pensado para sumar otras (ej. XI titular) con la misma forma.
ADVERTENCIA_SIN_ARBITRO = "sin_arbitro"
ADVERTENCIA_MERCADOS = {
    ADVERTENCIA_SIN_ARBITRO: {"Cards Over/Under"},
}


def fixture_advertencias(fx: dict) -> list[str]:
    advertencias = []
    if fx.get("referee_id") is None:
        advertencias.append(ADVERTENCIA_SIN_ARBITRO)
    return advertencias


# Casa donde se apuesta (2026-10-30, picks_log/DIAGNOSTICO_MEJOR_CUOTA_2026-10-30.md):
# con la cuota de 1xbet (id SportMonks 35) las 6 reglas de Corners por linea
# dan +7.8% (positivo en las 5 temporadas 2021-26) contra +5.5% con la cuota
# promedio entre casas. El EV de cada pick se calcula contra la cuota de esta
# casa y el pick guarda esa cuota (settle_picks.py liquida con ella).
# `n_bookmakers` sigue contando TODAS las casas: --min-bookmakers sigue
# exigiendo que la linea sea liquida. None = cuota promedio (comportamiento
# anterior).
PREFERRED_BOOKMAKER_ID: int | None = 35


def _price_expr(bookmaker_id: int | None) -> tuple[str, list]:
    if bookmaker_id is None:
        return "avg(value)", []
    return "avg(value) FILTER (WHERE bookmaker_id = ?)", [bookmaker_id]


def load_1x2_odds(conn, fixture_id: int, bookmaker_id: int | None = None) -> dict:
    """Cuota cruda por lado (promedio entre casas, o la de `bookmaker_id`) +
    conteo de casas que cotizan (sin des-vigorizar, mismo criterio que el
    pipeline original)."""
    price, params = _price_expr(bookmaker_id)
    rows = conn.execute(
        f"SELECT label, {price}, count(DISTINCT bookmaker_id) FROM odds "
        "WHERE fixture_id = ? AND market_id = 1 AND label IN ('Home','Draw','Away') GROUP BY 1",
        [*params, fixture_id],
    ).fetchall()
    out = {}
    for label, odds, n_books in rows:
        if odds is not None:
            out[label.lower()] = {"odds": float(odds), "n_bookmakers": int(n_books)}
    return out


def load_over_under_odds(conn, fixture_id: int, market_id: int, lines: list[float], bookmaker_id: int | None = None) -> dict:
    """Cuota cruda por (linea, Over/Under) (promedio entre casas, o la de
    `bookmaker_id`) + conteo de casas que cotizan, restringido a las lineas
    estandar que usa nuestro modelo."""
    line_strs = {f"{line:g}": line for line in lines}
    price, params = _price_expr(bookmaker_id)
    rows = conn.execute(
        f"SELECT total, label, {price}, count(DISTINCT bookmaker_id) FROM odds "
        "WHERE fixture_id = ? AND market_id = ? AND label IN ('Over','Under') GROUP BY 1, 2",
        [*params, fixture_id, market_id],
    ).fetchall()
    out: dict[float, dict] = {}
    for total_str, label, odds, n_books in rows:
        line = line_strs.get(total_str)
        if line is None or odds is None:
            continue
        out.setdefault(line, {})[label.lower()] = {"odds": float(odds), "n_bookmakers": int(n_books)}
    return out


def build_candidates(fixture_id: int, league_id: int, pred: dict, odds_1x2: dict, odds_corners: dict, odds_cards: dict, min_bookmakers: int) -> list[dict]:
    candidates = []
    overrides = LEAGUE_SELECTION_OVERRIDES.get(league_id, {})
    exclude_markets = overrides.get("exclude_markets", set())
    exclude_1x2_sides = overrides.get("exclude_1x2_sides", set())
    exclude_corners_sides = overrides.get("exclude_corners_sides", set())
    corners_lines_allowed = overrides.get("corners_lines_allowed")
    # Mismo mecanismo que corners_lines_allowed, para Cards. Hoy NINGUNA liga
    # lo usa: "Cards Under 3.5" en Bundesliga/82 y Eredivisie/72 se vio
    # positivo pooled en 2023-25 y 2025-26, pero partido en ventanas anuales
    # disjuntas 2024-25 es negativo en ambas (82: -16.13% n=35; 72: -7.36%
    # n=37) y el IC95% bootstrap pooled incluye cero holgadamente (82:
    # [-17%,+24%] n=125; 72: [-18%,+28%] n=63). No pasa la regla de oro.
    cards_lines_allowed = overrides.get("cards_lines_allowed")

    g = pred["goals"]
    probs_1x2 = {"home": g["p_home_win"], "draw": g["p_draw"], "away": g["p_away_win"]}
    if not DISABLE_1X2 and "1X2 (goles)" not in exclude_markets:
        for side in ("home", "draw", "away"):
            if side in exclude_1x2_sides:
                continue
            o = odds_1x2.get(side)
            if o is None or o["n_bookmakers"] < min_bookmakers:
                continue
            ev = probs_1x2[side] * o["odds"] - 1.0
            if ev > 0:
                candidates.append({
                    "fixture_id": fixture_id, "market": "1X2 (goles)", "seleccion": side, "linea": None,
                    "p_modelo": probs_1x2[side], "cuota": o["odds"], "ev": ev, "n_bookmakers": o["n_bookmakers"],
                })

    # Intento de optimizacion 2026-10-26 (pedido: "buscar picks en corners y
    # tarjetas, optimizado a full"): se reanalizaron los baseline ya
    # calculados (picks_log/backtest_historico_*_baseline_w2_2023-10-24.json)
    # buscando reversiones Cards Under/Over por liga mas alla de la regla
    # global. 3 ligas mostraron una posible reversion en esa UNICA ventana
    # pooled: Pro League/208 (Under -16.94% vs Over +15.94%, n=175/82),
    # Ligue1/301 (Over +7.89% > Under +1.82%, n=532/223) y Serie A/384
    # (ambos lados negativos, candidata a excluir el mercado). Se corrieron
    # 3 ventanas anuales disjuntas de confirmacion (2023-24/2024-25/2025-26,
    # picks_log/backtest_historico_cards_annual_{a,b,c}_*.json) y NINGUNA
    # sobrevivio: Over en 208 se invierte (+72.65% -> -26.31%), Over/Under en
    # 301 cambian de signo en las 3 ventanas sin patron, y en 384 ningun
    # lado es negativo en las 3 ventanas (ruido, no senal) -- exactamente el
    # tipo de sobreajuste a 1 ventana que la regla de oro del proyecto existe
    # para cazar (ver picks_log/DIAGNOSTICO_LA_LIGA_564.md). Sin cambios: la
    # regla global sigue siendo la mejor decision validada.
    #
    # Cards: SOLO "Under", nunca "Over". Validado en scripts/backtest_historical_roi_v1.py
    # sobre 8 ligas y 2 anios de ventanas DISJUNTAS (sin solapar, sin leakage):
    # "Cards Under" dio +7.91% y +3.07% ROI en cada ventana por separado
    # (pooled n=2360, ROI +5.88%), mientras "Cards Over" perdio en ambas
    # (-3.01%, -8.99%). Es el UNICO sesgo de seleccion que se sostuvo
    # consistente entre ventanas de tiempo que no se solapan -- todo lo
    # demas (shrinkage hacia el mercado, excluir draw/away en goles,
    # excluir Over en corners) se probo y resulto ser ruido/sobreajuste a
    # una sola ventana cuando se valido con rigor. Ver
    # picks_log/DIAGNOSTICO_LA_LIGA_564.md para el detalle del proceso.
    for market_name, pred_block, lines, odds_lines, sides in (
        ("Corners Over/Under", pred["corners"], CORNERS_TOTAL_LINES, odds_corners, ("over", "under")),
        ("Cards Over/Under", pred["cards"], CARDS_TOTAL_LINES, odds_cards, ("under",)),
    ):
        if market_name in exclude_markets:
            continue
        if market_name == "Corners Over/Under" and exclude_corners_sides:
            sides = tuple(s for s in sides if s not in exclude_corners_sides)
        if market_name == "Corners Over/Under" and corners_lines_allowed is not None:
            lines = [l for l in lines if l in corners_lines_allowed]
        if market_name == "Cards Over/Under" and cards_lines_allowed is not None:
            lines = [l for l in lines if l in cards_lines_allowed]
        for line in lines:
            o = odds_lines.get(line)
            if o is None:
                continue
            p_over = pred_block["total_over"][line]
            over_o, under_o = o.get("over"), o.get("under")
            if "over" in sides and over_o and over_o["n_bookmakers"] >= min_bookmakers:
                ev_over = p_over * over_o["odds"] - 1.0
                if ev_over > 0:
                    candidates.append({
                        "fixture_id": fixture_id, "market": market_name, "seleccion": f"Over {line}", "linea": line,
                        "p_modelo": p_over, "cuota": over_o["odds"], "ev": ev_over, "n_bookmakers": over_o["n_bookmakers"],
                    })
            if "under" in sides and under_o and under_o["n_bookmakers"] >= min_bookmakers:
                ev_under = (1.0 - p_over) * under_o["odds"] - 1.0
                if ev_under > 0:
                    candidates.append({
                        "fixture_id": fixture_id, "market": market_name, "seleccion": f"Under {line}", "linea": line,
                        "p_modelo": 1.0 - p_over, "cuota": under_o["odds"], "ev": ev_under, "n_bookmakers": under_o["n_bookmakers"],
                    })
    return candidates


def _pick_key(p: dict) -> tuple:
    return (p["fixture_id"], p["market"], p["seleccion"])


def merge_into_existing_log(log_path: Path, fixtures: list[dict], recomputed_ids: set[int], new_picks: list[dict]) -> None:
    """Modo --fixture-ids: reemplaza en el log existente los picks (y la
    entrada de fixtures_evaluated) SOLO de los fixtures recalculados con
    exito, imprime que cambio y lo registra en log["actualizaciones"] para
    que send_presentable_telegram.py --update pueda anunciar los anulados."""
    log = json.loads(log_path.read_text(encoding="utf-8"))
    old_by_key = {_pick_key(p): p for p in log["picks"] if p["fixture_id"] in recomputed_ids}
    new_by_key = {_pick_key(p): p for p in new_picks}

    removed = [old_by_key[k] for k in sorted(old_by_key.keys() - new_by_key.keys())]
    added = [new_by_key[k] for k in sorted(new_by_key.keys() - old_by_key.keys())]
    changed = [
        (old_by_key[k], new_by_key[k]) for k in sorted(old_by_key.keys() & new_by_key.keys())
        if abs(old_by_key[k]["ev"] - new_by_key[k]["ev"]) > 1e-9 or old_by_key[k]["cuota"] != new_by_key[k]["cuota"]
    ]

    print(f"\nActualizacion de {len(recomputed_ids)} fixture(s): {sorted(recomputed_ids)}")
    for p in removed:
        print(f"  ANULADO   {p['fixture_id']} {p['market']} {p['seleccion']} (EV previo {p['ev']*100:+.1f}%)")
    for p in added:
        print(f"  NUEVO     {p['fixture_id']} {p['market']} {p['seleccion']} @{p['cuota']:.2f} EV {p['ev']*100:+.1f}%")
    for old, new in changed:
        print(
            f"  CAMBIO    {new['fixture_id']} {new['market']} {new['seleccion']} "
            f"EV {old['ev']*100:+.1f}% -> {new['ev']*100:+.1f}% (cuota {old['cuota']:.2f} -> {new['cuota']:.2f})"
        )
    if not (removed or added or changed):
        print("  Sin cambios en los picks.")

    log["picks"] = sorted(
        [p for p in log["picks"] if p["fixture_id"] not in recomputed_ids] + new_picks, key=lambda c: -c["ev"]
    )
    by_id = {f["fixture_id"]: f for f in fixtures}
    log["fixtures_evaluated"] = [by_id.get(f["fixture_id"], f) for f in log.get("fixtures_evaluated", [])]
    log.setdefault("actualizaciones", []).append({
        "at": datetime.now().isoformat(),
        "fixture_ids": sorted(recomputed_ids),
        "anulados": removed,
    })
    log_path.write_text(json.dumps(log, indent=2, default=str), encoding="utf-8")
    print(f"Log de picks actualizado en {log_path}.")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", required=True, help="Dia de Lima (AAAA-MM-DD)")
    parser.add_argument("--min-bookmakers", type=int, default=3)
    parser.add_argument(
        "--bookmaker", default=str(PREFERRED_BOOKMAKER_ID) if PREFERRED_BOOKMAKER_ID is not None else "avg",
        help="id SportMonks de la casa contra cuya cuota se calcula el EV (default: PREFERRED_BOOKMAKER_ID, 35=1xbet), o 'avg' para la cuota promedio.",
    )
    parser.add_argument(
        "--fixture-ids", type=int, nargs="+", default=None,
        help="Recalcula SOLO estos fixtures (ej. cuando se anuncia el arbitro) y los mezcla en el "
             "picks_<fecha>.json existente: reemplaza sus picks y deja intactos los del resto. No envia Telegram.",
    )
    args = parser.parse_args()
    bookmaker_id = None if args.bookmaker == "avg" else int(args.bookmaker)

    log_path = PICKS_LOG_DIR / f"picks_{args.date}.json"
    if args.fixture_ids and not log_path.exists():
        raise SystemExit(f"--fixture-ids requiere un {log_path} ya generado para mezclar.")

    conn = duckdb.connect(str(DB_PATH), read_only=True)
    fixtures = load_fixtures(conn, args.date, sorted(LEAGUE_REGISTRY))
    if args.fixture_ids:
        # load_fixtures solo trae NS: un fixture pedido que ya empezo queda
        # afuera y conserva sus picks anteriores.
        fixtures = [f for f in fixtures if f["fixture_id"] in set(args.fixture_ids)]
        not_ns = sorted(set(args.fixture_ids) - {f["fixture_id"] for f in fixtures})
        if not_ns:
            print(f"Fixtures pedidos que no estan NS ese dia (se conservan sus picks previos): {not_ns}")
    print(f"Fixtures NS con cuotas para {args.date}: {len(fixtures)}")
    print(f"Cuotas: {'promedio entre casas' if bookmaker_id is None else f'casa {bookmaker_id}'}\n")

    all_candidates = []
    predictions_cache = {}
    recomputed_ids: set[int] = set()
    for fx in fixtures:
        try:
            pred = predict_match(
                fx["league_id"], fx["home_team_id"], fx["away_team_id"],
                match_date=fx["starting_at"], referee_id=fx["referee_id"],
            )
        except Exception as e:
            print(f"[fixture {fx['fixture_id']}] ERROR al predecir: {str(e)[:200]}")
            continue
        predictions_cache[fx["fixture_id"]] = pred
        recomputed_ids.add(fx["fixture_id"])
        odds_1x2 = load_1x2_odds(conn, fx["fixture_id"], bookmaker_id)
        odds_corners = load_over_under_odds(conn, fx["fixture_id"], 67, CORNERS_TOTAL_LINES, bookmaker_id)
        odds_cards = load_over_under_odds(conn, fx["fixture_id"], 255, CARDS_TOTAL_LINES, bookmaker_id)
        fixture_candidates = build_candidates(fx["fixture_id"], fx["league_id"], pred, odds_1x2, odds_corners, odds_cards, args.min_bookmakers)
        advertencias = fixture_advertencias(fx)
        for c in fixture_candidates:
            c["advertencias"] = [a for a in advertencias if c["market"] in ADVERTENCIA_MERCADOS[a]]
        all_candidates += fixture_candidates
        arbitro = fx["referee_id"] if fx["referee_id"] is not None else "SIN ANUNCIAR"
        print(f"[fixture {fx['fixture_id']}, liga {fx['league_id']}] procesado (arbitro={arbitro}).", flush=True)

    all_candidates.sort(key=lambda c: -c["ev"])

    # Chequeo de sanidad (no cosmetico): una divergencia modelo-vs-mercado
    # extrema sobre un mercado LIQUIDO (muchas casas de acuerdo entre si) es,
    # segun toda la evidencia de este proyecto (ROI negativo del pipeline
    # original con esta misma regla), mucho mas probable que sea el modelo
    # equivocado que una ventaja real -- el mercado incorpora informacion
    # (lesiones, bajas, contexto) que el modelo no tiene. Se marca, no se
    # descarta, para que la decision de usarlo o no sea explicita.
    EV_SOSPECHOSO = 0.5
    BOOKMAKERS_LIQUIDO = 10
    for c in all_candidates:
        c["sospechoso"] = c["ev"] > EV_SOSPECHOSO and c["n_bookmakers"] >= BOOKMAKERS_LIQUIDO

    print("\n" + "=" * 78)
    print("ADVERTENCIA: la MISMA regla de seleccion (EV>0 sobre cuota cruda) tuvo")
    print("ROI NEGATIVO en el backtest del pipeline original, los 3 mercados:")
    for market, note in BACKTEST_ROI_WARNING.items():
        print(f"  - {market}: {note}")
    print("Un pick de abajo es 'el modelo cree tener ventaja', NO 'esto es rentable'.")
    print(
        f"ADEMAS: picks marcados [SOSPECHOSO] tienen EV>{EV_SOSPECHOSO*100:.0f}% sobre un mercado con "
        f">={BOOKMAKERS_LIQUIDO} casas de acuerdo entre si -- una divergencia asi contra un mercado liquido"
    )
    print("es mas probable que sea el modelo equivocado (le falta info que el mercado si tiene) que ventaja real.")
    print("=" * 78 + "\n")

    if not all_candidates:
        print("Ningun candidato con EV>0.")
    else:
        print(f"{'fixture':>10} {'liga':>6} {'mercado':>20} {'linea':>6} {'lado':>8} {'p_modelo':>9} {'cuota':>7} {'EV':>8} {'books':>6} flag")
        for c in all_candidates:
            linea = "-" if c["linea"] is None else f"{c['linea']:g}"
            fx = next(f for f in fixtures if f["fixture_id"] == c["fixture_id"])
            flag = ("[SOSPECHOSO]" if c["sospechoso"] else "") + "".join(f"[{a.upper()}]" for a in c["advertencias"])
            print(
                f"{c['fixture_id']:>10} {fx['league_id']:>6} {c['market']:>20} {linea:>6} {c['seleccion']:>8} "
                f"{c['p_modelo']*100:>8.1f}% {c['cuota']:>7.2f} {c['ev']*100:>+7.1f}% {c['n_bookmakers']:>6d} {flag}"
            )

    PICKS_LOG_DIR.mkdir(exist_ok=True)
    if args.fixture_ids:
        merge_into_existing_log(log_path, fixtures, recomputed_ids, all_candidates)
        return

    log_path.write_text(
        json.dumps({
            "generated_at": datetime.now().isoformat(),
            "date": args.date,
            "min_bookmakers": args.min_bookmakers,
            "bookmaker_id": bookmaker_id,
            "fixtures_evaluated": fixtures,
            "picks": all_candidates,
            "settled": False,
        }, indent=2, default=str),
        encoding="utf-8",
    )
    print(f"\nLog de picks guardado en {log_path} (para settle_picks.py cuando se jueguen).")

    try:
        send_message(build_daily_summary(args.date))
        print("Notificacion de Telegram enviada.")
    except MissingTelegramConfigError:
        print("TELEGRAM_BOT_TOKEN/TELEGRAM_CHAT_ID no configurados en .env; se omite notificacion.")
    except Exception as e:
        print(f"No se pudo enviar notificacion a Telegram: {str(e)[:200]}")


if __name__ == "__main__":
    main()
