# Diagnóstico Chile (663) -- proceso de "arreglar liga por liga"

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
