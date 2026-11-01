# Model Card -- Goles (Dixon-Coles + boosting residual opcional)

## Variante: Champions League (`league_id=2`)

Modelo SEPARADO, solo goles, sin residual -- ver `reports/22_fase_champions_league_goles.md`
y `scripts/phase_cl_goals.py`. No reusa `xi`/`home_advantage`/`reg_l2` de
v1: la ventaja de localía medida en CL (48.2% victorias locales) es MÁS
fuerte que en v1 (45.1%), y el 43.6% de los equipos tiene ≤6 partidos en
toda la base (una sola fase de grupos) -- ameritó su propia grilla de
calibración (`reg_l2=0.2` ganó, vs. `0.02` en v1, confirmando la
sospecha de sparsity por equipo). Resultado: Dixon-Coles PIERDE en
totales de goles contra `team_poisson` (0.51846 vs. 0.50313) pero GANA
claro en 1X2 (0.99717 vs. 1.05428) -- mismo patrón que v1, más marcado.
Sin benchmark de mercado (0 fixtures de CL con odds verificadas). Sin
córners/tarjetas (cobertura 48.1%/39.2%, ver `models/model_card_corners.md`
y `model_card_tarjetas.md` para el criterio de corte usado en v1).

## Datos usados

- **Ligas**: 7 ligas v1 (`reports/05_ligas_v1.md`) -- IDs `[8, 9, 636, 672, 968, 82, 779]` (Premier League, Championship, Liga Profesional Argentina, Liga BetPlay Colombia, J1 League, Bundesliga, MLS).
- **Partidos**: 54,454 filas de ajuste de PRODUCCIÓN en las 7 ligas v1 (`artifacts/manifest.json::n_goals_rows`, toda la historia disponible, no es la medición walk-forward -- ver más abajo). Dixon-Coles predice 49,111 walk-forward (5,343 quedan como cold-start, sin historia suficiente antes del primer corte).
- **Split**: walk-forward temporal estricto, 8 ventanas (`models/walk_forward_windows.py::split_window_cuts`) -- entrena hasta T, predice el bloque (T, T'], nunca `KFold`. Sin bloque de validación de calibración separado en producción (Fase 4 paso 5 encontró que calibrar post-hoc EMPEORA el modelo, ver más abajo).
- **Target**: `features/goals_target.py` -- goles a 90'+descuento (sin prórroga), verificado contra `scores` (fuente más confiable, nunca pasa por `ingest/normalize.py`). N=207,991 filas totales, siempre `explicit` (sin huecos).
- **Subconjunto con odds verificadas**: 26,191 partidos (`fixtures_with_verified_odds`, presencia real en `odds`, nunca el flag `has_odds` de la API) -- sin cobertura antes de 2017.
- **Ligas de expansión** (`reports/66_expansion_decision.json`): 14 de las 24 ligas candidatas tienen goles activado en serving. Usan Dixon-Coles con la config GENÉRICA de v1 (`xi=0.0005`, `home_advantage=0.27`, sin recalibrar por liga), persistido en `artifacts/dixon_coles_params_expansion.json`. El residual LightGBM NO se sirve en estas ligas (mismo patrón que Champions League) -- `reports/66` nunca evaluó si aporta ahí. Métricas propias en `reports/66_expansion_leagues_audit.md` (walk-forward real, mismo gate que v1), no mezcladas con la tabla de abajo porque se midieron en poblaciones distintas.

## Features

| feature | fuente | ventana temporal |
|---|---|---|
| Ataque/defensa por equipo, ventaja de localía, `rho` (tau) | Dixon-Coles (`models/dixon_coles.py`) -- ajuste por máxima verosimilitud ponderada | decaimiento `exp(-xi·días)`, `xi=0.0005` (óptimo en el borde inferior de la grilla, calibrado en `reports/18`) |
| Elo | `features/elo.py` -- pool única global por equipo (NO por liga) | histórico completo, actualización por diferencia de goles |
| Contexto | `features/build_context_features.py` -- descanso (capeado), congestión 14 días, posición/puntos en tabla, primer partido de temporada | expanding window estricto |
| Árbitro | `features/build_referee_features.py` -- tasa de tarjetas shrinkeada hacia la media de liga (señal indirecta para el residual de goles, no para Dixon-Coles) | decaimiento `half_life=730 días`, shrinkage `min_sample=15` (N efectivo) |
| H2H | `features/build_h2h_features.py` -- tasa de goles H2H shrinkeada | decaimiento `half_life=1460 días`, shrinkage `min_sample=8` |

**Residual (LightGBM-Poisson, opcional/opt-in)**: corrige la lambda de Dixon-Coles con un offset (`models/residual_boost.py`, `init_score` en escala log) usando Elo/contexto/árbitro/H2H -- señales que Dixon-Coles no ve directamente. Regularización fuerte a propósito (L2 alto, pocas hojas): el objetivo es no sobreajustar sobre una base ya razonable.

## Supuestos

- Poisson bivariado independiente + corrección `tau` de Dixon-Coles (1997) para marcadores bajos (0-0, 1-0, 0-1, 1-1) -- captura la correlación negativa típica de baja puntuación.
- **Monotonía por construcción**: todas las líneas (totales, por equipo, 1X2, BTTS, hándicap europeo) derivan de LA MISMA matriz de marcadores (`models/score_lines.py::derive_lines_from_matrix`) -- nunca un clasificador binario por línea.
- Decaimiento temporal `xi=0.0005`: calibrado por grilla walk-forward: el óptimo está en el borde inferior (poco decaimiento) dentro de las 7 ligas v1 -- **no se calibró re-evaluando sobre la serie completa por liga**, es una limitación conocida de esta versión.
- `home_advantage=0.27` en escala log-lambda: confirmado empíricamente mejor que 0.17/0.37 en la misma grilla (no es un valor por defecto sin probar).
- Calibración post-hoc (isotónica, Platt) **evaluada y descartada**: empeora el modelo (ver Métricas).

## Métricas (walk-forward, out-of-sample, `reports/18`, `20`, `21`) -- solo v1

La tabla siguiente mide las 7 ligas v1. Las 14 ligas de expansión con
goles activado tienen su propia evidencia walk-forward, más débil en
cobertura histórica pero real (mismo gate, no evaluación directa como
tarjetas) -- ver `reports/66_expansion_leagues_audit.md`, no mezclada aquí.

| modelo | log_loss goles | 1X2 log_loss | AUC (>2.5) | ECE |
|---|---|---|---|---|
| `league_base` | 0.4848 | 1.0674 | 0.842 | 0.0053 |
| `team_poisson` | 0.4818 | 1.0580 | 0.845 | 0.0027 |
| `dixon_coles` | 0.4869 | 1.0499 | 0.841 | 0.0095 |
| `dixon_coles + residual` (opt-in, sin mercado) | -- | 1.0448 | -- | -- |
| `dixon_coles + residual` (con mercado como feature) | -- | 1.0295 | -- | -- |
| **`market` (des-vigorizado, benchmark duro)** | -- | **1.0003** | -- | 0.0523 |

**El mercado gana 1X2 sin discusión** -- ningún modelo estadístico de esta fase roza el cierre de cuotas. El residual aporta en 1X2 (+0.0045 nats sin mercado, +0.0206 con mercado como feature) pero NO en totales de goles (diferencias de ruido, Dixon-Coles ya modela ataque/defensa por equipo directamente).

**Calibración post-hoc**: isotónica y Platt EMPEORAN el modelo ya calibrado (log-loss 0.4504 sin calibrar → 0.4600 isotónica, 0.4506 Platt; ECE 0.0055 → 0.0066 → 0.0077). Conclusión de `reports/20`: no aplicar.

**ROI a staking plano** sobre la cuota real de cierre (no des-vigorizada), apostando al lado con mayor EV positivo del modelo: **-12.61%** (23,664 apuestas de 26,191 partidos, `reports/21`). Negativo, consistente con "el mercado gana" -- no es una sorpresa que amerite investigar.

## Limitaciones conocidas

- **Techo del mercado**: ningún modelo de esta fase compite con el cierre de cuotas en 1X2 -- el valor está en tener una línea propia coherente, no en batir al mercado.
- **`xi` calibrado con optimismo leve**: se eligió con walk-forward sobre el MISMO subconjunto de las tablas finales (superficie plana, sesgo estimado ≤~0.001 nats, ver `reports/18`).
- **CLV real no medible con esta base**: solo se capturó la cuota de CIERRE, no una cuota temprana de referencia -- apostar exactamente al cierre da CLV=0% por construcción, no una medida real de si el modelo "le gana" al movimiento de línea.
- **ROI de backtest no es evidencia de rentabilidad futura**: margen del bookmaker ya incluido en la cuota; el ROI negativo medido es consistente con eso, no con "el modelo funciona pero perdimos por mala suerte".
- **Estabilidad por año**: log-loss (línea >2.5) estable entre 0.676 y 0.697 en 2017-2026 sin colapsos agudos (`reports/21`) -- pero no se re-evaluó `xi` con más años por liga.
- Residual con mercado como feature: sigue lejos del propio mercado (1.0295 vs. 1.0003) -- no lo reemplaza, solo lo usa como un insumo más.
