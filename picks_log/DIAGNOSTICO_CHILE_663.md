# Diagnóstico Chile (663) -- proceso de "arreglar liga por liga"

## Actualizacion (2026-11-09) — ajuste del nivel de goles de la temporada

**Veredicto: RECHAZADO.** No cambia el modelo de goles: multiplicar las lambdas por el ratio reciente de goles reales sobre esperados no mejora de forma estable los totales.

### Que se midio
Modelo de goles de produccion (team_poisson, config del manifest) en walk-forward sin mirar el futuro. Variante: lambdas × f = (A + k) / (E + k), con A y E los goles reales y esperados de la liga en los ultimos D dias. Rejilla D ∈ {60, 120, 240}, k ∈ {25, 75, 200}: 9 variantes. Datos hasta el 2026-11-08. Criterio fijado antes de abrir las pruebas en `scripts/experiment_ajuste_goles_temporada.py`: elegir en DEV, y en T1, T2 y T3 bajar el log-loss de totales (O1.5, O2.5, O3.5), no empeorar el ECE de O2.5 ni el de O3.5 en mas de 0.005 ni el log-loss 1X2 en mas de 0.001, con IC95 del bootstrap pareado del delta acumulado bajo cero.

### Tabla por ventana
| Ventana | Fechas | n | log-loss totales base → variante | ECE O2.5 | ECE O3.5 | log-loss 1X2 | sesgo goles base (esp − real) |
|---|---|---|---|---|---|---|---|
| DEV | 2020-02-02 a 2021-10-12 | 492 | 0.6132 → 0.6130 | 0.0117 → 0.0299 | 0.0231 → 0.0440 | 1.0910 → 1.0899 | +0.061 |
| T1 | 2021-10-12 a 2023-06-21 | 428 | 0.6286 → 0.6297 | 0.0368 → 0.0578 | 0.0522 → 0.0336 | 1.0772 → 1.0775 | -0.001 |
| T2 | 2023-06-21 a 2025-02-28 | 378 | 0.6140 → 0.6137 | 0.0525 → 0.0463 | 0.0141 → 0.0111 | 1.0539 → 1.0539 | -0.085 |
| T3 | 2025-02-28 a 2026-11-07 | 431 | 0.6294 → 0.6306 | 0.0408 → 0.0354 | 0.0299 → 0.0593 | 1.0404 → 1.0406 | -0.064 |

### Criterio aplicado
Variante elegida en DEV: 60_200 (delta DEV -0.0002). T1: delta +0.0011, no cumple; T2: delta -0.0004, cumple; T3: delta +0.0012, no cumple. IC95 del delta acumulado: [-0.0013, +0.0027] (no queda entero bajo cero). Una sola ronda, limpia.

### Como leer el resultado
Lo motivo el post-mortem de voletas del 02-08/11: en sep-oct 2026 la base registra 2.96 goles por partido, contra 2.65-2.78 en todos los anios desde 2007. Desde agosto 2026 (fuera del criterio), el sesgo del modelo base es -0.09 goles por partido y con la variante +0.01. En la historia, el desvio reciente de goles de la liga no sirve para predecir el siguiente tramo: la rejilla casi siempre elige el encogimiento maximo (k = 200), es decir, casi no mover nada.

### Decision
Produccion sin cambios. El aumento de goles de 2026 queda en observacion con partidos nuevos; el mercado ya lo descuenta, asi que en voletas manda la probabilidad de mercado para los Under de goles.

Reproduccion: [scripts/experiment_ajuste_goles_temporada.py](../scripts/experiment_ajuste_goles_temporada.py), salida `picks_log/experiment_ajuste_goles_temporada.json`.


## Resumen

Backtest histórico sin leakage, validado en **3 ventanas disjuntas**
para Corners (2 para 1X2, sin cuota confiable antes de 2021-10-24; Cards
nunca genera picks EV>0 en ningún periodo evaluado, con o sin features
de la Ronda 2 -- sin muestra, sin decisión posible ahí). Esta liga usa
builders GENÉRICOS en producción (`build_corners_rows` /
`build_cards_rows`, sin ninguna feature extra), así que las 4 features
de la Ronda 2 son genuinamente "prestadas" aquí. Conclusión:

- **Corners: ambos lados negativos en las 3 ventanas, sin excepción**
  ("Over": -7.18%/-1.73%/-19.54%; "Under": -6.67%/-10.97%/-5.40%) -- no
  hay ningún lado estable que rescate el mercado. Se excluye el mercado
  completo. Confirmado con Ronda 2: SOT y crosses incluso empeoran el
  pooled en al menos una ventana, ninguno rescata ningún lado.
- **1X2: "away" y "home" negativos en ambas ventanas con cuota** (away
  -0.59%/-17.17%; home -59.81%/-7.75%, muestra pequeña n=20/52 pero
  mismo signo en ambas) -- se excluyen ambos. **"draw": inconsistente y
  con muestra minúscula** (+13.19% en n=15, -48.11% en n=52) -- sin
  evidencia suficiente para excluirlo, se mantiene habilitado (no se
  destaca como señal positiva, solo queda sin excluir porque no cumple
  el criterio de exclusión consistente).
- **Cards: nunca genera picks EV>0** en ninguna de las 2 ventanas
  evaluadas en la Ronda 2 (ni en el baseline original) -- nada que
  decidir.
- **Ronda 2 (las 4 features, todas genuinamente prestadas)**: ninguna
  rescata Corners -- SOT y crosses empeoran el pooled en al menos una
  ventana grande (W1: -4.98%→-10.11% con SOT, →-6.88% con crosses); ni
  tiros bloqueados ni XI tocan Corners/1X2 y nunca generan picks de
  Cards en esta liga.

## Paso (a)-(c): baseline y desagregación por lado, 3 ventanas disjuntas

Ventanas: W0 cutoff 2019-10-24/test-end 2021-10-24; W1 cutoff
2021-10-24/test-end 2023-10-24; W2 cutoff 2023-10-24/test-end 2025-10-24.

| Mercado | Lado | W0 (2019-21) | W1 (2021-23) | W2 (2023-25) |
|---|---|---:|---:|---:|
| Corners | Over | n=950, -7.18% | n=1134, -1.73% | n=407, -19.54% |
| Corners | Under | n=735, -6.67% | n=615, -10.97% | n=1481, -5.40% |
| 1X2 | home | -- (sin cuota) | n=20, -59.81% | n=52, -7.75% |
| 1X2 | draw | -- (sin cuota) | n=15, +13.19% | n=52, -48.11% |
| 1X2 | away | -- (sin cuota) | n=164, -0.59% | n=365, -17.17% |

Totales originales por ventana (sin desagregar): W0 Corners -6.96%
(n=1685, sin 1X2/Cards); W1 Corners -4.98% (n=1749), 1X2 -5.50%
(n=199); W2 Corners -8.45% (n=1888), 1X2 -19.55% (n=469).

## Ronda 2 -- las 4 features, todas genuinamente "prestadas"

Validadas en las 2 ventanas disjuntas grandes (2021-23, 2023-25) vía
`scripts/experiment_chile_enriched.py`:

| Feature agregada | Fuente | Corners Over W1/W2 | Corners Under W1/W2 | Veredicto |
|---|---|---:|---:|---|
| SOT en Corners | La Liga 2 (567) | -6.07%/-16.74% | -16.68%/-6.20% | Empeora "Under" en W1 y el pooled en general -> **Descartada** |
| Tiros bloqueados en Cards | La Liga 2 (567) | -1.73%/-19.54% (= baseline) | -10.97%/-5.40% (= baseline) | No cambia Corners/1X2, Cards nunca genera picks -> **Descartada** |
| Crosses precisos en Corners | Argentina (636) | -2.85%/-17.26% | -16.01%/-4.82% | Mismo patron negativo que el baseline, sin rescate -> **Descartada** |
| XI/alineación en Cards | Portugal (462) | -1.73%/-19.54% (= baseline) | -10.97%/-5.40% (= baseline) | No cambia Corners/1X2, Cards nunca genera picks -> **Descartada** |

**Conclusión de la Ronda 2**: ninguna de las 4 features prestadas
rescata ningún lado de Corners; Cards no genera picks EV>0 en esta liga
con ninguna variante.

## Receta aplicada a Chile

- **Corners: excluir el mercado completo.** Ambos lados negativos en
  las 3 ventanas sin excepción, confirmado sin rescate con SOT ni
  crosses.
- **1X2: excluir los lados "away" y "home".** Ambos negativos en las 2
  ventanas con cuota. "Draw" se mantiene habilitado (inconsistente,
  muestra minúscula, sin evidencia de sesgo en ningún sentido) -- esto
  deja, en la práctica, 1X2 funcionando solo para "draw" en esta liga,
  pero como consecuencia de excluir los otros 2 lados negativos, no
  como una señal positiva validada de "draw" (a diferencia de Ligue1/301
  o Allsvenskan/573, donde el lado que se mantiene SÍ mostró ROI
  positivo consistente).
- **Cards: sin cambios.** Nunca genera picks EV>0 en esta liga.

**Aplicado en producción** (2026-10-25): se agregó la entrada `663` en
`LEAGUE_SELECTION_OVERRIDES` (`scripts/generate_picks_per_league.py`),
con `exclude_markets: {"Corners Over/Under"}` y
`exclude_1x2_sides: {"away", "home"}`. Verificado con un
`build_candidates` de prueba que las otras ligas no se ven afectadas.

## Conclusión final

(a) baseline en 3 ventanas disjuntas para Corners (2 para 1X2), (b)-(c)
desagregación por lado con exclusión de mercado completo en Corners
(ningún lado estable) y exclusión de 2 de los 3 lados de 1X2 (away,
home -- ambos negativos sin excepción), dejando "draw" habilitado sin
evidencia en ningún sentido, (d) Ronda 2 con las 4 features confirmando
que ninguna rescata Corners -- **se cierra esta liga**. Primera liga del
proyecto donde se excluyen 2 de los 3 lados de 1X2 a la vez (en vez de
1 lado, como en 567/636/651, o el mercado completo, como en 72/82/208/
292/462/600/648) dejando solo "draw" habilitado, sin que esto implique
una señal positiva validada para "draw".

## Archivos de origen

- `backtest_historico_chile_baseline_w0_2019-10-24.json` /
  `w1_2021-10-24` / `w2_2023-10-24` -- baseline, paso (a)-(c).
- `scripts/experiment_chile_enriched.py` -- Ronda 2, 4 features
  prestadas, 2 ventanas disjuntas grandes.
