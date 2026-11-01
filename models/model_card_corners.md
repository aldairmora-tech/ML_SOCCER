# Model Card -- Córners (Binomial Negativa / LightGBM-Poisson)

## Datos usados

- **Ligas**: 7 ligas v1 (IDs `[8, 9, 636, 672, 968, 82, 779]`).
- **Partidos**: 117,992 con corners target válido en toda la base; 68,176 filas de ajuste de PRODUCCIÓN en las 7 ligas v1 (`artifacts/manifest.json::n_corners_rows`); 44,713 filas de conteo evaluables tras el ensamblado walk-forward completo (medición, no entrenamiento de producción). Aparte, `n_corners_cl_rows=71,878` corresponde al booster separado de Champions League (fit v1+CL, sin servir).
- **Split**: walk-forward, 8 ventanas idénticas a goles/tarjetas.
- **Target**: `features/corners_target.py` -- corners totales y por lado (home/away), sin prórroga, solo `value_source='explicit'` en ambos lados (`fixture_statistics` type_id=34) -- un corner real no registrado y rellenado en 0 por normalización NUNCA es un target válido.
- **Ligas de expansión** (`reports/66_expansion_decision.json`): 18 de las 24 ligas candidatas tienen corners activado en serving, cada una con un booster DEDICADO propio (`artifacts/corners_<league_id>_model.txt`) -- nunca el booster compartido de v1. Estrategia elegida empíricamente por backtest en cada liga: 15 "pooled" (v1+liga) y 3 "standalone" (solo esa liga) entre las 18 activas. Métricas propias en `reports/66_expansion_leagues_audit.md` (walk-forward real, mismo gate que v1), no mezcladas con la tabla de abajo porque se midieron en poblaciones distintas.

## Features

| feature | fuente | ventana temporal |
|---|---|---|
| Forma de córners propia/rival (for/against, rolling 5, N efectivo) | `features/build_form_features.py` sobre `build_corners_stat_rows` | decaimiento `half_life=60d`, `season_reset_retain_fraction=0.7` |
| Forma de tiros propia | idem, sobre `build_shots_stat_rows` | igual |
| `corners_per_shot` (Estilo) | `features/build_style_features.py` -- ratio de SUMAS ponderadas dentro de la ventana, no promedio de ratios partido a partido (confirmado, ver `tests/test_build_form_features.py`) | derivado de Forma |
| Elo propio/rival | `features/elo.py` | histórico completo |
| Contexto (descanso, congestión, posición en tabla) | `features/build_context_features.py` | expanding window |
| `is_home` | -- | -- |

Modelo: LightGBM objetivo Poisson (media condicional) + dispersión NB2 por liga (`models/count_dispersion.py`, método de momentos sobre residuos de la ventana de ENTRENAMIENTO, nunca del bloque a predecir).

## Supuestos

- **Sobredispersión verificada empíricamente, no asumida**: ratio varianza/media = 1.21 (totales), 1.61 (por equipo) -- confirma NB sobre Poisson puro (`reports/19`).
- **Monotonía por construcción**: matriz conjunta NB2 con marginales independientes (`models/count_lines.py`) -- todas las líneas de totales y por equipo derivan de la MISMA matriz.
- Dispersión (`alpha`) reestimada por liga en cada ventana walk-forward, nunca fija a ojo.

## Métricas (walk-forward, `reports/19`, `21`) -- solo v1

La tabla siguiente mide las 7 ligas v1. Las 18 ligas de expansión con
corners activado tienen su propia evidencia walk-forward por liga (mismo
gate, boosters dedicados pooled/standalone) -- ver
`reports/66_expansion_leagues_audit.md`, no mezclada aquí.

| método | log_loss (pooled totales) | ECE | AUC |
|---|---|---|---|
| `league_mean` (baseline) | 0.5841 | 0.0716 | 0.777 |
| `lightgbm_nb` | 0.5675 | 0.0087 | 0.777 |

Mismo conjunto que el mercado (n=10,604, `assert_same_evaluation_set`):

| método | log_loss | ECE |
|---|---|---|
| `league_mean` | 0.5820 | 0.0732 |
| `lightgbm_nb` | 0.5617 | 0.0147 |
| **`market` (Corners Over/Under, benchmark duro)** | 0.5641 | 0.0190 |

**El mercado gana en 6 de 8 líneas de total**, por margen chico (0.002-0.005 nats) -- pero **el modelo le gana al mercado en las 2 líneas de cola** (12.5, 13.5), consistente con menos liquidez/atención del bookmaker ahí. El modelo bate claramente al baseline de liga en las 8 líneas.

**Advertencia del margen del bookmaker**: el overround (`Σ1/odds - 1`) se mide ANTES de des-vigorizar y varía 3.2%-8.2% por liga (`reports/17`) -- las cuotas usadas como benchmark ya incluyen ese margen.

**ROI a staking plano**, línea 9.5, cuota real: **-4.91%** (4,641 apuestas de 10,604 partidos, `reports/21`).

## Limitaciones conocidas

- **Córners por equipo sin benchmark de mercado en esta fase**: existe un mercado real (`market_id=74`, "Team Corners") pero no se evaluó contra el modelo -- el modelo y el baseline sí predicen líneas por equipo, sin punto de comparación de mercado para esa vista específica todavía.
- **CLV no medible**: solo se capturó la cuota de cierre (misma limitación que goles).
- **ROI negativo**, consistente con "el mercado gana" -- no evidencia de que el modelo no sirva, sí evidencia de que no genera valor esperado positivo contra el cierre.
- Sin recalibración post-hoc evaluada específicamente para córners (se evaluó y se descartó para goles en `reports/20`; el mismo patrón de buena calibración base -ECE 0.0087- hace esperable el mismo resultado, pero no se verificó).
