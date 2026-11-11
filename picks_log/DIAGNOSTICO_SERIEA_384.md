# Diagnóstico Serie A / Italia (384) -- proceso de "arreglar liga por liga"

## Actualizacion (2026-11-09) — ajuste del nivel de goles de la temporada

**Veredicto: NO VALIDADO, CON SENAL.** No cambia el modelo de goles: multiplicar las lambdas por el ratio reciente de goles reales sobre esperados no mejora de forma estable los totales.

### Que se midio
Modelo de goles de produccion (dixon_coles, config del manifest) en walk-forward sin mirar el futuro, reajuste semanal. Variante: lambdas × f = (A + k) / (E + k), con A y E los goles reales y esperados de la liga en los ultimos D dias. Rejilla D ∈ {60, 120, 240}, k ∈ {25, 75, 200}: 9 variantes. Datos hasta el 2026-11-08. Criterio fijado antes de abrir las pruebas en `scripts/experiment_ajuste_goles_temporada.py`: elegir en DEV, y en T1, T2 y T3 bajar el log-loss de totales (O1.5, O2.5, O3.5), no empeorar el ECE de O2.5 ni el de O3.5 en mas de 0.005 ni el log-loss 1X2 en mas de 0.001, con IC95 del bootstrap pareado del delta acumulado bajo cero.

### Tabla por ventana
| Ventana | Fechas | n | log-loss totales base → variante | ECE O2.5 | ECE O3.5 | log-loss 1X2 | sesgo goles base (esp − real) |
|---|---|---|---|---|---|---|---|
| DEV | 2008-09-08 a 2013-03-25 | 1799 | 0.6176 → 0.6175 | 0.0257 → 0.0250 | 0.0291 → 0.0178 | 1.0100 → 1.0108 | -0.015 |
| T1 | 2013-03-25 a 2017-10-08 | 1680 | 0.6223 → 0.6211 | 0.0303 → 0.0347 | 0.0335 → 0.0276 | 0.9839 → 0.9839 | -0.059 |
| T2 | 2017-10-08 a 2022-04-24 | 1781 | 0.6190 → 0.6170 | 0.0466 → 0.0437 | 0.0334 → 0.0372 | 0.9838 → 0.9843 | -0.086 |
| T3 | 2022-04-24 a 2026-11-07 | 1676 | 0.6118 → 0.6113 | 0.0333 → 0.0283 | 0.0438 → 0.0319 | 0.9948 → 0.9935 | +0.118 |

### Criterio aplicado
Variante elegida en DEV: 60_200 (delta DEV -0.0001). T1: delta -0.0013, cumple; T2: delta -0.0020, cumple; T3: delta -0.0006, cumple. IC95 del delta acumulado: [-0.0026, +0.0001] (no queda entero bajo cero). Una sola ronda, limpia.

### Como leer el resultado
Lo motivo el post-mortem de voletas del 02-08/11: en sep-oct 2026 la base registra 2.96 goles por partido, contra 2.65-2.78 en todos los anios desde 2007. Desde agosto 2026 (fuera del criterio), el sesgo del modelo base es -0.47 goles por partido y con la variante -0.35. En la historia, el desvio reciente de goles de la liga no sirve para predecir el siguiente tramo: la rejilla casi siempre elige el encogimiento maximo (k = 200), es decir, casi no mover nada.

### Decision
Produccion sin cambios. El aumento de goles de 2026 queda en observacion con partidos nuevos; el mercado ya lo descuenta, asi que en voletas manda la probabilidad de mercado para los Under de goles.

Reproduccion: [scripts/experiment_ajuste_goles_temporada.py](../scripts/experiment_ajuste_goles_temporada.py), salida `picks_log/experiment_ajuste_goles_temporada.json`.


## Resumen

Backtest histórico sin leakage, validado en **3 ventanas disjuntas**
para Corners (2 para 1X2, sin cuota confiable antes de 2021-10-24) y 1
para Cards. Conclusión:

- **Corners: "Over" pierde fuerte y de forma consistente en las 3
  ventanas** (-18.52%, -16.14%, -12.04%). "Under" es positivo en 2 de
  3 (+2.51%, +5.70%) pero se invierte en la más reciente (-10.45%) --
  no se excluye (sin evidencia consistente de pérdida), pero tampoco
  se trata como señal confirmada. Se excluye solo "Over".
- **1X2: los 3 lados negativos en ambas ventanas con cuota.** "Draw"
  es el más volátil (-36.74% -> -8.73%); "away" el más estable
  (-4.08%, -8.15%); "home" negativo en ambas con magnitud muy distinta
  (-1.03%, -14.31%). Ningún lado es servible -- se excluye el mercado
  completo.
- **Cards: 1 sola ventana (W2), negativo en ambos lados** (Over
  -16.21%, Under -4.70%, n=986). Sin cambios, cubierto por la regla
  global "solo Under" que ya lo deja en territorio leve.
- **Ronda 2 (features prestadas): hallazgo interesante pero
  descartado por inconsistencia de lado** -- "crosses" (Argentina/636)
  mejora el ROI pooled de Corners en AMBAS ventanas (W1 -5.18% ->
  +0.11%, W2 -11.05% -> -3.62%), pero el lado que se beneficia se
  INVIERTE entre ventanas (Under +12.30% y Over -13.37% en W1; Over
  +1.35% y Under -5.75% en W2) -- la misma señal de ruido que ya
  descartó el proyecto en otras ligas, solo que aquí aparece en el
  agregado en vez de en un lado fijo. No se aplica.

## Paso (a)-(c): baseline y desagregación, 3 ventanas disjuntas

Ventanas: W0 cutoff 2019-10-24/test-end 2021-10-24; W1 cutoff
2021-10-24/test-end 2023-10-24; W2 cutoff 2023-10-24/test-end
2025-10-24.

| Mercado | Lado | W0 (2019-21) | W1 (2021-23) | W2 (2023-25) |
|---|---|---:|---:|---:|
| Corners | Over | n=1895, -18.52% | n=1515, -16.14% | n=893, -12.04% |
| Corners | Under | n=1569, +2.51% | n=1525, +5.70% | n=1475, -10.45% |
| 1X2 | home | -- (sin cuota) | n=152, -1.03% | n=357, -14.31% |
| 1X2 | draw | -- (sin cuota) | n=68, -36.74% | n=197, -8.73% |
| 1X2 | away | -- (sin cuota) | n=85, -4.08% | n=191, -8.15% |
| Cards | Over | -- (sin cuota) | -- (sin cuota) | n=569, -16.21% |
| Cards | Under | -- (sin cuota) | -- (sin cuota) | n=417, -4.70% |

Corners Over: negativo con magnitud decreciente pero consistente en
las 3 ventanas -- señal de exclusión robusta. Corners Under: positivo
2/3 veces, se invierte en la ventana más reciente -- insuficiente para
aceptarlo como señal, pero tampoco hay evidencia para excluirlo. 1X2:
todos los lados negativos en ambas ventanas, sin excepción.

## Ronda 2 -- features "prestadas" de otras ligas

Las 4 features estándar (Serie A usa builders genéricos), validadas en
las 2 ventanas disjuntas grandes (2021-23, 2023-25) vía
`scripts/experiment_seriea_enriched.py`:

| Feature agregada | Funciona en | Corners pooled W1/W2 | Over W1/W2 | Under W1/W2 | Veredicto |
|---|---|---:|---:|---:|---|
| SOT en Corners | La Liga 2 (567) | -4.24%/-12.28% | -14.27%/-14.56% | +5.32%/-11.02% | No mejora de forma consistente -> **Descartada** |
| Tiros bloqueados en Cards | La Liga 2 (567) | (afecta indirectamente) | -16.18%/-9.73% | +4.59%/-9.35% | Cards empeora (-11.34% -> -13.36%) -> **Descartada** |
| Crosses precisos en Corners | Argentina (636) | **+0.11%/-3.62%** (mejora pooled en ambas) | -13.37%/**+1.35%** | **+12.30%**/-5.75% | Mejora el agregado pero el lado que gana se invierte entre ventanas -> **Descartada (ruido)** |
| XI/alineación en Cards | Portugal (462) | (afecta indirectamente) | -16.18%/-9.73% | +4.59%/-9.35% | Cards similar a baseline, no mejora -> **Descartada** |

**Conclusión de la Ronda 2**: "crosses" es la feature más prometedora
encontrada en toda la Ronda 2 de este proceso (primera vez que una
feature prestada mejora el ROI pooled de Corners en ambas ventanas a
la vez), pero al desagregar por lado se ve que el lado que se
beneficia cambia por completo entre ventanas -- exactamente el patrón
de ruido que motivó la regla de oro de este proyecto. Se descarta por
inconsistencia, no por falta de efecto.

## Receta aplicada a Serie A

- **Corners: excluir el lado "Over".** Negativo y consistente en las 3
  ventanas. "Under" se mantiene (sin evidencia suficiente para
  excluirlo, aunque el último dato es negativo).
- **1X2: no servir este mercado.** Los 3 lados negativos en ambas
  ventanas, sin excepción.
- **Cards: sin cambios.** 1 sola ventana, negativo en ambos lados;
  cubierto por la regla global "solo Under".

**Aplicado en producción** (2026-10-24): se agregó la entrada `384` en
`LEAGUE_SELECTION_OVERRIDES` (`scripts/generate_picks_per_league.py`),
con `exclude_corners_sides: {"over"}` y `exclude_markets: {"1X2 (goles)"}`.

## Conclusión final

(a) baseline en 3 ventanas disjuntas, (b)-(c) desagregación con una
exclusión limpia (Corners-Over) y un mercado completo sin lado
servible (1X2), y (d) la Ronda 2 con un hallazgo interesante pero
descartado por inconsistencia de lado (crosses) -- **se cierra esta
liga**. El hallazgo de "crosses" vale la pena recordar si en el futuro
se junta más historial: la mejora pooled fue real y en ambas ventanas,
solo que el mecanismo detrás (qué lado se beneficia) no es estable
todavía.

## Archivos de origen

- `backtest_historico_seriea_baseline_w0_2019-10-24.json` / `w1_2021-10-24` / `w2_2023-10-24` -- baseline, paso (a)-(c).
- `scripts/experiment_seriea_enriched.py` -- Ronda 2, las 4 features, 2 ventanas grandes.

## Reapertura 2026-10-29: XI/alineación titular en Corners -- liga reabierta, cambio aplicado

El cierre de arriba quedó obsoleto en el punto de Corners. `scripts/sweep_corners_xi.py --league-id 384`
(18 configs: 6 half-lives × 3 presets LightGBM) encontró que la línea **10.5 Under** es
positiva en las 3 ventanas disjuntas en **6 de 6 half-lives (100%)** bajo el preset
"reg" (num_leaves=7, min_data_in_leaf=40, learning_rate=0.03, num_iterations=150) --
la robustez cruzada más alta de todo el proyecto (supera el 6/8 de Noruega/444).
Bootstrap (10k resamples) en 3 de los 5 configs evaluables no toca cero:

| half_life | n (pooled) | ROI pooled | bootstrap 95% CI |
|---|---:|---:|---|
| 45 | 458 | +8.87% | [+0.80%, +17.04%] |
| 60 | 463 | +7.92% | [-0.25%, +15.95%] (al filo) |
| **90** | **491** | **+8.73%** | **[+1.00%, +16.39%]** (elegido) |
| 120 | 496 | +6.36% | [-1.25%, +13.94%] (al filo) |
| 180 | 498 | +7.63% | [+0.18%, +15.10%] |

**Validación adicional** (no solo el bootstrap estándar del proyecto):
- **Ablación contra el baseline sin XI** (mismas 3 ventanas): sin XI, la línea 10.5
  Under ya era positiva en W0 (+3.79%) y W1 (+7.36%) pero fallaba en W2 (-5.61%) --
  XI rescata específicamente esa ventana rota, en los 6 half-lives sin excepción.
- **El preset "default" (sin regularizar) NO rescata W2** -- el efecto es específico
  de la regularización media, no un artefacto genérico de "agregar XI siempre ayuda".
- **Gradiente suave en líneas vecinas**: 9.5 y 11.5 muestran un rescate parcial/menos
  consistente, 8.5/12.5 no muestran nada -- la señal está centrada en 10.5, no es un
  pico aislado de comparaciones múltiples.

**Aplicado a producción (2026-10-29)**:
- `scripts/train_serie_a_production.py`: nueva función `build_corners_rows_with_xi`
  (corners genérico half_life=90 + 5 features XI: xi_continuity, xi_delta,
  xi_attenuation, xi_usual_absent_weight, xi_new_starters_count -- el subconjunto
  usado por el sweep, DISTINTO del XI_FEATURE_NAMES de 8 campos que usan
  Portugal/Suecia/Championship para Cards), entrenada con el preset LightGBM "reg"
  (`CORNERS_LGBM_PARAMS`, definido localmente para evitar un import circular con
  `predict_per_league.py` vía `experiment_goals_lgbm_nb` → `experiment_goals_over_under`
  → `load_manifest`). Artefactos regenerados: `serie_a_384_corners_model.txt`,
  `serie_a_384_corners_meta.json`, `serie_a_384_manifest.json`.
- `scripts/predict_per_league.py` línea 98: `corners_builder` de la liga 384 ahora usa
  `build_corners_rows_with_xi_seriea` (importado de `train_serie_a_production`).
- `scripts/generate_picks_per_league.py`: `LEAGUE_SELECTION_OVERRIDES[384]` ahora
  incluye `"corners_lines_allowed": {10.5}` (además de las exclusiones ya existentes).

**Verificación end-to-end**: `predict_match(384, ...)` corre sin errores con el
modelo nuevo; `build_candidates` confirma que la liga 384 solo sirve la línea 10.5
de Corners (otras ligas sin afectar). **Nota metodológica importante**: el harness
genérico `scripts/backtest_historical_roi_v1.py::backtest_league()` SIEMPRE
reentrena con los hiperparámetros LightGBM default (no tiene forma de pasar un
`CountModelConfig` personalizado vía `corners_override`), así que evaluar esta
liga con ese harness NO reproduce el resultado validado (se obtuvo roi≈0% en una
prueba con ese harness, vs. el +8.61% esperado en W2). Se verificó el artefacto
reentrenado reproduciendo manualmente la metodología exacta del sweep (mismo
`build_corners_rows_with_xi` + `CORNERS_LGBM_PARAMS`, mismas 3 ventanas) y SÍ
reproduce el número exacto (n=111, roi=+8.61% en W2) -- cualquier verificación
futura de esta liga debe usar ese camino, no `backtest_league()` directo, si se
quiere confirmar el efecto del preset "reg".
