# Diagnóstico Superliga / Dinamarca (271) -- proceso de "arreglar liga por liga"

## Actualizacion (2026-11-09) — ajuste del nivel de goles de la temporada

**Veredicto: RECHAZADO.** No cambia el modelo de goles: multiplicar las lambdas por el ratio reciente de goles reales sobre esperados no mejora de forma estable los totales.

### Que se midio
Modelo de goles de produccion (team_poisson, config del manifest) en walk-forward sin mirar el futuro. Variante: lambdas × f = (A + k) / (E + k), con A y E los goles reales y esperados de la liga en los ultimos D dias. Rejilla D ∈ {60, 120, 240}, k ∈ {25, 75, 200}: 9 variantes. Datos hasta el 2026-11-08. Criterio fijado antes de abrir las pruebas en `scripts/experiment_ajuste_goles_temporada.py`: elegir en DEV, y en T1, T2 y T3 bajar el log-loss de totales (O1.5, O2.5, O3.5), no empeorar el ECE de O2.5 ni el de O3.5 en mas de 0.005 ni el log-loss 1X2 en mas de 0.001, con IC95 del bootstrap pareado del delta acumulado bajo cero.

### Tabla por ventana
| Ventana | Fechas | n | log-loss totales base → variante | ECE O2.5 | ECE O3.5 | log-loss 1X2 | sesgo goles base (esp − real) |
|---|---|---|---|---|---|---|---|
| DEV | 2018-07-15 a 2020-08-12 | 481 | 0.6016 → 0.6028 | 0.0304 → 0.0309 | 0.0220 → 0.0397 | 1.0386 → 1.0383 | +0.002 |
| T1 | 2020-08-12 a 2022-09-11 | 435 | 0.6113 (no se evaluó la variante) | 0.0143 | 0.0425 | 1.0595 | +0.007 |
| T2 | 2022-09-11 a 2024-10-09 | 403 | 0.6103 (no se evaluó la variante) | 0.0334 | 0.0340 | 1.0608 | -0.100 |
| T3 | 2024-10-09 a 2026-11-07 | 400 | 0.6065 (no se evaluó la variante) | 0.0400 | 0.0339 | 1.0515 | -0.012 |

### Criterio aplicado
Falla el paso 1: la mejor variante en DEV (240_200, D días y k goles) no baja el log-loss de totales (+0.0012). No se abrieron las ventanas de prueba con la variante. Una sola ronda, limpia.

### Como leer el resultado
Lo motivo el post-mortem de voletas del 02-08/11: en sep-oct 2026 la base registra 2.96 goles por partido, contra 2.65-2.78 en todos los anios desde 2007. En la historia, el desvio reciente de goles de la liga no sirve para predecir el siguiente tramo: la rejilla casi siempre elige el encogimiento maximo (k = 200), es decir, casi no mover nada.

### Decision
Produccion sin cambios. El aumento de goles de 2026 queda en observacion con partidos nuevos; el mercado ya lo descuenta, asi que en voletas manda la probabilidad de mercado para los Under de goles.

Reproduccion: [scripts/experiment_ajuste_goles_temporada.py](../scripts/experiment_ajuste_goles_temporada.py), salida `picks_log/experiment_ajuste_goles_temporada.json`.


## Resumen

Backtest histórico sin leakage, validado en **3 ventanas disjuntas**
para Corners (2 para 1X2 -- sin cuota 1X2 confiable antes de
2021-10-24). Conclusión:

- **1X2: los 3 lados negativos en ambas ventanas con cuota.** Home es
  el más consistente y severo (-46.03%, -19.03%); away y draw también
  negativos en ambas, aunque con magnitud menos estable. Se excluye el
  mercado completo, mismo patrón que Eredivisie (72), Bundesliga (82) y
  Pro League (208).
- **Corners: a diferencia de esas 3 ligas, aquí SÍ hay un lado estable
  para excluir.** "Over" perdió fuerte y de forma consistente en las
  **3** ventanas (-19.35%, -7.22%, -19.41%), mientras "Under" quedó
  cerca de breakeven en las 3 (-4.80%, -4.06%, -0.65%, con tendencia a
  mejorar). Se excluye solo el lado "Over", no el mercado completo --
  primer caso de este tipo entre las ligas cerradas hasta ahora.
- **Ronda 2 (features prestadas)**: ninguna de las 4 mejora Corners
  Over, Corners Under o Cards; varias lo empeoran notablemente (SOT: Over
  pasa de -19.41% a -25.93% en W2).
- **Cards**: solo 1 ventana con cuota confiable (n=74, -1.25%,
  cerca de breakeven); sin cambios, consistente con el resto del
  proyecto.

## Paso (a)-(c): baseline y desagregación, 3 ventanas disjuntas

Ventanas: W0 cutoff 2019-10-24/test-end 2021-10-24; W1 cutoff
2021-10-24/test-end 2023-10-24; W2 cutoff 2023-10-24/test-end
2025-10-24. Nota: liga chica (n_test ~385-420 por ventana de 2 años),
las conclusiones tienen menos potencia estadística que en ligas grandes
como Bundesliga.

| Mercado | Lado | W0 (2019-21) | W1 (2021-23) | W2 (2023-25) |
|---|---|---:|---:|---:|
| Corners | Over | n=1160, -19.35% | n=537, -7.22% | n=509, -19.41% |
| Corners | Under | n=498, -4.80% | n=878, -4.06% | n=1033, -0.65% |
| 1X2 | home | -- (sin cuota) | n=32, -46.03% | n=100, -19.03% |
| 1X2 | draw | -- (sin cuota) | n=29, -25.52% | n=77, -0.70% |
| 1X2 | away | -- (sin cuota) | n=121, -3.42% | n=253, -29.11% |
| Cards | Over | -- (sin cuota) | -- (sin cuota) | n=35, -4.52% |
| Cards | Under | -- (sin cuota) | -- (sin cuota) | n=39, +1.67% |

Corners Over: negativo en las 3 ventanas, sin excepción, con magnitud
severa en 2 de 3 (-19.35%, -19.41%). Corners Under: negativo en las 3
pero mucho más leve y mejorando con el tiempo (-4.80% -> -4.06% ->
-0.65%) -- no hay evidencia de que sea un lado perdedor real, más bien
cerca de breakeven. 1X2: todos los lados negativos en ambas ventanas, el
mercado completo pierde.

## Ronda 2 -- features "prestadas" de otras ligas

Las 4 features estándar (Superliga usa un cards_builder nativo con
"offsides" -- `build_denmark_cards_rows_with_offsides` -- distinto de
"tiros bloqueados"/"XI", así que las 4 siguen siendo "prestadas" aquí),
validadas en las 2 ventanas disjuntas grandes (2021-23, 2023-25) vía
`scripts/experiment_superliga_enriched.py`:

| Feature agregada | Funciona en | W1 Over/Under | W2 Over/Under | Veredicto |
|---|---|---:|---:|---|
| SOT en Corners | La Liga 2 (567) | -6.45%/-5.02% | -25.93%/-4.31% | Empeora Over en W2 (-19.41%->-25.93%) -> **Descartada** |
| Tiros bloqueados en Cards | La Liga 2 (567) | (sin cambio en Corners) | Cards -1.25% -> -14.65% | Empeora mucho -> **Descartada** |
| Crosses precisos en Corners | Argentina (636) | -10.09%/-4.38% | -18.74%/-2.43% | Peor en ambas ventanas para Over -> **Descartada** |
| XI/alineación en Cards | Portugal (462) | (sin cambio en Corners) | Cards -1.25% -> -12.22% | Empeora mucho -> **Descartada** |

**Conclusión de la Ronda 2**: ninguna feature mejora Corners (ni Over ni
Under) ni Cards -- todas empeoran o quedan iguales. El hallazgo de
selección (excluir solo "Over" en Corners, excluir 1X2 completo) sigue
siendo la mejor receta disponible; no hace falta ingeniería de features
adicional para esta liga.

## Receta aplicada a Superliga

- **1X2 (goles): no servir este mercado.** Los 3 lados negativos en
  ambas ventanas con cuota.
- **Corners: excluir solo el lado "Over".** Negativo y severo en las 3
  ventanas; "Under" se mantiene (cerca de breakeven, mejorando con el
  tiempo, sin evidencia de pérdida real).
- **Cards: sin cambios.** Solo 1 ventana con cuota confiable, cerca de
  breakeven; las features prestadas lo empeoran bastante, así que no se
  toca el cards_builder nativo (offsides).

**Aplicado en producción** (2026-10-24): se agregó la entrada `271` en
`LEAGUE_SELECTION_OVERRIDES` (`scripts/generate_picks_per_league.py`),
excluyendo "1X2 (goles)" por completo y el lado "over" de Corners. Esto
requirió extender el mecanismo con un nuevo campo
`exclude_corners_sides` (análogo a `exclude_1x2_sides`, ya usado para
Championship/9) -- primera liga que necesita exclusión de lado
específico en Corners en vez de excluir el mercado completo.

## Experimentos adicionales (tras el cierre inicial) -- sin éxito

Antes de pasar a la siguiente liga se probaron 2 ideas más para intentar
sacarle más jugo a esta liga, siguiendo la regla de oro de validar en
las 3 ventanas disponibles:

1. **Cards en ventanas anuales más finas** (2024-10-24/2025-10-24 y
   2025-10-24/hoy, el mismo patrón que usa
   `picks_log/CROSS_LIGA_SIGNALS_2026-10-24.md`): no sirvió -- la
   ventana 2025-26 no tiene cuota de Cards todavía para esta liga (0
   picks), así que sigue habiendo solo 1 ventana utilizable (n=37 en
   2024-25, ambos lados negativos: Over -17.18%, Under -10.91%,
   muestras muy chicas). Confirma que no hay nada más que hacer con
   Cards por ahora.

2. **Shrinkage hacia el mercado en Corners** (0.3/0.5/0.7), para ver si
   rescataba el lado "Under" (cerca de breakeven) hacia territorio
   claramente positivo. Resultado por ventana (ROI de Under):

   | Shrinkage | W0 (2019-21) | W1 (2021-23) | W2 (2023-25) |
   |---|---:|---:|---:|
   | 0 (baseline) | -4.80% | -4.06% | -0.65% |
   | 0.3 | -6.60% | -4.60% | +0.71% |
   | 0.7 | -7.07% | -1.90% | +3.92% |

   **No es consistente entre ventanas** -- empeora en W0, es mixto en
   W1, y solo mejora en W2. Mismo patrón de ruido que encontró La Liga
   con shrinkage genérico (`picks_log/DIAGNOSTICO_LA_LIGA_564.md`):
   **descartado**, no se aplica shrinkage a Corners en esta liga.

## Conclusión final

(a) baseline en 3 ventanas disjuntas, (b)-(c) desagregación con un
sesgo de lado estable en Corners ("Over" pierde, "Under" cerca de
breakeven) y ningún lado positivo en 1X2, y (d) las 4 features
prestadas de la Ronda 2 sin éxito -- **se cierra esta liga**. A
diferencia de las últimas 3 ligas cerradas (72, 82, 208), aquí el
proceso de desagregación SÍ encontró un filtro de lado útil para
Corners en vez de tener que excluir el mercado completo -- confirma que
el patrón "todos los lados pierden" de las ligas anteriores no es
automático, hay que desagregar cada vez (regla de oro).

## Archivos de origen

- `backtest_historico_superliga_baseline_w0_2019-10-24.json` / `w1_2021-10-24` / `w2_2023-10-24` -- baseline, paso (a)-(c).
- `scripts/experiment_superliga_enriched.py` -- Ronda 2, las 4 features, 2 ventanas grandes.
- `backtest_historico_superliga_cards_w2425_2024-10-24.json` / `w2526_2025-10-24` -- intento de ventanas anuales para Cards (sin éxito, sin cuota en 2025-26).
- `backtest_historico_superliga_shrink{03,05,07}_w{0,1,2}_*.json` -- sweep de shrinkage en Corners, las 3 ventanas (descartado, inconsistente).
