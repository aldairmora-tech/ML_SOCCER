# Diagnóstico La Liga (564) -- proceso de "arreglar liga por liga"

## Actualizacion (2026-11-09) — ajuste del nivel de goles de la temporada

**Veredicto: RECHAZADO.** No cambia el modelo de goles: multiplicar las lambdas por el ratio reciente de goles reales sobre esperados no mejora de forma estable los totales.

### Que se midio
Modelo de goles de produccion (dixon_coles, config del manifest) en walk-forward sin mirar el futuro, reajuste semanal. Variante: lambdas × f = (A + k) / (E + k), con A y E los goles reales y esperados de la liga en los ultimos D dias. Rejilla D ∈ {60, 120, 240}, k ∈ {25, 75, 200}: 9 variantes. Datos hasta el 2026-11-08. Criterio fijado antes de abrir las pruebas en `scripts/experiment_ajuste_goles_temporada.py`.

### Tabla por ventana
| Ventana | Fechas | n | log-loss totales base → variante | ECE O2.5 | ECE O3.5 | log-loss 1X2 | sesgo goles base (esp − real) |
|---|---|---|---|---|---|---|---|
| DEV | 2020-08-16 a 2022-03-08 | 649 | 0.6251 → 0.6258 | 0.0642 → 0.0636 | 0.0369 → 0.0553 | 1.0196 → 1.0183 | +0.023 |
| T1 | 2022-03-08 a 2023-09-27 | 555 | 0.6131 (no se evaluó la variante) | 0.0440 | 0.0363 | 0.9947 | -0.002 |
| T2 | 2023-09-27 a 2025-04-18 | 625 | 0.5940 (no se evaluó la variante) | 0.0266 | 0.0411 | 0.9849 | -0.071 |
| T3 | 2025-04-18 a 2026-11-07 | 565 | 0.5912 (no se evaluó la variante) | 0.0393 | 0.0203 | 0.9640 | -0.145 |

### Criterio aplicado
Falla el paso 1: la mejor variante en DEV (120_200) no baja el log-loss de totales (+0.0006). No se abrieron las ventanas de prueba con la variante. Una sola ronda, limpia.

### Como leer el resultado
Lo motivo el post-mortem de voletas del 02-08/11 (2.96 goles por partido en sep-oct 2026 contra 2.65-2.78 en todos los anios desde 2007). En la historia, el desvio reciente de goles de la liga no predice el siguiente tramo.

### Decision
Produccion sin cambios. El aumento de goles de 2026 queda en observacion con partidos nuevos.

Reproduccion: [scripts/experiment_ajuste_goles_temporada.py](../scripts/experiment_ajuste_goles_temporada.py).


## Actualización (2026-11-01) -- decisión final de Corners

El scan scripts/scan_no_override_leagues_corners_lines.py (2026-10-28),
con las dos ventanas baseline disponibles, no encontró ninguna
línea/combinación positiva en
W1 ni W2 para Over o Under. La revisión anual de 2026-10-30 probó 224
combinaciones de half-life, línea, lado y umbral EV en
scripts/experiment_la_liga_annual_refit.py; ninguna fue
positiva en todas las cinco temporadas con n>=20. Para la configuración
de producción (half-life 90), Corners-Under perdió en las cinco
temporadas (-15.4%, -8.0%, -3.3%, -7.7%, -2.6%; n=5174; ROI promedio
-8.54%, IC95% [-15.1,-1.7]).

**Decisión vigente y aplicada:** excluir Corners completo en
LEAGUE_SELECTION_OVERRIDES. No se encontró lado ni línea con evidencia
positiva estable. Se conserva 1X2-draw; Cards queda sin cambios.
Esta actualización convierte en decisión aplicada lo que la nota de
Ronda 4 había dejado como propuesta.

## Resumen

Tras un backtest histórico sin leakage (reentrenando con corte temporal) y
validación en **3 ventanas disjuntas** (sin solapar), la conclusión es:

- **No hay edge confiable con las features actuales.** Lo que parecía una
  mejora grande (+10%, luego "~0%") en los primeros intentos era producto de
  medir en ventanas de test que se solapaban entre sí -- el mismo tipo de
  sobreajuste que motivó este proceso, solo que más sutil.
- **Decisión operativa**: dejar de apostar el mercado de Corners en esta
  liga (consistentemente negativo, -8% a -12% en las 2 ventanas grandes
  confiables). Goles queda en ~0% (ni edge ni pérdida clara) -- no vale la
  pena servir picks de ese mercado con la regla EV>0 actual tampoco, pero no
  es tan urgente como Corners. Cards queda inconcluso (datos de cuota
  insuficientes antes de ~2023).

## Lo que se probó y lo que sirvió / no sirvió

| Intento | Resultado | Veredicto |
|---|---|---|
| Shrinkage hacia el mercado (Corners) | +7% a +19% en muestra chica (n~100) | **Ruido** -- se invirtió a -17% a -21% en muestra grande |
| Shrinkage hacia el mercado (Cards) | Mejoró en muestra chica | **Ruido** -- no se sostuvo en ventana disjunta |
| Residual booster (xi+árbitro+SOT+H2H) en Goles | -14.27% -> -12.07% | Mejora real pero modesta, no decisiva |
| Excluir "draw" en Goles (el modelo sobreestima empates: -45.7% ROI ese lado) | Confirmado en 2 ventanas grandes (-45.7%, -25.87%) | **Real** -- aplicar siempre |
| Excluir "away" en Goles | Positivo en 2/3 ventanas, -11.69% en la del medio | **Inconcluso / ruido neto ~0%** pooled |
| Excluir "Over" en Corners/Cards (el modelo sobreestima Over) | Parecía arreglar Corners en ventana grande que SOLAPABA con la chica | **Ruido** -- sigue negativo (-8% a -12%) en ventanas verdaderamente disjuntas |
| Cap de EV (solo picks de EV bajo, <0.03-0.05) | Acercaba a breakeven | Mismo problema -- medido sobre ventanas solapadas |

## Lección metodológica (aplicar a las próximas ligas)

1. Usar SIEMPRE ventanas de test grandes (n>500 por mercado) y, antes de
   aceptar un hallazgo, validarlo en **2-3 ventanas que no se solapen entre
   sí** (usar `--test-end` en `scripts/backtest_historical_roi_v1.py`).
2. Desagregar por lado/línea para encontrar sesgos sistemáticos reales
   (ej. "draw" en goles) ANTES de probar shrinkage genérico -- el shrinkage
   uniforme fue sistemáticamente ruido en esta liga.
3. Un hallazgo que solo aparece en una muestra chica (n<300) nunca se debe
   aceptar sin la validación cruzada del punto 1.

## Receta final aplicada a La Liga

- Goles: capa residual (xi+árbitro+SOT+H2H) + excluir "draw" del filtro
  EV>0 (la exclusión de "away" NO se sostuvo, se descartó).
- Corners: **no servir este mercado** -- sin fix confiable encontrado.
- Cards: pendiente de más datos de cuota histórica antes de decidir.

## Ronda 2 -- features "prestadas" de otras ligas (sin éxito)

Se probó reutilizar, tal cual, 4 feature-builders que mejoraron la
calibración en OTRAS ligas del mismo proyecto, aplicados a La Liga (564) y
validados en las 2 ventanas disjuntas grandes (2021-23, 2023-25):

| Feature agregada | Funciona en | Resultado en La Liga | Veredicto |
|---|---|---|---|
| SOT (shots on target) en Corners/Cards | La Liga 2 (567) | Empeora en ambas ventanas | Descartada |
| Tiros bloqueados en Cards | La Liga 2 (567) | Empeora | Descartada |
| Crosses precisos en Corners | Argentina (636) | Peor en W1, mejor en W2 | Inconsistente, descartada |
| XI/alineación en Cards | Portugal (462) | Empeora (-0.69% -> -4.66% en W2) | Descartada |

**Conclusión de la Ronda 2**: ninguna de las 4 features que SÍ funcionan en
otras ligas transfiere a La Liga. Esto descarta la hipótesis de "le falta
una señal que ya existe en el código" -- el problema parece ser más
profundo (liga más eficiente/competida, o necesita datos que el proyecto
no tiene en absoluto, ej. lesiones, alineaciones confirmadas en vivo,
cuotas en tiempo real).

## Conclusión final (7 intentos totales)

Después de 7 enfoques distintos (3 de selección + 4 de features nuevas),
**no hay edge confiable y reproducible para La Liga con los datos y
herramientas actuales del proyecto**. Se documenta y se cierra esta liga
en este estado -- cualquier mejora futura necesitaría datos que hoy no
existen en el pipeline (lineups confirmados pre-partido, lesiones, cuotas
en vivo), no más ingeniería sobre lo ya disponible.

## REABIERTA (2026-10-25) -- 2 sesgos sí se sostienen con una 3a ventana

Nota importante: la tabla de arriba decía que excluir "draw" en Goles
estaba "Confirmado en 2 ventanas grandes (-45.7%, -25.87%)" y la receta
final lo incluía, pero el código de producción (`generate_picks_per_league.py`)
nunca lo aplicó -- el comentario ahí decía que, tras revalidar con más
rigor, resultó ser ruido. Esa revalidación no quedó documentada en este
archivo, así que no se puede saber qué pasó exactamente; puede haber sido
un error de proceso.

Se agregó una 3a ventana disjunta fresca (cutoff 2025-10-24, test-end
2026-10-25, n=1308, picks_log/backtest_historico_la_liga_fresh_w3_2025-10-24.json)
a las 2 ventanas grandes del cierre original (W1 2021-23, W2 2023-25) y se
desagregó por lado en las 3 juntas:

| Lado | W1 2021-23 (n) | W2 2023-25 (n) | W3 2025-26 (n) | Veredicto |
|---|---|---|---|---|
| 1X2 draw | -31.30% (127) | -25.00% (232) | -51.22% (66) | **Negativo en 3/3 -- excluir** |
| 1X2 away | +0.99% (127) | -16.43% (309) | -18.30% (105) | 2/3 negativo, inconcluso |
| 1X2 home | +19.57% (115) | -11.39% (259) | +12.47% (107) | 2/3 positivo, inconcluso |
| Corners over | -4.09% (795) | -20.83% (887) | -35.14% (295) | **Negativo en 3/3, empeorando -- excluir** |
| Corners under | -12.27% (2365) | -5.83% (1450) | +3.33% (489) | Mejorando, inconcluso |
| Cards over | -- | -4.10% (748) | -8.67% (123) | Solo 2 ventanas, ambas negativas pero Cards Under es peor aun en W3 |
| Cards under | -- | +4.86% (460) | -18.63% (123) | Invierte signo entre ventanas -- inconcluso, NO aplicar la regla global "solo Under" ciegamente aca |

**Aplicado a producción (2026-10-25)**: `LEAGUE_SELECTION_OVERRIDES[564]` =
`exclude_corners_sides: {"over"}` + `exclude_1x2_sides: {"draw"}`. Verificado
que los otros 27 overrides quedan intactos. Cards queda sin cambios
(inconcluso, y la única ventana con cuota real para "under" se ve mal).

Pendiente para seguir optimizando esta liga: (1) revisar por qué la
revalidación previa descartó "excluir draw" como ruido -- si fue un error,
revisar si pasó lo mismo en otras ligas cerradas antes de este punto del
proceso; (2) ROI forward real todavía muy chico (n=26, 3 días) para servir
de validación, seguir acumulando.

## Ronda 3 de features "prestadas" (2026-10-26) -- también sin éxito

El mecanismo EV>0 en sí se revisó por separado (ver
`picks_log/ANALISIS_CALIBRACION_2026-10-26.md`, aplica a las 29 ligas, no
solo esta): conclusión fue que el "winner's curse" del propio filtro no
tiene curva estable entre ventanas, no se aplicó ninguna recalibración.

Para features, se probaron 5 que existen en el proyecto (nativas de otras
ligas) pero nunca se habían probado en La Liga: posesión (corners,
Saudi/944), pases (corners, Ligue1/301), atajadas (cards, Bélgica/208),
tiros fuera (cards, Uruguay/770), offsides (cards, Dinamarca/271).
Validadas en las mismas 3 ventanas disjuntas (`scripts/experiment_la_liga_enriched_round2.py`):

| Feature | W1 Corners/Cards | W2 | W3 | Veredicto |
|---|---|---|---|---|
| Baseline (sin feature) | Corners -10.21% | Corners -11.52% / Cards -0.69% | Corners -11.14% / Cards -13.65% | -- |
| Posesión | -12.12% | -13.18% | -17.82% | Empeora en 3/3 -- descartada |
| Pases | -13.66% | **-5.66%** | -13.53% | Mejora solo en W2, inconsistente -- descartada |
| Atajadas (cards) | -- | -6.18% | -10.07% | Empeora W2, no estabiliza W3 -- descartada |
| Tiros fuera (cards) | -- | -2.29% | -13.55% | Empeora W2, sin cambio W3 -- descartada |
| Offsides (cards) | -- | -2.27% | -19.53% | Empeora en ambas -- descartada |

**Conclusión definitiva (9 intentos de features en total: 4 Ronda 2 +
5 Ronda 3, ninguno transfiere)**: no hay ninguna feature existente en el
proyecto que rescate Corners o Cards para esta liga. Se cierra la
búsqueda de features para La Liga; la receta de producción queda tal
como está (`exclude_corners_sides: {"over"}` + `exclude_1x2_sides:
{"draw"}`, Cards sin cambios). Cualquier mejora real necesitaría datos
que hoy no existen en el pipeline (lineups confirmados pre-partido,
lesiones, cuotas en tiempo real), no más features prestadas de otras
ligas ni ajustes al mecanismo de selección.

## Ronda 4 (2026-10-30): re-entreno anual + barrido de half-life de Corners

`scripts/experiment_la_liga_annual_refit.py`. Dos palancas nunca probadas
en esta liga:

1. **Re-entrenar antes de cada temporada.** Los backtests anteriores
   entrenaban una vez cada 2 años, así que la segunda temporada de cada
   bloque se predecía con un modelo viejo. Acá cada temporada 2021-22 ..
   2025-26 se predice con un modelo entrenado justo antes (incluye los
   partidos jugados de la temporada en curso). Picks de todas las
   combinaciones en `picks_log/laliga_refit/<config>_<temporada>.json`.
2. **`corners_form_half_life_days`** ∈ {30, 45, 60, 90 (producción), 120,
   180, 250}, con re-entreno anual.

Producción (half-life 90), EV>0:

| Mercado | 21-22 | 22-23 | 23-24 | 24-25 | 25-26 | Pooled |
|---|---:|---:|---:|---:|---:|---|
| Corners Under (en producción) | −15.4% (1116) | −8.0% (620) | −3.3% (681) | −7.7% (799) | −2.6% (527) | −8.54%, IC95% [−15.1, −1.7] |
| Corners Over (excluido) | −9.4% | +3.0% | −13.6% | −32.8% | −28.9% | −15.14% |
| Cards Under (en producción) | — | — | +12.5% (321) | −6.2% (160) | −14.6% (138) | +1.65%, IC [−8.9, +12.2] |
| 1X2 away (1X2 apagado) | — | −6.3% | −28.5% | −13.9% | −20.1% | −17.79% |

- **Corners Under es negativo en las 5 temporadas con los 7 half-lives**
  (IC95% pooled entero bajo cero en los 7). Re-entrenar no lo arregla.
- Búsqueda por línea: 7 half-lives × 8 líneas × 2 lados × EV>0/0.05 = 224
  combinaciones, **ninguna** positiva en todas las temporadas con n≥20.
- Corners Over: con half-life 60 mejora (−3.0%), pero −23.4% en 2025-26.
- Cards Under: positivo solo en 2023-24 y empeorando. No es "negativo en
  todas", así que no se excluye por la regla, pero queda en observación.

**Decisión propuesta**: excluir Corners completo en La Liga (Under es un
mercado que pierde de forma validada en 5/5 temporadas).

## Ronda 5 (2026-11-01): forma reciente explicita (rolling 10, pedido del usuario)

A pedido explicito del usuario ("dar peso a los ultimos 5/10 partidos para
ver forma actual") en 1X2, Corners y Cards. Punto de partida: Corners y
Cards YA usan `own_{corners,cards}_rolling5` (el motor generico de forma
calcula rolling_windows=(3,5,10,20) pero solo la ventana de 5 estaba
expuesta); Goles (Dixon-Coles) no tiene ningun concepto de ventana de N
partidos -- el residual (xi+arbitro+SOT+H2H) ya probado en Ronda previa
usa tasas con decaimiento temporal, nunca rolling de N partidos.
`scripts/experiment_la_liga_recent_form.py`, 3 ventanas disjuntas (mismas
de siempre):

| Variante | W1 | W2 | W3 | Veredicto |
|---|---:|---:|---:|---|
| Corners +rolling10 (propio) | -13.59% (vs -10.21% base) | -13.44% (vs -12.63%) | -13.30% (vs -12.16%) | **Empeora en las 3 ventanas -- descartada** |
| Cards +rolling10 (propio) | sin cuota | -1.87% (vs -0.74%) | -9.78% (vs -11.09%) | Solo 2 ventanas con cuota, mixto (peor W2, mejor W3) -- inconcluso, no se aplica |
| Goles: residual +rolling5+rolling10 (propio y rival) | -17.88% (vs -17.94%) | -16.17% (vs -17.28%) | -10.96% (vs -12.77%) | Mejora en las 3 ventanas, pero marginal y el mercado sigue profundamente negativo (-11% a -18%) -- no rescata el mercado, mismo patron que el residual sin rolling (Ronda previa: "mejora real pero modesta, no decisiva") |

**Decision: no se aplica ningun cambio a produccion.** Ni rolling10 en
Corners/Cards ni rolling5/10 de goles en el residual acercan ningun
mercado a terreno positivo en esta liga -- confirma, con una palanca que
nunca se habia probado explicitamente (ventana de N partidos en vez de
decaimiento continuo), la misma conclusion que las 4 rondas anteriores:
no hay edge recuperable con las features disponibles hoy para La Liga.

## Ronda 6 (2026-11-01): momentum de forma (rolling5 - tasa base) en vez de nivel bruto

Variante distinta a la Ronda 5: en vez del nivel absoluto de rolling10, se
agrega el MOMENTUM (rolling5 - tasa de forma con decaimiento, propio y del
rival) -- "¿el equipo esta mejor o peor que su propio promedio
ponderado?". `scripts/experiment_la_liga_momentum.py`, mismas 3 ventanas:

| Variante | W1 | W2 | W3 | Veredicto |
|---|---:|---:|---:|---|
| Corners +momentum5 | -11.63% (vs -10.21%) | -12.37% (vs -12.63%) | -9.79% (vs -12.16%) | Mixto: peor en W1, mejor en W2/W3 -- no cumple "mejora en las 3" -- descartada |
| Cards +momentum5 | sin cuota | -1.30% (vs -0.74%) | -12.06% (vs -11.09%) | Peor en las 2 ventanas con cuota -- descartada |
| Goles: residual +momentum5 | -17.50% (vs -17.94%) | -16.12% (vs -17.28%) | -12.83% (vs -12.77%) | Mejora en 2/3, empeora marginalmente (0.06pp, ruido) en W3 -- no cumple la regla de oro, y aunque cumpliera la mejora seria irrelevante (mercado sigue en -12% a -18%) |

**Decision: no se aplica ningun cambio a produccion.** Con esto se cierran
2 variantes distintas de "forma reciente explicita" (nivel bruto en
Ronda 5, momentum en Ronda 6) sin encontrar ningun edge recuperable --
confirma una vez mas que el problema de esta liga no es de ingenieria de
features sobre los datos ya disponibles.

## Modelo vs mercado (2026-10-30)

El mercado tiene mejor log-loss que el modelo en 1X2, Corners y Cards en
todas las temporadas. Combinarlos (`scripts/experiment_market_blend.py`) da
1X2 +7.36% en La Liga, pero el mismo método en las 29 ligas da +0.28%
(IC [−1.7, +2.2]): La Liga está dentro del ruido. Detalle en
`picks_log/DIAGNOSTICO_MODELO_VS_MERCADO_2026-10-30.md`.
