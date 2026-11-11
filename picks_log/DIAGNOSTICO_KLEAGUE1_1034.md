# Diagnóstico K League 1 / Corea del Sur (1034) -- proceso de "arreglar liga por liga"

## Actualizacion (2026-11-09) — ajuste del nivel de goles de la temporada

**Veredicto: RECHAZADO.** No cambia el modelo de goles: multiplicar las lambdas por el ratio reciente de goles reales sobre esperados no mejora de forma estable los totales.

### Que se midio
Modelo de goles de produccion (team_poisson, config del manifest) en walk-forward sin mirar el futuro. Variante: lambdas × f = (A + k) / (E + k), con A y E los goles reales y esperados de la liga en los ultimos D dias. Rejilla D ∈ {60, 120, 240}, k ∈ {25, 75, 200}: 9 variantes. Datos hasta el 2026-11-08. Criterio fijado antes de abrir las pruebas en `scripts/experiment_ajuste_goles_temporada.py`: elegir en DEV, y en T1, T2 y T3 bajar el log-loss de totales (O1.5, O2.5, O3.5), no empeorar el ECE de O2.5 ni el de O3.5 en mas de 0.005 ni el log-loss 1X2 en mas de 0.001, con IC95 del bootstrap pareado del delta acumulado bajo cero.

### Tabla por ventana
| Ventana | Fechas | n | log-loss totales base → variante | ECE O2.5 | ECE O3.5 | log-loss 1X2 | sesgo goles base (esp − real) |
|---|---|---|---|---|---|---|---|
| DEV | 2013-03-04 a 2016-05-10 | 769 | 0.6152 → 0.6156 | 0.0287 → 0.0349 | 0.0106 → 0.0126 | 1.0595 → 1.0590 | +0.027 |
| T1 | 2016-05-10 a 2019-07-18 | 754 | 0.6222 (no se evaluó la variante) | 0.0314 | 0.0075 | 1.0624 | -0.029 |
| T2 | 2019-07-18 a 2022-09-23 | 690 | 0.6248 (no se evaluó la variante) | 0.0159 | 0.0115 | 1.0596 | -0.020 |
| T3 | 2022-09-23 a 2025-11-30 | 714 | 0.6213 (no se evaluó la variante) | 0.0112 | 0.0114 | 1.0800 | +0.013 |

### Criterio aplicado
Falla el paso 1: la mejor variante en DEV (240_200, D días y k goles) no baja el log-loss de totales (+0.0003). No se abrieron las ventanas de prueba con la variante. Una sola ronda, limpia.

### Como leer el resultado
Lo motivo el post-mortem de voletas del 02-08/11: en sep-oct 2026 la base registra 2.96 goles por partido, contra 2.65-2.78 en todos los anios desde 2007. En la historia, el desvio reciente de goles de la liga no sirve para predecir el siguiente tramo: la rejilla casi siempre elige el encogimiento maximo (k = 200), es decir, casi no mover nada.

### Decision
Produccion sin cambios. El aumento de goles de 2026 queda en observacion con partidos nuevos; el mercado ya lo descuenta, asi que en voletas manda la probabilidad de mercado para los Under de goles.

Reproduccion: [scripts/experiment_ajuste_goles_temporada.py](../scripts/experiment_ajuste_goles_temporada.py), salida `picks_log/experiment_ajuste_goles_temporada.json`.


## Resumen

Backtest histórico sin leakage, validado en **3 ventanas disjuntas**
para Corners (2 para 1X2, sin cuota confiable antes de 2021-10-24;
Cards nunca genera picks EV>0 en ninguna ventana evaluada -- sin
decisión posible ahí). Esta liga ES la fuente nativa de la feature de
tiros bloqueados en Cards (`build_kleague1_cards_rows_with_blocked`, ya
en su propio `cards_builder` de producción) -- no se prueba aquí como
"prestada"; SOT y crosses sí son genuinamente prestadas para Corners,
junto con XI para Cards. Conclusión:

- **Corners "Over": negativo en las 3 ventanas sin excepción**
  (-16.32%/-0.49%/-1.20%, magnitud decreciente) -- se excluye,
  confirmado sin rescate con SOT ni crosses (aunque ambas muestran
  "Over" ligeramente positivo en W1 bajo el override, eso no es el
  baseline de producción y no cambia la decisión). **"Under": mixto**
  (-14.55%/+12.88%/-10.71%, positivo solo en la ventana intermedia) --
  no cumple el criterio estricto, se mantiene; ninguna feature lo
  estabiliza en el baseline real (SOT lo muestra negativo en ambas
  ventanas grandes, pero de nuevo con una feature ajena a producción).
- **1X2 "away": negativo en ambas ventanas con cuota** (-20.62%/
  -15.81%) -- se excluye. **"home": POSITIVO en ambas ventanas**
  (+7.81%/+7.55%, consistente y con muestra razonable n=33/75) --
  señal genuinamente positiva, se mantiene sin necesidad de
  restricción adicional. **"draw"**: muestra ínfima y se invierte
  (-67.24% en n=14, +40.28% en n=15) -- sin evidencia confiable en
  ningún sentido, se mantiene habilitado sin destacarlo.
- **Cards: nunca genera picks EV>0** en ninguna de las 3 ventanas --
  nada que decidir.
- **Ronda 2 (SOT y crosses para Corners; XI para Cards)**: ninguna
  rescata "Over" en el baseline real ni estabiliza "Under"; XI no
  cambia Corners/1X2 y Cards sigue sin muestra.

## Paso (a)-(c): baseline y desagregación por lado, 3 ventanas disjuntas

Ventanas: W0 cutoff 2019-10-24/test-end 2021-10-24; W1 cutoff
2021-10-24/test-end 2023-10-24; W2 cutoff 2023-10-24/test-end 2025-10-24.

| Mercado | Lado | W0 (2019-21) | W1 (2021-23) | W2 (2023-25) |
|---|---|---:|---:|---:|
| Corners | Over | n=913, -16.32% | n=686, -0.49% | n=678, -1.20% |
| Corners | Under | n=500, -14.55% | n=534, +12.88% | n=884, -10.71% |
| 1X2 | home | -- (sin cuota) | n=33, +7.81% | n=75, +7.55% |
| 1X2 | draw | -- (sin cuota) | n=14, -67.24% | n=15, +40.28% |
| 1X2 | away | -- (sin cuota) | n=132, -20.62% | n=301, -15.81% |

Totales originales por ventana (sin desagregar): W0 Corners -15.70%
(n=1413, sin 1X2/Cards); W1 Corners +5.36% (n=1220), 1X2 -19.02%
(n=179); W2 Corners -6.58% (n=1562), 1X2 -9.18% (n=391).

## Ronda 2 -- features genuinamente "prestadas" aquí

Solo SOT y crosses son realmente "prestadas" para Corners (tiros
bloqueados ya es nativo); XI se probó para Cards. Validadas en las 2
ventanas disjuntas grandes (2021-23, 2023-25) vía
`scripts/experiment_kleague1_enriched.py`:

| Feature agregada | Fuente | Corners Over W1/W2 | Corners Under W1/W2 | Veredicto |
|---|---|---:|---:|---|
| SOT en Corners | La Liga 2 (567) | +1.79%/-5.59% | -0.67%/-15.17% | "Over" se invierte en W1 bajo esta feature ajena (no es el baseline); "Under" se ve negativo en ambas pero igual, feature ajena -> **No cambia la receta** |
| Crosses precisos en Corners | Argentina (636) | +2.34%/-10.53% | +1.57%/-12.02% | Mismo patrón: "Over" se invierte en W1 bajo el override; "Under" sigue mixto -> **No cambia la receta** |
| XI/alineación en Cards | Portugal (462) | -0.49%/-1.20% (= baseline) | +12.88%/-10.71% (= baseline) | No cambia Corners/1X2, Cards sin muestra -> **Descartada** |

**Conclusión de la Ronda 2**: ninguna feature prestada cambia la receta
de producción. El hecho de que SOT y crosses muestren "Over" positivo
en W1 es un artefacto de usar una feature que NO está en el baseline
real -- la decisión de excluir "Over" se basa en el baseline de
producción (negativo en las 3 ventanas sin excepción), no en estas
variantes.

## Receta aplicada a K League 1

- **Corners: excluir el lado "Over".** Negativo en las 3 ventanas sin
  excepción en el baseline de producción. "Under" se mantiene (mixto,
  sin evidencia suficiente para excluirlo).
- **1X2: excluir solo el lado "away".** Negativo en ambas ventanas con
  cuota. "Home" se mantiene -- señal positiva real en ambas ventanas
  (+7.81%/+7.55%), no se restringe el mercado solo a ese lado porque
  "draw" no es catastrófico, solo con muestra insuficiente. "Draw" se
  mantiene sin evidencia confiable.
- **Cards: sin cambios.** Nunca genera picks EV>0 en esta liga.

**Aplicado en producción** (2026-10-25): se agregó la entrada `1034`
en `LEAGUE_SELECTION_OVERRIDES` (`scripts/generate_picks_per_league.py`),
con `exclude_corners_sides: {"over"}` y
`exclude_1x2_sides: {"away"}`. Verificado con un `build_candidates` de
prueba que las otras ligas no se ven afectadas.

## Conclusión final

(a) baseline en 3 ventanas disjuntas para Corners (2 para 1X2), (b)-(c)
desagregación por lado con 2 exclusiones de lado razonables
(Corners-Over, 1X2-away) y una señal positiva genuina mantenida
(1X2-home), (d) Ronda 2 con SOT/crosses/XI confirmando que ninguna
cambia la receta -- **se cierra esta liga**. Caso similar en estructura
a Argentina (636) y Serie B (651): un lado de Corners limpio para
excluir, el otro mixto sin rescate; en 1X2, "away" es el lado limpio
para excluir y "home" es una señal positiva genuina mantenida (como en
Ligue1/301, Allsvenskan/573 y Argentina/636).

**Esta es la última liga del proceso "liga por liga"** -- con el
cierre de K League 1, las 29 ligas de `LEAGUE_REGISTRY` quedan
procesadas.

## Archivos de origen

- `backtest_historico_kleague1_baseline_w0_2019-10-24.json` /
  `w1_2021-10-24` / `w2_2023-10-24` -- baseline, paso (a)-(c).
- `scripts/experiment_kleague1_enriched.py` -- Ronda 2, 3 features
  prestadas (SOT/crosses corners, XI cards), 2 ventanas disjuntas
  grandes.
