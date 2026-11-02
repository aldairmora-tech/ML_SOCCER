# Diagnóstico K League 1 / Corea del Sur (1034) -- proceso de "arreglar liga por liga"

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
