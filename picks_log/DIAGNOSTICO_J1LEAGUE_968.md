# Diagnóstico J1 League / Japón (968) -- proceso de "arreglar liga por liga"

## Actualizacion (2026-11-09) — ajuste del nivel de goles de la temporada

**Veredicto: NO VALIDADO, CON SENAL.** No cambia el modelo de goles: multiplicar las lambdas por el ratio reciente de goles reales sobre esperados no mejora de forma estable los totales.

### Que se midio
Modelo de goles de produccion (team_poisson, config del manifest) en walk-forward sin mirar el futuro. Variante: lambdas × f = (A + k) / (E + k), con A y E los goles reales y esperados de la liga en los ultimos D dias. Rejilla D ∈ {60, 120, 240}, k ∈ {25, 75, 200}: 9 variantes. Datos hasta el 2026-11-08. Criterio fijado antes de abrir las pruebas en `scripts/experiment_ajuste_goles_temporada.py`: elegir en DEV, y en T1, T2 y T3 bajar el log-loss de totales (O1.5, O2.5, O3.5), no empeorar el ECE de O2.5 ni el de O3.5 en mas de 0.005 ni el log-loss 1X2 en mas de 0.001, con IC95 del bootstrap pareado del delta acumulado bajo cero.

### Tabla por ventana
| Ventana | Fechas | n | log-loss totales base → variante | ECE O2.5 | ECE O3.5 | log-loss 1X2 | sesgo goles base (esp − real) |
|---|---|---|---|---|---|---|---|
| DEV | 2013-03-04 a 2016-08-04 | 1119 | 0.6178 → 0.6178 | 0.0097 → 0.0111 | 0.0089 → 0.0109 | 1.0438 → 1.0438 | +0.037 |
| T1 | 2016-08-04 a 2020-01-05 | 1021 | 0.6133 → 0.6129 | 0.0145 → 0.0114 | 0.0168 → 0.0222 | 1.0477 → 1.0485 | -0.023 |
| T2 | 2020-01-05 a 2023-06-07 | 1134 | 0.6141 → 0.6133 | 0.0086 → 0.0364 | 0.0135 → 0.0162 | 1.0436 → 1.0428 | +0.025 |
| T3 | 2023-06-07 a 2026-11-08 | 1063 | 0.6158 → 0.6155 | 0.0347 → 0.0322 | 0.0056 → 0.0074 | 1.0662 → 1.0664 | -0.024 |

### Criterio aplicado
Variante elegida en DEV: 60_200 (delta DEV -0.0000). T1: delta -0.0004, cumple; T2: delta -0.0007, cumple; T3: delta -0.0003, cumple. IC95 del delta acumulado: [-0.0020, +0.0009] (no queda entero bajo cero). Una sola ronda, limpia.

### Como leer el resultado
Lo motivo el post-mortem de voletas del 02-08/11: en sep-oct 2026 la base registra 2.96 goles por partido, contra 2.65-2.78 en todos los anios desde 2007. Desde agosto 2026 (fuera del criterio), el sesgo del modelo base es -0.31 goles por partido y con la variante -0.17. En la historia, el desvio reciente de goles de la liga no sirve para predecir el siguiente tramo: la rejilla casi siempre elige el encogimiento maximo (k = 200), es decir, casi no mover nada.

### Decision
Produccion sin cambios. El aumento de goles de 2026 queda en observacion con partidos nuevos; el mercado ya lo descuenta, asi que en voletas manda la probabilidad de mercado para los Under de goles.

Reproduccion: [scripts/experiment_ajuste_goles_temporada.py](../scripts/experiment_ajuste_goles_temporada.py), salida `picks_log/experiment_ajuste_goles_temporada.json`.


## Resumen

Backtest histórico sin leakage, validado en **3 ventanas disjuntas**
para Corners (2 para 1X2, sin cuota confiable antes de 2021-10-24;
Cards nunca genera picks EV>0 en ninguna ventana evaluada -- sin
decisión posible ahí). Esta liga ya usa nativamente la feature de
"passes" (pases precisos) en su `corners_builder` de producción
(`build_corners_rows_with_passes`, misma familia que Ligue1/301) -- no
se prueba aquí como "prestada"; SOT y crosses sí son genuinamente
prestadas para Corners (features distintas de passes), junto con tiros
bloqueados y XI para Cards. Conclusión:

- **Corners "Over": negativo en las 3 ventanas sin excepción**
  (-12.87%/-7.40%/-12.71%) -- se excluye, confirmado sin rescate con
  SOT ni crosses (sigue negativo en ambas ventanas grandes con
  cualquiera de las 2). **"Under": mixto** (-8.42%/+13.88%/-1.80%,
  positivo solo en la ventana intermedia) -- no cumple el criterio
  estricto, se mantiene. Nota: SOT y crosses hacen que "Under" aparezca
  negativo en AMBAS ventanas grandes (SOT: -5.26%/-10.44%; crosses:
  -6.09%/-7.56%), pero esto es un resultado de una feature que NO está
  en el baseline de producción -- no cambia el estado ambiguo del
  baseline real, que sigue teniendo una ventana positiva.
- **1X2 "draw": negativo en ambas ventanas con cuota** (-29.64%/
  -34.77%, severo y consistente) -- se excluye. **"home" y "away":
  ambos se invierten de signo entre ventanas** (home +26.28%/-3.92%;
  away -18.25%/+2.04%) -- sin evidencia de sesgo en ningún sentido, se
  mantienen habilitados.
- **Cards: nunca genera picks EV>0** en ninguna de las 3 ventanas --
  nada que decidir.
- **Ronda 2 (SOT y crosses para Corners; tiros bloqueados y XI para
  Cards)**: ninguna cambia la receta de producción -- ni SOT ni
  crosses rescatan "Over"; ambas hacen que "Under" se vea
  consistentemente negativo, pero eso no es el baseline real y no
  justifica excluirlo (sigue siendo ambiguo en producción).

## Paso (a)-(c): baseline y desagregación por lado, 3 ventanas disjuntas

Ventanas: W0 cutoff 2019-10-24/test-end 2021-10-24; W1 cutoff
2021-10-24/test-end 2023-10-24; W2 cutoff 2023-10-24/test-end 2025-10-24.

| Mercado | Lado | W0 (2019-21) | W1 (2021-23) | W2 (2023-25) |
|---|---|---:|---:|---:|
| Corners | Over | n=1597, -12.87% | n=1960, -7.40% | n=636, -12.71% |
| Corners | Under | n=747, -8.42% | n=362, +13.88% | n=2268, -1.80% |
| 1X2 | home | -- (sin cuota) | n=62, +26.28% | n=157, -3.92% |
| 1X2 | draw | -- (sin cuota) | n=30, -29.64% | n=86, -34.77% |
| 1X2 | away | -- (sin cuota) | n=176, -18.25% | n=501, +2.04% |

Totales originales por ventana (sin desagregar): W0 Corners -11.45%
(n=2344, sin 1X2/Cards); W1 Corners -4.08% (n=2322), 1X2 -9.22%
(n=268); W2 Corners -4.19% (n=2904), 1X2 -3.47% (n=744).

## Ronda 2 -- features genuinamente "prestadas" aquí

Solo SOT y crosses son realmente "prestadas" para Corners (passes ya es
nativo); tiros bloqueados y XI se probaron para Cards. Validadas en las
2 ventanas disjuntas grandes (2021-23, 2023-25) vía
`scripts/experiment_j1league_enriched.py`:

| Feature agregada | Fuente | Corners Over W1/W2 | Corners Under W1/W2 | Veredicto |
|---|---|---:|---:|---|
| SOT en Corners | La Liga 2 (567) | -2.58%/-0.70% | -5.26%/-10.44% | "Over" sigue negativo en ambas (menos severo); "Under" se ve negativo en ambas pero con una feature no productiva -> **No cambia la receta** |
| Tiros bloqueados en Cards | La Liga 2 (567) | -7.40%/-12.71% (= baseline) | +13.88%/-1.80% (= baseline) | No cambia Corners/1X2, Cards sin muestra -> **Descartada** |
| Crosses precisos en Corners | Argentina (636) | -2.51%/-3.47% | -6.09%/-7.56% | "Over" sigue negativo en ambas (menos severo); "Under" se ve negativo en ambas pero con una feature no productiva -> **No cambia la receta** |
| XI/alineación en Cards | Portugal (462) | -7.40%/-12.71% (= baseline) | +13.88%/-1.80% (= baseline) | No cambia Corners/1X2, Cards sin muestra -> **Descartada** |

**Conclusión de la Ronda 2**: ni SOT ni crosses rescatan "Over" a
positivo (solo lo hacen menos severo); aunque ambas muestran "Under"
consistentemente negativo, eso es con una feature ajena al baseline de
producción -- no justifica tocar "Under" en la receta real, que sigue
siendo ambiguo (positivo en 1 de 3 ventanas).

## Receta aplicada a J1 League

- **Corners: excluir el lado "Over".** Negativo en las 3 ventanas sin
  excepción, confirmado sin rescate con SOT ni crosses. "Under" se
  mantiene (mixto, sin evidencia suficiente para excluirlo).
- **1X2: excluir solo el lado "draw".** Negativo y severo en ambas
  ventanas con cuota. "Home" y "away" se mantienen (ambos se invierten
  de signo entre ventanas, sin evidencia de sesgo en ningún sentido).
- **Cards: sin cambios.** Nunca genera picks EV>0 en esta liga.

**Aplicado en producción** (2026-10-25): se agregó la entrada `968` en
`LEAGUE_SELECTION_OVERRIDES` (`scripts/generate_picks_per_league.py`),
con `exclude_corners_sides: {"over"}` y
`exclude_1x2_sides: {"draw"}`. Verificado con un `build_candidates` de
prueba que las otras ligas no se ven afectadas.

## Conclusión final

(a) baseline en 3 ventanas disjuntas para Corners (2 para 1X2), (b)-(c)
desagregación por lado con 2 exclusiones de lado razonables
(Corners-Over, 1X2-draw), (d) Ronda 2 con SOT/crosses confirmando que
ninguna rescata "Over" y recordando no confundir el resultado de una
feature prestada con el estado real del baseline de producción para
"Under" -- **se cierra esta liga**. Caso similar en estructura a Liga MX
(743): un lado de Corners limpio para excluir, el otro mixto sin
rescate; en 1X2, "draw" es el único lado limpio, mientras "home" y
"away" se invierten de signo entre ventanas.

## Archivos de origen

- `backtest_historico_j1league_baseline_w0_2019-10-24.json` /
  `w1_2021-10-24` / `w2_2023-10-24` -- baseline, paso (a)-(c).
- `scripts/experiment_j1league_enriched.py` -- Ronda 2, 4 features
  prestadas (SOT/crosses corners, bloqueados/XI cards), 2 ventanas
  disjuntas grandes.
