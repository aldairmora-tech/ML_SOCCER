# Diagnóstico Uruguay (770) -- proceso de "arreglar liga por liga"

## Actualizacion (2026-11-09) — ajuste del nivel de goles de la temporada

**Veredicto: RECHAZADO.** No cambia el modelo de goles: multiplicar las lambdas por el ratio reciente de goles reales sobre esperados no mejora de forma estable los totales.

### Que se midio
Modelo de goles de produccion (team_poisson, config del manifest) en walk-forward sin mirar el futuro. Variante: lambdas × f = (A + k) / (E + k), con A y E los goles reales y esperados de la liga en los ultimos D dias. Rejilla D ∈ {60, 120, 240}, k ∈ {25, 75, 200}: 9 variantes. Datos hasta el 2026-11-08. Criterio fijado antes de abrir las pruebas en `scripts/experiment_ajuste_goles_temporada.py`: elegir en DEV, y en T1, T2 y T3 bajar el log-loss de totales (O1.5, O2.5, O3.5), no empeorar el ECE de O2.5 ni el de O3.5 en mas de 0.005 ni el log-loss 1X2 en mas de 0.001, con IC95 del bootstrap pareado del delta acumulado bajo cero.

### Tabla por ventana
| Ventana | Fechas | n | log-loss totales base → variante | ECE O2.5 | ECE O3.5 | log-loss 1X2 | sesgo goles base (esp − real) |
|---|---|---|---|---|---|---|---|
| DEV | 2019-02-04 a 2021-01-11 | 474 | 0.6199 → 0.6213 | 0.0383 → 0.0512 | 0.0221 → 0.0227 | 1.0671 → 1.0673 | +0.048 |
| T1 | 2021-01-11 a 2022-12-19 | 665 | 0.6112 (no se evaluó la variante) | 0.0276 | 0.0207 | 1.0571 | +0.084 |
| T2 | 2022-12-19 a 2024-11-25 | 581 | 0.6075 (no se evaluó la variante) | 0.0203 | 0.0090 | 1.0634 | +0.000 |
| T3 | 2024-11-25 a 2026-11-02 | 597 | 0.6113 (no se evaluó la variante) | 0.0285 | 0.0139 | 1.0468 | +0.005 |

### Criterio aplicado
Falla el paso 1: la mejor variante en DEV (120_200, D días y k goles) no baja el log-loss de totales (+0.0013). No se abrieron las ventanas de prueba con la variante. Una sola ronda, limpia.

### Como leer el resultado
Lo motivo el post-mortem de voletas del 02-08/11: en sep-oct 2026 la base registra 2.96 goles por partido, contra 2.65-2.78 en todos los anios desde 2007. En la historia, el desvio reciente de goles de la liga no sirve para predecir el siguiente tramo: la rejilla casi siempre elige el encogimiento maximo (k = 200), es decir, casi no mover nada.

### Decision
Produccion sin cambios. El aumento de goles de 2026 queda en observacion con partidos nuevos; el mercado ya lo descuenta, asi que en voletas manda la probabilidad de mercado para los Under de goles.

Reproduccion: [scripts/experiment_ajuste_goles_temporada.py](../scripts/experiment_ajuste_goles_temporada.py), salida `picks_log/experiment_ajuste_goles_temporada.json`.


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
