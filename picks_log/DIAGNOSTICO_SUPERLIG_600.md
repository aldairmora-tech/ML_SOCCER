# Diagnóstico Süper Lig / Turquía (600) -- proceso de "arreglar liga por liga"

## Resumen

Backtest histórico sin leakage, validado en **3 ventanas disjuntas**
para Corners (2 para 1X2, sin cuota confiable antes de 2021-10-24; Cards
solo tiene 1 ventana con picks EV>0, n=89, insuficiente según la regla de
oro -- se necesitan 2-3). Esta liga usa builders GENÉRICOS en producción
(`build_corners_rows` / `build_cards_rows`, sin ninguna feature extra),
así que las 4 features de la Ronda 2 son genuinamente "prestadas" aquí
-- ninguna es nativa. Conclusión:

- **Corners: ambos lados negativos en las 3 ventanas, sin excepción**
  ("Over": -9.39%/-5.03%/-3.24%; "Under": -2.67%/-5.24%/-5.63%) -- no hay
  ningún lado estable que rescate el mercado. Se excluye el mercado
  completo.
- **1X2: los 3 lados severamente negativos en ambas ventanas con
  cuota** (home -61.39%/-58.47%, draw -42.80%/-30.63%, away
  -30.06%/-32.25%) -- la señal de exclusión completa más severa
  encontrada en todo el proyecto hasta ahora (peor que Liga Portugal/462,
  donde "home" al menos se acercaba más a breakeven). Se excluye el
  mercado completo.
- **Cards: muestra insignificante** (solo 1 ventana con picks EV>0,
  n=89, ambos lados positivos +7.80%/+14.23%) -- sin 2da ventana para
  validar, no se puede decidir nada según la regla de oro.
- **Ronda 2 (las 4 features, todas genuinamente prestadas)**: ninguna
  rescata Corners ni 1X2. SOT empeora Corners notablemente (W1 -5.17%
  -> -7.02% pooled, W2 -4.49% -> -12.72% pooled). Tiros bloqueados no
  cambia Corners/1X2 (solo afecta Cards, que sigue sin 2da ventana).
  Crosses es mixto e inconsistente (Over mejora de -10.85% a +0.83% en
  W2 pero Under empeora de -5.63% a -6.76% en la misma ventana, y en W1
  ambos lados empeoran) -- mismo patrón de "la mejora pooled esconde una
  inversión de lado" visto en Serie A/384, descartada. XI no cambia
  Corners/1X2 (solo afecta Cards) y en Cards pasa de +6.05%/+9.61% a
  -4.50% en la única ventana disponible -- sin mejora.

## Paso (a)-(c): baseline y desagregación por lado, 3 ventanas disjuntas

Ventanas: W0 cutoff 2019-10-24/test-end 2021-10-24; W1 cutoff
2021-10-24/test-end 2023-10-24; W2 cutoff 2023-10-24/test-end 2025-10-24.

| Mercado | Lado | W0 (2019-21) | W1 (2021-23) | W2 (2023-25) |
|---|---|---:|---:|---:|
| Corners | Over | n=1670, -9.39% | n=808, -5.03% | n=1148, -3.24% |
| Corners | Under | n=1771, -2.67% | n=1705, -5.24% | n=1265, -5.63% |
| 1X2 | home | -- (sin cuota) | n=42, -61.39% | n=138, -58.47% |
| 1X2 | draw | -- (sin cuota) | n=51, -42.80% | n=175, -30.63% |
| 1X2 | away | -- (sin cuota) | n=179, -30.06% | n=519, -32.25% |
| Cards | over | -- (sin cuota) | -- (sin picks EV>0) | n=64, +7.80% |
| Cards | under | -- (sin cuota) | -- (sin picks EV>0) | n=25, +14.23% |

Totales originales por ventana (sin desagregar): W0 Corners -5.93%
(n=3441, sin 1X2/Cards); W1 Corners -5.17% (n=2513), 1X2 -37.28%
(n=272); W2 Corners -4.49% (n=2413), 1X2 -36.26% (n=832), Cards +9.61%
(n=89).

Tanto Corners como 1X2 pierden en absolutamente todos los lados en
todas las ventanas disponibles -- no hay ningún filtro de lado que
convierta alguno en positivo o siquiera breakeven.

## Ronda 2 -- las 4 features, todas genuinamente "prestadas"

Validadas en las 2 ventanas disjuntas grandes (2021-23, 2023-25) vía
`scripts/experiment_superlig_enriched.py`:

| Feature agregada | Fuente | Corners Over W1/W2 | Corners Under W1/W2 | Cards W2 | Veredicto |
|---|---|---:|---:|---:|---|
| SOT en Corners | La Liga 2 (567) | -10.87%/-10.85% | -5.32%/-13.93% | -- | Empeora pooled en ambas ventanas -> **Descartada** |
| Tiros bloqueados en Cards | La Liga 2 (567) | -5.03%/-3.24% (= baseline) | -5.24%/-5.63% (= baseline) | +6.05% (vs +9.61% baseline) | No cambia Corners/1X2, empeora levemente Cards -> **Descartada** |
| Crosses precisos en Corners | Argentina (636) | -6.67%/+0.83% | -6.29%/-6.76% | -- | Mixto: Over mejora en W2 pero Under empeora en ambas ventanas (y ambos empeoran en W1) -> **Descartada** por inconsistencia de lado |
| XI/alineación en Cards | Portugal (462) | -5.03%/-3.24% (= baseline) | -5.24%/-5.63% (= baseline) | -4.50% (vs +9.61% baseline) | No cambia Corners/1X2, empeora Cards en la única ventana -> **Descartada** |

**Conclusión de la Ronda 2**: ninguna feature prestada rescata Corners ni
1X2; SOT y crosses incluso empeoran Corners en al menos una ventana.
Cards sigue sin segunda ventana para validar nada, con o sin features.

## Receta aplicada a Süper Lig

- **Corners: excluir el mercado completo.** Ambos lados negativos en las
  3 ventanas sin excepción, confirmado sin rescate con las 2 features
  aplicables (SOT, crosses).
- **1X2: excluir el mercado completo.** Los 3 lados severamente
  negativos en ambas ventanas con cuota -- la exclusión más severa del
  proyecto hasta ahora.
- **Cards: sin cambios.** Solo 1 ventana con muestra (n=89), insuficiente
  para decidir nada según la regla de oro; la regla global "solo Under"
  ya cubre esta liga de forma conservadora.

**Aplicado en producción** (2026-10-25): se agregó la entrada `600` en
`LEAGUE_SELECTION_OVERRIDES` (`scripts/generate_picks_per_league.py`),
con `exclude_markets: {"Corners Over/Under", "1X2 (goles)"}`. Verificado
con un `build_candidates` de prueba que las otras ligas no se ven
afectadas.

## Conclusión final

(a) baseline en 3 ventanas disjuntas para Corners (2 para 1X2), (b)-(c)
desagregación por lado sin encontrar ningún filtro que rescate ninguno
de los 2 mercados, (d) las 4 features prestadas probadas sin éxito
(ninguna es nativa en esta liga) -- **se cierra esta liga**. Caso más
severo que Liga Portugal (462): ahí al menos "home" se acercaba más a
breakeven; aquí los 3 lados de 1X2 están entre -30% y -61% en ambas
ventanas, y ambos lados de Corners pierden consistentemente en las 3.

## Archivos de origen

- `backtest_historico_superlig_baseline_w0_2019-10-24.json` /
  `w1_2021-10-24` / `w2_2023-10-24` -- baseline, paso (a)-(c).
- `scripts/experiment_superlig_enriched.py` -- Ronda 2, 4 features
  prestadas, 2 ventanas disjuntas grandes.
