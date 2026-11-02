# Diagnóstico Uruguay (770) -- proceso de "arreglar liga por liga"

## Resumen

Backtest histórico sin leakage, validado en **3 ventanas disjuntas**
para Corners (2 para 1X2, sin cuota confiable antes de 2021-10-24;
Cards nunca genera picks EV>0 en ninguna ventana evaluada -- sin
decisión posible ahí). Esta liga ya usa nativamente una feature de
"off-target" (tiros fuera del arco) en su `cards_builder` de
producción (`build_uruguay_cards_rows_with_off_target`, distinta de
"tiros bloqueados" de La Liga 2/567). Conclusión:

- **Corners "Over": negativo en las 3 ventanas sin excepción**
  (-2.59%/-4.87%/-7.73%, empeorando) -- se excluye. **"Under":
  POSITIVO en las 3 ventanas sin excepción** (+1.53%/+7.18%/+13.47%,
  mejorando con el tiempo) -- señal genuinamente positiva, se mantiene
  sin necesidad de Ronda 2.
- **1X2: los 3 lados negativos en ambas ventanas con cuota** (home
  -23.55%/-13.12%, draw -8.65%/-27.08%, away -25.02%/-12.18%) -- se
  excluye el mercado completo.
- **Cards: nunca genera picks EV>0** en ninguna de las 3 ventanas --
  nada que decidir.
- **Ronda 2: no se corrió.** La selección ya resolvió ambos mercados
  con cuota sin ambigüedad (Corners: un lado limpio para excluir, el
  otro genuinamente positivo; 1X2: mercado completo excluido) --
  tercera liga del proyecto (después de Allsvenskan/573 y Perú/764)
  donde no hace falta la Ronda 2.

## Paso (a)-(c): baseline y desagregación por lado, 3 ventanas disjuntas

Ventanas: W0 cutoff 2019-10-24/test-end 2021-10-24; W1 cutoff
2021-10-24/test-end 2023-10-24; W2 cutoff 2023-10-24/test-end 2025-10-24.

| Mercado | Lado | W0 (2019-21) | W1 (2021-23) | W2 (2023-25) |
|---|---|---:|---:|---:|
| Corners | Over | n=786, -2.59% | n=1022, -4.87% | n=2076, -7.73% |
| Corners | Under | n=381, +1.53% | n=777, +7.18% | n=346, +13.47% |
| 1X2 | home | -- (sin cuota) | n=46, -23.55% | n=111, -13.12% |
| 1X2 | draw | -- (sin cuota) | n=36, -8.65% | n=104, -27.08% |
| 1X2 | away | -- (sin cuota) | n=144, -25.02% | n=386, -12.18% |

Totales originales por ventana (sin desagregar): W0 Corners -1.24%
(n=1167, sin 1X2/Cards); W1 Corners +0.33% (n=1799), 1X2 -22.11%
(n=226); W2 Corners -4.70% (n=2422), 1X2 -14.94% (n=601).

Corners "Under" es el tercer caso del proyecto (después de Championship
/9's "Cards Under" cruzado y Serie A/384's "Under" parcial) con una
señal consistentemente POSITIVA y mejorando en las 3 ventanas, no solo
"menos mala" -- ambos lados de Corners aquí tienen señal limpia y
opuesta (Over negativo, Under positivo, ambos en las 3 ventanas sin
excepción).

## Receta aplicada a Uruguay

- **Corners: excluir el lado "Over".** Negativo en las 3 ventanas sin
  excepción, empeorando. "Under" se mantiene -- señal genuinamente
  positiva en las 3 ventanas, no requiere Ronda 2 ni ninguna otra
  validación adicional más allá de la ya hecha.
- **1X2: excluir el mercado completo.** Los 3 lados negativos en ambas
  ventanas con cuota.
- **Cards: sin cambios.** Nunca genera picks EV>0 en esta liga.

**Aplicado en producción** (2026-10-25): se agregó la entrada `770` en
`LEAGUE_SELECTION_OVERRIDES` (`scripts/generate_picks_per_league.py`),
con `exclude_corners_sides: {"over"}` y
`exclude_markets: {"1X2 (goles)"}`. Verificado con un `build_candidates`
de prueba que las otras ligas no se ven afectadas.

## Conclusión final

(a) baseline en 3 ventanas disjuntas para Corners (2 para 1X2), (b)-(c)
desagregación por lado con una señal doblemente limpia en Corners
(Over negativo y Under positivo, ambos sin excepción en las 3
ventanas) y 1X2 completo excluido, (d) Ronda 2 omitida porque no quedó
nada ambiguo que probar -- **se cierra esta liga**. Tercera liga
(después de 573 y 764) donde la selección resuelve todo sin necesidad
de la Ronda 2, y la primera donde el lado que se mantiene en Corners
muestra una mejora de ROI consistente y creciente en las 3 ventanas, no
solo ausencia de señal negativa.

## Archivos de origen

- `backtest_historico_uruguay_baseline_w0_2019-10-24.json` /
  `w1_2021-10-24` / `w2_2023-10-24` -- baseline, paso (a)-(c).
