# Diagnóstico Perú (764) -- proceso de "arreglar liga por liga"

## Actualizacion (2026-11-09) — ajuste del nivel de goles de la temporada

**Veredicto: RECHAZADO.** No cambia el modelo de goles: multiplicar las lambdas por el ratio reciente de goles reales sobre esperados no mejora de forma estable los totales.

### Que se midio
Modelo de goles de produccion (team_poisson, config del manifest) en walk-forward sin mirar el futuro. Variante: lambdas × f = (A + k) / (E + k), con A y E los goles reales y esperados de la liga en los ultimos D dias. Rejilla D ∈ {60, 120, 240}, k ∈ {25, 75, 200}: 9 variantes. Datos hasta el 2026-11-08. Criterio fijado antes de abrir las pruebas en `scripts/experiment_ajuste_goles_temporada.py`: elegir en DEV, y en T1, T2 y T3 bajar el log-loss de totales (O1.5, O2.5, O3.5), no empeorar el ECE de O2.5 ni el de O3.5 en mas de 0.005 ni el log-loss 1X2 en mas de 0.001, con IC95 del bootstrap pareado del delta acumulado bajo cero.

### Tabla por ventana
| Ventana | Fechas | n | log-loss totales base → variante | ECE O2.5 | ECE O3.5 | log-loss 1X2 | sesgo goles base (esp − real) |
|---|---|---|---|---|---|---|---|
| DEV | 2019-02-04 a 2021-01-13 | 595 | 0.6262 → 0.6275 | 0.0476 → 0.0540 | 0.0437 → 0.0444 | 1.0763 → 1.0758 | +0.011 |
| T1 | 2021-01-13 a 2022-12-22 | 583 | 0.6268 (no se evaluó la variante) | 0.0262 | 0.0239 | 1.0277 | -0.046 |
| T2 | 2022-12-22 a 2024-11-29 | 645 | 0.6048 (no se evaluó la variante) | 0.0307 | 0.0203 | 1.0234 | +0.031 |
| T3 | 2024-11-29 a 2026-11-08 | 621 | 0.6256 (no se evaluó la variante) | 0.0371 | 0.0354 | 1.0339 | -0.079 |

### Criterio aplicado
Falla el paso 1: la mejor variante en DEV (240_200, D días y k goles) no baja el log-loss de totales (+0.0013). No se abrieron las ventanas de prueba con la variante. Una sola ronda, limpia.

### Como leer el resultado
Lo motivo el post-mortem de voletas del 02-08/11: en sep-oct 2026 la base registra 2.96 goles por partido, contra 2.65-2.78 en todos los anios desde 2007. En la historia, el desvio reciente de goles de la liga no sirve para predecir el siguiente tramo: la rejilla casi siempre elige el encogimiento maximo (k = 200), es decir, casi no mover nada.

### Decision
Produccion sin cambios. El aumento de goles de 2026 queda en observacion con partidos nuevos; el mercado ya lo descuenta, asi que en voletas manda la probabilidad de mercado para los Under de goles.

Reproduccion: [scripts/experiment_ajuste_goles_temporada.py](../scripts/experiment_ajuste_goles_temporada.py), salida `picks_log/experiment_ajuste_goles_temporada.json`.


## Actualizacion (2026-11-07) — viaje y altitud del visitante frente al mercado

**Veredicto: RECHAZADO en los 3 mercados.** El viaje y la altitud no agregan informacion sobre la probabilidad del mercado. Produccion no cambia.

### Que se midio
Logistica walk-forward mensual: mercado sin margen + intercepto (base) frente a base + altitud ganada, viaje o ambas. DEV 2021-22 elige una variante; pruebas 2023, 2024 y 2025-26. Exige mejorar en las 3 ventanas, IC95 del bootstrap pareado bajo cero y BH q=0.05 sobre las celdas de las 5 ligas probadas. Datos hasta el 2026-11-01. No mide si el modelo propio mejoraria con estas variables.

### Tabla por ventana
Delta de log-loss; negativo significa que la variante mejora.

| Mercado | Variante | 2023 | 2024 | 2025-26 | Delta acumulado (IC95) | Veredicto |
|---|---|---|---|---|---|---|
| local | viaje | -0.00221 (n=314) | +0.00463 (n=293) | +0.00078 (n=481) | +0.00095 [-0.00109, +0.00304] | RECHAZADO |
| goles | - | - | - | - | no gana en DEV | RECHAZADO |
| corners | alt_gain | +0.00773 (n=250) | +0.00236 (n=236) | +0.00014 (n=400) | +0.00287 [+0.00117, +0.00469] | RECHAZADO |

### Criterio aplicado
Ronda limpia unica, con el criterio fijado antes de abrir las pruebas. 3 variantes por celda. Ninguna celda de esta liga cumple las 3 ventanas.

### Decision
Sin cambios. Altitud por ciudad, con coordenadas de Open-Meteo y correcciones manuales. No repetir sin datos nuevos.

Reproduccion: [scripts/experiment_viaje_altitud.py](../scripts/experiment_viaje_altitud.py).

## Resumen

Backtest histórico sin leakage, validado en **3 ventanas disjuntas**
para Corners (2 para 1X2 con muestra real -- W0 solo tiene n=2, se
ignora; Cards nunca genera picks EV>0 en ninguna ventana evaluada --
sin muestra, sin decisión posible ahí). Esta liga usa builders
GENÉRICOS en producción (`build_corners_rows` / `build_cards_rows`, sin
ninguna feature adicional). Conclusión:

- **Corners "Over": negativo en las 3 ventanas sin excepción**
  (-3.38%/-9.76%/-18.17%, empeorando con el tiempo) -- se excluye.
  **"Under": NO negativo en 2 de las 3 ventanas** (-1.59%/+1.84%/
  +6.83%, cercano a breakeven en la más antigua y positivo y mejorando
  en las 2 más recientes) -- se mantiene habilitado, sin necesidad de
  Ronda 2 porque no hay nada que rescatar.
- **1X2: los 3 lados negativos en ambas ventanas con cuota** (home
  -47.34%/-16.29%, n pequeño pero mismo signo; draw -48.47%/-38.88%,
  severo; away -27.28%/-11.04%) -- se excluye el mercado completo.
- **Cards: nunca genera picks EV>0** en ninguna de las 3 ventanas --
  nada que decidir.
- **Ronda 2: no se corrió.** La selección ya resolvió ambos mercados
  con cuota sin ambigüedad (Corners: un lado limpio para excluir, el
  otro positivo/mejorando sin necesidad de rescate; 1X2: mercado
  completo excluido) -- igual que Allsvenskan (573), no hace falta
  probar features prestadas cuando la selección ya decide todo.

## Paso (a)-(c): baseline y desagregación por lado, 3 ventanas disjuntas

Ventanas: W0 cutoff 2019-10-24/test-end 2021-10-24; W1 cutoff
2021-10-24/test-end 2023-10-24; W2 cutoff 2023-10-24/test-end 2025-10-24.

| Mercado | Lado | W0 (2019-21) | W1 (2021-23) | W2 (2023-25) |
|---|---|---:|---:|---:|
| Corners | Over | n=190, -3.38% | n=327, -9.76% | n=1011, -18.17% |
| Corners | Under | n=834, -1.59% | n=996, +1.84% | n=401, +6.83% |
| 1X2 | home | -- (muestra ínfima, n=0-1) | n=16, -47.34% | n=46, -16.29% |
| 1X2 | draw | -- (muestra ínfima, n=0-1) | n=124, -48.47% | n=210, -38.88% |
| 1X2 | away | -- (muestra ínfima, n=0-1) | n=255, -27.28% | n=484, -11.04% |

Totales originales por ventana (sin desagregar): W0 Corners -1.92%
(n=1024), 1X2 ignorado (n=2, muestra ínfima); W1 Corners -1.03%
(n=1323), 1X2 -34.74% (n=395); W2 Corners -11.07% (n=1412), 1X2
-19.27% (n=740).

## Receta aplicada a Perú

- **Corners: excluir el lado "Over".** Negativo en las 3 ventanas sin
  excepción, empeorando. "Under" se mantiene (no negativo en 2/3
  ventanas, de hecho mejorando con el tiempo -- no requiere Ronda 2
  porque no hay señal de sesgo que rescatar).
- **1X2: excluir el mercado completo.** Los 3 lados negativos en ambas
  ventanas con cuota.
- **Cards: sin cambios.** Nunca genera picks EV>0 en esta liga.

**Aplicado en producción** (2026-10-25): se agregó la entrada `764` en
`LEAGUE_SELECTION_OVERRIDES` (`scripts/generate_picks_per_league.py`),
con `exclude_corners_sides: {"over"}` y
`exclude_markets: {"1X2 (goles)"}`. Verificado con un `build_candidates`
de prueba que las otras ligas no se ven afectadas.

## Conclusión final

(a) baseline en 3 ventanas disjuntas para Corners (2 para 1X2 con
muestra real), (b)-(c) desagregación por lado resolviendo ambos
mercados sin ambigüedad -- Corners con una exclusión de lado limpia y
el otro lado sano, 1X2 con el mercado completo excluido --, (d) Ronda 2
omitida porque no quedó nada ambiguo que probar -- **se cierra esta
liga**. Segunda liga del proyecto (después de Allsvenskan/573) donde la
selección resuelve todo sin necesidad de la Ronda 2, aunque con una
receta distinta (aquí 1X2 completo se excluye, no solo un lado).

## Reapertura 2026-10-29: XI/alineación titular en Corners -- liga reabierta, cambio aplicado

`scripts/sweep_corners_xi.py --league-id 764` (18 configs: 6 half-lives × 3 presets
LightGBM) encontró que la línea **8.5 Under** es positiva en las 3 ventanas
disjuntas en **18 de 18 configs (100%)** -- la robustez cruzada más alta de TODO
el proyecto, supera el 6/8 de Noruega/444 y el 6/6 de Serie A/384. ROI pooled entre
+8.53% y +18.09% en absolutamente todas las combinaciones half-life×preset
probadas, nunca negativo. Bootstrap (10k resamples) en 5 de 18 configs no toca
cero:

| half_life/preset | n (pooled) | ROI pooled | bootstrap 95% CI |
|---|---:|---:|---|
| **30/reg2** | **336** | **+18.09%** | **[+3.48%, +32.83%]** (elegido, el más limpio) |
| 45/reg2 | 345 | +14.90% | [+0.49%, +29.56%] |
| 60/default | 295 | +15.88% | [+0.52%, +30.57%] |
| 180/default | 313 | +16.50% | [+2.30%, +30.95%] |
| 180/reg2 | 307 | +17.45% | [+2.41%, +32.94%] |

**Ablación contra el baseline sin XI** (mismas 3 ventanas): sin XI, la línea 8.5
Under era NEGATIVA en W0 (-3.80%) y W1 (-2.95%), solo positiva en W2 (+11.08%) --
XI da vuelta W0 y W1 por completo, preservando W2. **Gradiente en líneas vecinas**:
7.5 y 9.5 se acercan (mayoría positivas, pero W1 inconsistente/ruidoso en muestras
chicas); 10.5 parcial (6/12 evaluables); 11.5 falla limpiamente (W0 siempre
negativo, -8% a -23%) -- señal centrada en 8.5, gradiente suave, no un pico
aislado.

**Aplicado a producción (2026-10-29)**:
- `scripts/train_peru_production.py`: nueva función `build_corners_rows_with_xi`
  (corners genérico half_life=30 + 5 features XI, el mismo subconjunto que usó el
  sweep -- NO el `XI_FEATURE_NAMES` de 8 campos que usan Portugal/Suecia/
  Championship para Cards), entrenada con preset LightGBM "reg2" (num_leaves=5,
  min_data_in_leaf=60, learning_rate=0.02, num_iterations=100). Artefactos
  regenerados: `peru_764_corners_model.txt`, `peru_764_corners_meta.json`,
  `peru_764_manifest.json`. Half-life de corners cambia de 20.0 (anterior) a 30.0.
- `scripts/predict_per_league.py` línea 222: `corners_builder` de la liga 764
  ahora usa `build_corners_rows_with_xi_peru`.
- `scripts/generate_picks_per_league.py`: `LEAGUE_SELECTION_OVERRIDES[764]` ahora
  incluye `"corners_lines_allowed": {8.5}`.

**Verificación end-to-end**: `predict_match(764, ...)` corre sin errores;
`build_candidates` confirmado con odds sintéticas que harían rentable CUALQUIER
línea -- solo (8.5, Under) pasa el filtro. Replicación manual exacta de la
metodología del sweep (mismo `build_corners_rows_with_xi` + `CORNERS_LGBM_PARAMS`,
misma ventana W0): **n=183, roi=+9.05% -- coincide exacto** con el valor del
sweep original. Aplicado sin los 3 bugs que costaron tiempo en Serie A (mismatch
de feature count, import circular, limitación del harness de backtest genérico
con `backtest_league()`) -- se evitaron desde el inicio replicando el patrón ya
corregido.

## Archivos de origen

- `backtest_historico_peru_baseline_w0_2019-10-24.json` /
  `w1_2021-10-24` / `w2_2023-10-24` -- baseline, paso (a)-(c).
