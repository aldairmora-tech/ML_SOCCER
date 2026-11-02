# Diagnóstico MLS / Estados Unidos-Canadá (779) -- proceso de "arreglar liga por liga"

## Resumen

Backtest histórico sin leakage, validado en **3 ventanas disjuntas**
para Corners (2 para 1X2, sin cuota confiable antes de 2021-10-24; Cards
solo tiene 1 ventana con odds, n=67, insuficiente según la regla de
oro). Esta liga usa builders GENÉRICOS en producción (`build_corners_rows`
/ `build_cards_rows`, sin ninguna feature extra), así que las 4 features
de la Ronda 2 son genuinamente "prestadas" aquí. Conclusión:

- **Corners: ningún lado estable en las 3 ventanas** -- "Over":
  +1.82%/-5.44%/-9.67% (positivo solo en la ventana más antigua);
  "Under": -2.56%/+0.46%/-3.24% (negativo 2/3, sin patrón claro). El
  pooled es negativo en las 3 ventanas (-1.34%/-1.97%/-6.16%). Se
  excluye el mercado completo, confirmado con Ronda 2: SOT y crosses
  empeoran "Over" en ambas ventanas grandes en vez de rescatarlo
  (-5.76%/-11.69% con SOT, -5.61%/-13.05% con crosses, vs -5.44%/
  -9.67% baseline); ninguna estabiliza "Under" a un signo consistente
  en el sentido positivo.
- **1X2 "draw": negativo en ambas ventanas con cuota** (-17.56%/
  -11.29%) -- se excluye. **"away" y "home": ambos se invierten de
  signo entre ventanas** (away -20.25%/+2.77%; home +55.13%/-10.20%,
  muestra ínfima n=14/26) -- sin evidencia de sesgo en ningún sentido,
  se mantienen habilitados.
- **Cards: muestra insuficiente** (solo 1 ventana con odds, n=67,
  pooled +27.42%) -- sin 2da ventana, no se puede decidir nada.
- **Ronda 2 (las 4 features, todas genuinamente prestadas)**: ninguna
  rescata Corners -- SOT y crosses empeoran "Over" en vez de ayudar;
  tiros bloqueados y XI no tocan Corners/1X2 y Cards sigue sin 2da
  ventana.

## Paso (a)-(c): baseline y desagregación por lado, 3 ventanas disjuntas

Ventanas: W0 cutoff 2019-10-24/test-end 2021-10-24; W1 cutoff
2021-10-24/test-end 2023-10-24; W2 cutoff 2023-10-24/test-end 2025-10-24.

| Mercado | Lado | W0 (2019-21) | W1 (2021-23) | W2 (2023-25) |
|---|---|---:|---:|---:|
| Corners | Over | n=899, +1.82% | n=1351, -5.44% | n=1259, -9.67% |
| Corners | Under | n=2331, -2.56% | n=1926, +0.46% | n=1509, -3.24% |
| 1X2 | home | -- (sin cuota) | n=14, +55.13% | n=26, -10.20% |
| 1X2 | draw | -- (sin cuota) | n=78, -17.56% | n=212, -11.29% |
| 1X2 | away | -- (sin cuota) | n=465, -20.25% | n=961, +2.77% |
| Cards | over | -- (sin cuota) | -- (sin odds) | n=18, +33.50% |
| Cards | under | -- (sin cuota) | -- (sin odds) | n=49, +25.19% |

Totales originales por ventana (sin desagregar): W0 Corners -1.34%
(n=3230, sin 1X2/Cards); W1 Corners -1.97% (n=3277), 1X2 -17.98%
(n=557); W2 Corners -6.16% (n=2768), 1X2 +0.00% (n=1199), Cards
+27.42% (n=67).

## Ronda 2 -- las 4 features, todas genuinamente "prestadas"

Validadas en las 2 ventanas disjuntas grandes (2021-23, 2023-25) vía
`scripts/experiment_mls_enriched.py`:

| Feature agregada | Fuente | Corners Over W1/W2 | Corners Under W1/W2 | Veredicto |
|---|---|---:|---:|---|
| SOT en Corners | La Liga 2 (567) | -5.76%/-11.69% | -3.91%/-6.61% | Empeora "Over" en ambas ventanas; "Under" pasa a negativo consistente -> **Descartada** (igual no rescata nada a positivo) |
| Tiros bloqueados en Cards | La Liga 2 (567) | -5.44%/-9.67% (= baseline) | +0.46%/-3.24% (= baseline) | No cambia Corners/1X2, Cards sin 2da ventana -> **Descartada** |
| Crosses precisos en Corners | Argentina (636) | -5.61%/-13.05% | -1.37%/-4.39% | Empeora "Over" en W2 -> **Descartada** |
| XI/alineación en Cards | Portugal (462) | -5.44%/-9.67% (= baseline) | +0.46%/-3.24% (= baseline) | No cambia Corners/1X2, Cards sin 2da ventana -> **Descartada** |

**Conclusión de la Ronda 2**: ninguna feature prestada rescata Corners;
SOT y crosses incluso empeoran "Over" en ambas ventanas grandes.

## Receta aplicada a MLS

- **Corners: excluir el mercado completo.** Ningún lado es estable en
  las 3 ventanas (ambos cambian de signo), pooled negativo en las 3,
  confirmado sin rescate con SOT ni crosses.
- **1X2: excluir solo el lado "draw".** Negativo en ambas ventanas con
  cuota. "Home" y "away" se mantienen (ambos se invierten de signo
  entre ventanas, sin evidencia de sesgo en ningún sentido).
- **Cards: sin cambios.** Solo 1 ventana con odds (n=67), insuficiente
  para decidir.

**Aplicado en producción** (2026-10-25): se agregó la entrada `779` en
`LEAGUE_SELECTION_OVERRIDES` (`scripts/generate_picks_per_league.py`),
con `exclude_markets: {"Corners Over/Under"}` y
`exclude_1x2_sides: {"draw"}`. Verificado con un `build_candidates` de
prueba que las otras ligas no se ven afectadas.

## Conclusión final

(a) baseline en 3 ventanas disjuntas para Corners (2 para 1X2), (b)-(c)
desagregación por lado sin encontrar ningún filtro que rescate Corners
y con "draw" como único lado limpio para excluir en 1X2, (d) Ronda 2
con las 4 features confirmando que ninguna rescata Corners -- **se
cierra esta liga**. Patrón similar al de Besta deild (345): Corners sin
lado estable (ninguno negativo en las 3 sin excepción, pero tampoco
positivo consolidado) y pooled negativo -> exclusión de mercado
completo, mientras que en 1X2 solo un lado (draw) resulta limpio.

## Archivos de origen

- `backtest_historico_mls_baseline_w0_2019-10-24.json` /
  `w1_2021-10-24` / `w2_2023-10-24` -- baseline, paso (a)-(c).
- `scripts/experiment_mls_enriched.py` -- Ronda 2, 4 features
  prestadas, 2 ventanas disjuntas grandes.
