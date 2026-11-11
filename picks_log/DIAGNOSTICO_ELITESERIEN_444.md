# Diagnóstico Eliteserien / Noruega (444) -- proceso de "arreglar liga por liga"

## Actualizacion (2026-11-09) — ajuste del nivel de goles de la temporada

**Veredicto: RECHAZADO.** No cambia el modelo de goles: multiplicar las lambdas por el ratio reciente de goles reales sobre esperados no mejora de forma estable los totales.

### Que se midio
Modelo de goles de produccion (team_poisson, config del manifest) en walk-forward sin mirar el futuro. Variante: lambdas × f = (A + k) / (E + k), con A y E los goles reales y esperados de la liga en los ultimos D dias. Rejilla D ∈ {60, 120, 240}, k ∈ {25, 75, 200}: 9 variantes. Datos hasta el 2026-11-08. Criterio fijado antes de abrir las pruebas en `scripts/experiment_ajuste_goles_temporada.py`: elegir en DEV, y en T1, T2 y T3 bajar el log-loss de totales (O1.5, O2.5, O3.5), no empeorar el ECE de O2.5 ni el de O3.5 en mas de 0.005 ni el log-loss 1X2 en mas de 0.001, con IC95 del bootstrap pareado del delta acumulado bajo cero.

### Tabla por ventana
| Ventana | Fechas | n | log-loss totales base → variante | ECE O2.5 | ECE O3.5 | log-loss 1X2 | sesgo goles base (esp − real) |
|---|---|---|---|---|---|---|---|
| DEV | 2018-03-11 a 2020-05-10 | 475 | 0.6179 → 0.6195 | 0.0175 → 0.0162 | 0.0214 → 0.0268 | 1.0679 → 1.0685 | -0.027 |
| T1 | 2020-05-10 a 2022-07-10 | 580 | 0.5950 (no se evaluó la variante) | 0.0306 | 0.0209 | 1.0330 | -0.049 |
| T2 | 2022-07-10 a 2024-09-07 | 545 | 0.6059 (no se evaluó la variante) | 0.0326 | 0.0188 | 1.0115 | -0.034 |
| T3 | 2024-09-07 a 2026-11-07 | 516 | 0.5949 (no se evaluó la variante) | 0.0400 | 0.0370 | 0.9920 | -0.139 |

### Criterio aplicado
Falla el paso 1: la mejor variante en DEV (240_200, D días y k goles) no baja el log-loss de totales (+0.0015). No se abrieron las ventanas de prueba con la variante. Una sola ronda, limpia.

### Como leer el resultado
Lo motivo el post-mortem de voletas del 02-08/11: en sep-oct 2026 la base registra 2.96 goles por partido, contra 2.65-2.78 en todos los anios desde 2007. En la historia, el desvio reciente de goles de la liga no sirve para predecir el siguiente tramo: la rejilla casi siempre elige el encogimiento maximo (k = 200), es decir, casi no mover nada.

### Decision
Produccion sin cambios. El aumento de goles de 2026 queda en observacion con partidos nuevos; el mercado ya lo descuenta, asi que en voletas manda la probabilidad de mercado para los Under de goles.

Reproduccion: [scripts/experiment_ajuste_goles_temporada.py](../scripts/experiment_ajuste_goles_temporada.py), salida `picks_log/experiment_ajuste_goles_temporada.json`.


## Resumen

Backtest histórico sin leakage, validado en **3 ventanas disjuntas**
para Corners (2 para 1X2, sin cuota confiable antes de 2021-10-24).
Conclusión:

- **Corners: "Over" pierde de forma consistente en las 3 ventanas**
  (-1.08%, -8.69%, -14.16% -- empeorando con el tiempo). "Under" es
  negativo solo en la más antigua y positivo/cerca de breakeven en las
  2 más recientes (-7.08%, +2.68%, +0.70%). Se excluye solo "Over".
- **1X2: "draw" y "home" son negativos y severos en ambas ventanas**
  (draw: -42.51%/-27.76%; home: -12.70%/-26.93%). "Away" queda casi en
  breakeven (+0.01%/-5.29%) -- no es una señal positiva real como la
  de Ligue 1 (301), solo "la menos mala" de las 3. Se excluye el
  mercado completo (no hay evidencia suficiente para servir "away" en
  solitario).
- **Cards: muestra insignificante** (n=6-7 en total, incluidas las
  features de la Ronda 2) -- sin datos suficientes para decidir nada.
- **Ronda 2 (features prestadas)**: ninguna mejora Corners; SOT lo
  empeora notablemente en ambas ventanas.

## Paso (a)-(c): baseline y desagregación, 3 ventanas disjuntas

Ventanas: W0 cutoff 2019-10-24/test-end 2021-10-24; W1 cutoff
2021-10-24/test-end 2023-10-24; W2 cutoff 2023-10-24/test-end
2025-10-24.

| Mercado | Lado | W0 (2019-21) | W1 (2021-23) | W2 (2023-25) |
|---|---|---:|---:|---:|
| Corners | Over | n=769, -1.08% | n=1250, -8.69% | n=521, -14.16% |
| Corners | Under | n=948, -7.08% | n=847, +2.68% | n=1307, +0.70% |
| 1X2 | home | -- (sin cuota) | n=29, -12.70% | n=90, -26.93% |
| 1X2 | draw | -- (sin cuota) | n=53, -42.51% | n=134, -27.76% |
| 1X2 | away | -- (sin cuota) | n=160, +0.01% | n=354, -5.29% |

Corners Over: negativo con magnitud creciente en las 3 ventanas --
señal de exclusión consistente, aunque la ventana más antigua era casi
breakeven. Corners Under: mejora con el tiempo, cerca de breakeven en
las 2 ventanas más recientes. 1X2: draw y home claramente negativos en
ambas ventanas (sin excepción, magnitud grande); away es la única con
números moderados, pero su pooled sigue siendo levemente negativo
(ponderando por tamaño de muestra), así que no cumple el estándar de
"señal positiva real" que sí tuvo Ligue1 (301).

## Ronda 2 -- features "prestadas" de otras ligas

Las 4 features estándar (esta liga usa builders genéricos), validadas
en las 2 ventanas disjuntas grandes (2021-23, 2023-25) vía
`scripts/experiment_eliteserien_enriched.py`:

| Feature agregada | Funciona en | Over W1/W2 | Under W1/W2 | Veredicto |
|---|---|---:|---:|---|
| SOT en Corners | La Liga 2 (567) | -11.08%/-25.39% | -1.76%/-5.23% | Empeora mucho ambos lados -> **Descartada** |
| Tiros bloqueados en Cards | La Liga 2 (567) | (sin cambio en Corners) | (sin cambio) | Cards sin muestra suficiente -> **Descartada** |
| Crosses precisos en Corners | Argentina (636) | -9.20%/-10.43% | +2.98%/-0.39% | Marginal, no mejora de forma clara -> **Descartada** |
| XI/alineación en Cards | Portugal (462) | (sin cambio en Corners) | (sin cambio) | Cards sin muestra suficiente -> **Descartada** |

**Conclusión de la Ronda 2**: ninguna feature rescata Corners-Over ni
mejora Corners-Under de forma clara; SOT lo empeora bastante en ambas
ventanas, confirmando que "Over" es un lado genuinamente malo en esta
liga.

## Receta aplicada a Eliteserien

- **Corners: excluir el lado "Over".** Negativo y empeorando en las 3
  ventanas, confirmado con las features prestadas. "Under" se
  mantiene (cerca de breakeven/positivo en las 2 ventanas más
  recientes).
- **1X2: no servir este mercado.** Draw y home severamente negativos
  en ambas ventanas; "away" solo es "la menos mala", no una señal
  positiva real.
- **Cards: sin cambios.** Muestra insignificante (n<10) para decidir
  cualquier cosa.

**Aplicado en producción** (2026-10-24): se agregó la entrada `444` en
`LEAGUE_SELECTION_OVERRIDES` (`scripts/generate_picks_per_league.py`),
con `exclude_corners_sides: {"over"}` y `exclude_markets: {"1X2 (goles)"}`.

## Experimentos adicionales (tras el cierre inicial) -- sin éxito

Antes de pasar a la siguiente liga se probaron 2 ideas más, siguiendo la
regla de oro de validar en las ventanas disponibles:

1. **Ventana extra 2017-19 para intentar una 3ra validación de 1X2
   "away"**: no sirvió -- igual que en W0 (2019-21), el modelo no genera
   ningún pick de 1X2 con EV>0 en ese período (solo 231 picks de
   Corners, con train=448 partidos, muy chico para esta liga). La cuota
   de 1X2 sí existe desde 2017, pero el modelo nunca cruza el umbral de
   EV>0 ahí -- no hay forma de conseguir una 3ra ventana para 1X2 en
   esta liga con los datos actuales.

2. **Shrinkage hacia el mercado en Corners** (0.3/0.5), para ver si
   consolidaba "Under" en terreno claramente positivo. Resultado por
   ventana (ROI de Under):

   | Shrinkage | W0 (2019-21) | W1 (2021-23) | W2 (2023-25) |
   |---|---:|---:|---:|
   | 0 (baseline) | -7.08% | +2.68% | +0.70% |
   | 0.3 | -6.47% | +1.43% | +1.85% |
   | 0.5 | -5.45% | -1.84% | +6.08% |

   **No es consistente entre ventanas** -- mejora en W0 y W2 pero
   empeora (e invierte signo) en W1. Mismo patrón de ruido que
   encontraron La Liga y Superliga con shrinkage genérico:
   **descartado**, no se aplica shrinkage a Corners en esta liga.

## Conclusión final

(a) baseline en 3 ventanas disjuntas, (b)-(c) desagregación con una
exclusión limpia de lado (Corners-Over) y un mercado sin lado
genuinamente servible (1X2), y (d) las 4 features prestadas de la
Ronda 2 sin éxito (SOT incluso empeora) -- **se cierra esta liga**.

## Archivos de origen

- `backtest_historico_eliteserien_baseline_w0_2019-10-24.json` / `w1_2021-10-24` / `w2_2023-10-24` -- baseline, paso (a)-(c).
- `scripts/experiment_eliteserien_enriched.py` -- Ronda 2, las 4 features, 2 ventanas grandes.
- `backtest_historico_eliteserien_baseline_wneg1_2017-10-24.json` -- ventana extra 2017-19 (sin picks de 1X2, sin éxito).
- `backtest_historico_eliteserien_shrink{03,05}_w{0,1,2}_*.json` -- sweep de shrinkage en Corners, las 3 ventanas (descartado, inconsistente).
