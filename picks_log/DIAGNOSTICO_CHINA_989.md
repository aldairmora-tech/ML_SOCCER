# Diagnóstico China Super League (989) -- proceso de "arreglar liga por liga"

## Actualizacion (2026-11-09) — ajuste del nivel de goles de la temporada

**Veredicto: RECHAZADO.** No cambia el modelo de goles: multiplicar las lambdas por el ratio reciente de goles reales sobre esperados no mejora de forma estable los totales.

### Que se midio
Modelo de goles de produccion (team_poisson, config del manifest) en walk-forward sin mirar el futuro. Variante: lambdas × f = (A + k) / (E + k), con A y E los goles reales y esperados de la liga en los ultimos D dias. Rejilla D ∈ {60, 120, 240}, k ∈ {25, 75, 200}: 9 variantes. Datos hasta el 2026-11-08. Criterio fijado antes de abrir las pruebas en `scripts/experiment_ajuste_goles_temporada.py`: elegir en DEV, y en T1, T2 y T3 bajar el log-loss de totales (O1.5, O2.5, O3.5), no empeorar el ECE de O2.5 ni el de O3.5 en mas de 0.005 ni el log-loss 1X2 en mas de 0.001, con IC95 del bootstrap pareado del delta acumulado bajo cero.

### Tabla por ventana
| Ventana | Fechas | n | log-loss totales base → variante | ECE O2.5 | ECE O3.5 | log-loss 1X2 | sesgo goles base (esp − real) |
|---|---|---|---|---|---|---|---|
| DEV | 2020-03-01 a 2021-08-06 | 250 | 0.6270 → 0.6237 | 0.0754 → 0.0360 | 0.0476 → 0.0253 | 1.0426 → 1.0414 | +0.251 |
| T1 | 2021-08-06 a 2023-01-11 | 383 | 0.6033 → 0.6039 | 0.0249 → 0.0556 | 0.0106 → 0.0314 | 0.9698 → 0.9702 | -0.064 |
| T2 | 2023-01-11 a 2024-06-17 | 359 | 0.6258 → 0.6288 | 0.0336 → 0.0350 | 0.0222 → 0.0260 | 1.0058 → 1.0059 | -0.093 |
| T3 | 2024-06-17 a 2025-11-22 | 361 | 0.5989 → 0.5986 | 0.0315 → 0.0093 | 0.0616 → 0.0396 | 0.9880 → 0.9877 | -0.152 |

### Criterio aplicado
Variante elegida en DEV: 240_200 (delta DEV -0.0033). T1: delta +0.0006, no cumple; T2: delta +0.0030, no cumple; T3: delta -0.0004, cumple. IC95 del delta acumulado: [-0.0014, +0.0035] (no queda entero bajo cero). Una sola ronda, limpia.

### Como leer el resultado
Lo motivo el post-mortem de voletas del 02-08/11: en sep-oct 2026 la base registra 2.96 goles por partido, contra 2.65-2.78 en todos los anios desde 2007. En la historia, el desvio reciente de goles de la liga no sirve para predecir el siguiente tramo: la rejilla casi siempre elige el encogimiento maximo (k = 200), es decir, casi no mover nada.

### Decision
Produccion sin cambios. El aumento de goles de 2026 queda en observacion con partidos nuevos; el mercado ya lo descuenta, asi que en voletas manda la probabilidad de mercado para los Under de goles.

Reproduccion: [scripts/experiment_ajuste_goles_temporada.py](../scripts/experiment_ajuste_goles_temporada.py), salida `picks_log/experiment_ajuste_goles_temporada.json`.


## Resumen

Backtest histórico sin leakage, validado en **3 ventanas disjuntas**
para Corners (2 para 1X2, sin cuota confiable antes de 2021-10-24;
Cards nunca genera picks EV>0 en ninguna ventana evaluada -- sin
decisión posible ahí). Esta liga es un caso único en el proyecto: ya
usa nativamente **tanto SOT en Corners como XI en Cards**, con
implementaciones propias (bespoke) que no reutilizan directamente los
builders de otras ligas (`build_china_corners_rows` /
`build_china_cards_rows` en `scripts/train_china_superleague_production.py`)
-- las únicas 2 de las 4 features estándar que son nativas AQUÍ a la
vez. Solo crosses (Corners) y tiros bloqueados (Cards) son
genuinamente "prestadas". Conclusión:

- **Corners: ningún lado individual cumple el criterio de exclusión,
  pero el pooled es negativo en las 3 ventanas sin excepción**
  (-5.53%/-4.83%/-7.58%). "Over": -16.13%/-12.56%/+5.02% (negativo 2/3,
  positivo en la más reciente). "Under": +2.97%/-1.23%/-9.30%
  (positivo 1/3, negativo 2/3). Se excluye el mercado completo (mismo
  patrón que Brasil/648 y MLS/779: ningún lado estable pero el pooled
  sí lo es). Confirmado con Ronda 2: crosses no rescata nada -- "Over"
  se vuelve aún más volátil (-12.54%→+13.96%); "Under" aparece
  consistentemente negativo con crosses (-5.47%/-3.73%) pero eso es un
  resultado de una feature ajena al baseline de producción, no cambia
  la conclusión sobre el baseline real.
- **1X2: los 3 lados negativos en ambas ventanas con cuota, de forma
  severa** (home -7.85%/-42.16%, draw -15.91%/-12.09%, away -35.91%/
  -45.08%) -- se excluye el mercado completo.
- **Cards: nunca genera picks EV>0** en ninguna ventana -- nada que
  decidir.
- **Ronda 2 (crosses para Corners; tiros bloqueados para Cards)**:
  ninguna rescata ni estabiliza Corners; tiros bloqueados no cambia
  Corners/1X2 y Cards sigue sin muestra.

## Paso (a)-(c): baseline y desagregación por lado, 3 ventanas disjuntas

Ventanas: W0 cutoff 2019-10-24/test-end 2021-10-24; W1 cutoff
2021-10-24/test-end 2023-10-24; W2 cutoff 2023-10-24/test-end 2025-10-24.

| Mercado | Lado | W0 (2019-21) | W1 (2021-23) | W2 (2023-25) |
|---|---|---:|---:|---:|
| Corners | Over | n=544, -16.13% | n=839, -12.56% | n=271, +5.02% |
| Corners | Under | n=678, +2.97% | n=1807, -1.23% | n=1992, -9.30% |
| 1X2 | home | -- (sin cuota) | n=50, -7.85% | n=114, -42.16% |
| 1X2 | draw | -- (sin cuota) | n=71, -15.91% | n=150, -12.09% |
| 1X2 | away | -- (sin cuota) | n=157, -35.91% | n=320, -45.08% |

Totales originales por ventana (sin desagregar): W0 Corners -5.53%
(n=1222, sin 1X2/Cards); W1 Corners -4.83% (n=2646), 1X2 -25.76%
(n=278); W2 Corners -7.58% (n=2263), 1X2 -36.04% (n=584).

## Ronda 2 -- features genuinamente "prestadas" aquí

Solo crosses y tiros bloqueados son realmente "prestadas" (SOT y XI ya
son nativas, de forma bespoke). Validadas en las 2 ventanas disjuntas
grandes (2021-23, 2023-25) vía `scripts/experiment_china_enriched.py`:

| Feature agregada | Fuente | Corners Over W1/W2 | Corners Under W1/W2 | Veredicto |
|---|---|---:|---:|---|
| Crosses precisos en Corners | Argentina (636) | -12.54%/+13.96% | -5.47%/-3.73% | "Over" sigue inestable (empeora W1, se invierte en W2); "Under" aparece negativo en ambas con esta feature ajena al baseline -- no cuenta -> **Descartada** |
| Tiros bloqueados en Cards | La Liga 2 (567) | -12.56%/-7.58% (= baseline) | -1.23%/-9.30% (= baseline) | No cambia Corners/1X2, Cards sin muestra -> **Descartada** |

**Conclusión de la Ronda 2**: ninguna feature prestada estabiliza
ningún lado de Corners a un signo consistente real (en el baseline de
producción); el pooled negativo en las 3 ventanas es la única señal
confiable, y justifica la exclusión completa del mercado.

## Receta aplicada a China Super League

- **Corners: excluir el mercado completo.** Ningún lado individual es
  negativo sin excepción, pero el pooled sí lo es en las 3 ventanas, y
  ninguna feature prestada rescata ningún lado.
- **1X2: excluir el mercado completo.** Los 3 lados negativos y
  severos en ambas ventanas con cuota.
- **Cards: sin cambios.** Nunca genera picks EV>0 en esta liga.

**Aplicado en producción** (2026-10-25): se agregó la entrada `989` en
`LEAGUE_SELECTION_OVERRIDES` (`scripts/generate_picks_per_league.py`),
con `exclude_markets: {"Corners Over/Under", "1X2 (goles)"}`.
Verificado con un `build_candidates` de prueba que las otras ligas no
se ven afectadas.

## Conclusión final

(a) baseline en 3 ventanas disjuntas para Corners (2 para 1X2), (b)-(c)
desagregación por lado sin encontrar ningún lado estable en Corners
pero con pooled negativo consistente, y 1X2 completo negativo en los 3
lados, (d) Ronda 2 (solo 2 features aplicables aquí, ya que 2 de las 4
estándar son nativas) confirmando que ninguna rescata nada -- **se
cierra esta liga**. Mismo patrón de exclusión total que Brasil (648) y
MLS (779): "ningún lado individual estable, pero pooled negativo sin
excepción". Última liga con muestra real del proyecto (quedando solo
K League 1/1034 en `LEAGUE_REGISTRY`).

## Archivos de origen

- `backtest_historico_china_baseline_w0_2019-10-24.json` /
  `w1_2021-10-24` / `w2_2023-10-24` -- baseline, paso (a)-(c).
- `scripts/experiment_china_enriched.py` -- Ronda 2, 2 features
  prestadas (crosses corners, bloqueados cards), 2 ventanas disjuntas
  grandes.
