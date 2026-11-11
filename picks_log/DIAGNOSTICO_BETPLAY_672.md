# Diagnóstico BetPlay / Colombia (672) -- proceso de "arreglar liga por liga"

## Actualizacion (2026-11-09) — ajuste del nivel de goles de la temporada

**Veredicto: RECHAZADO.** No cambia el modelo de goles: multiplicar las lambdas por el ratio reciente de goles reales sobre esperados no mejora de forma estable los totales.

### Que se midio
Modelo de goles de produccion (dixon_coles, config del manifest) en walk-forward sin mirar el futuro, reajuste semanal. Variante: lambdas × f = (A + k) / (E + k), con A y E los goles reales y esperados de la liga en los ultimos D dias. Rejilla D ∈ {60, 120, 240}, k ∈ {25, 75, 200}: 9 variantes. Datos hasta el 2026-11-08. Criterio fijado antes de abrir las pruebas en `scripts/experiment_ajuste_goles_temporada.py`: elegir en DEV, y en T1, T2 y T3 bajar el log-loss de totales (O1.5, O2.5, O3.5), no empeorar el ECE de O2.5 ni el de O3.5 en mas de 0.005 ni el log-loss 1X2 en mas de 0.001, con IC95 del bootstrap pareado del delta acumulado bajo cero.

### Tabla por ventana
| Ventana | Fechas | n | log-loss totales base → variante | ECE O2.5 | ECE O3.5 | log-loss 1X2 | sesgo goles base (esp − real) |
|---|---|---|---|---|---|---|---|
| DEV | 2021-01-27 a 2022-07-08 | 622 | 0.6002 → 0.6018 | 0.0311 → 0.0489 | 0.0247 → 0.0230 | 1.0527 → 1.0532 | +0.018 |
| T1 | 2022-07-08 a 2023-12-18 | 674 | 0.5981 (no se evaluó la variante) | 0.0306 | 0.0338 | 1.0544 | -0.027 |
| T2 | 2023-12-18 a 2025-05-29 | 630 | 0.6020 (no se evaluó la variante) | 0.0416 | 0.0249 | 1.0334 | +0.094 |
| T3 | 2025-05-29 a 2026-11-08 | 629 | 0.6133 (no se evaluó la variante) | 0.0726 | 0.0299 | 1.0336 | -0.164 |

### Criterio aplicado
Falla el paso 1: la mejor variante en DEV (60_200, D días y k goles) no baja el log-loss de totales (+0.0015). No se abrieron las ventanas de prueba con la variante. Una sola ronda, limpia.

### Como leer el resultado
Lo motivo el post-mortem de voletas del 02-08/11: en sep-oct 2026 la base registra 2.96 goles por partido, contra 2.65-2.78 en todos los anios desde 2007. En la historia, el desvio reciente de goles de la liga no sirve para predecir el siguiente tramo: la rejilla casi siempre elige el encogimiento maximo (k = 200), es decir, casi no mover nada.

### Decision
Produccion sin cambios. El aumento de goles de 2026 queda en observacion con partidos nuevos; el mercado ya lo descuenta, asi que en voletas manda la probabilidad de mercado para los Under de goles.

Reproduccion: [scripts/experiment_ajuste_goles_temporada.py](../scripts/experiment_ajuste_goles_temporada.py), salida `picks_log/experiment_ajuste_goles_temporada.json`.


## Actualizacion (2026-11-07) — viaje y altitud del visitante frente al mercado

**Veredicto: RECHAZADO en los 3 mercados.** El viaje y la altitud no agregan informacion sobre la probabilidad del mercado. Produccion no cambia.

### Que se midio
Logistica walk-forward mensual: mercado sin margen + intercepto (base) frente a base + altitud ganada, viaje o ambas. DEV 2021-22 elige una variante; pruebas 2023, 2024 y 2025-26. Exige mejorar en las 3 ventanas, IC95 del bootstrap pareado bajo cero y BH q=0.05 sobre las celdas de las 5 ligas probadas. Datos hasta el 2026-11-01. No mide si el modelo propio mejoraria con estas variables.

### Tabla por ventana
Delta de log-loss; negativo significa que la variante mejora.

| Mercado | Variante | 2023 | 2024 | 2025-26 | Delta acumulado (IC95) | Veredicto |
|---|---|---|---|---|---|---|
| local | - | - | - | - | no gana en DEV | RECHAZADO |
| goles | alt_gain | -0.00138 (n=384) | -0.00222 (n=421) | +0.00129 (n=694) | -0.00038 [-0.00272, +0.00187] | RECHAZADO |
| corners | alt_gain | +0.00129 (n=382) | +0.00289 (n=422) | -0.00030 (n=698) | +0.00100 [-0.00074, +0.00271] | RECHAZADO |

### Criterio aplicado
Ronda limpia unica, con el criterio fijado antes de abrir las pruebas. 3 variantes por celda. Ninguna celda de esta liga cumple las 3 ventanas.

### Decision
Sin cambios. Altitud por ciudad, con coordenadas de Open-Meteo y correcciones manuales. No repetir sin datos nuevos.

Reproduccion: [scripts/experiment_viaje_altitud.py](../scripts/experiment_viaje_altitud.py).

## Actualización (2026-11-01) -- revisión de líneas y regla de selección

Se ejecutó scripts/scan_all_leagues_corners_lines.py sobre las tres
ventanas baseline para el lado Under que seguía activo:

| Ventana | ROI Under baseline |
|---|---:|
| W0 (2019-21) | -5.64% (n=524) |
| W1 (2021-23) | -5.66% (n=1258) |
| W2 (2023-25) | +3.16% (n=2093) |

Ninguna línea ni combinación Under de hasta cinco líneas fue positiva en
las tres ventanas con n>=30. La auditoría anual de producción
(scripts/audit_production_picks.py) a cuota 1xbet dio +3.68% en cinco
temporadas (n=4377; IC95% [-2.5,+9.9]), con
ROI por temporada -3.9%, +0.4%, +18.5%, -4.6% y +6.9%; el agregado no
confirma un signo estable.

**Decisión vigente:** excluir Corners completo. Over ya era negativo en
3/3 y Under no tiene una línea positiva confirmada; su resultado mixto
no basta para dejarlo activo por defecto. Se mantienen los overrides
1X2 y Cards existentes. Esta decisión sustituye la receta histórica de
excluir solo Corners-Over.

## Resumen

Backtest histórico sin leakage, validado en **3 ventanas disjuntas**
para Corners (2 para 1X2, sin cuota confiable antes de 2021-10-24; Cards
tiene muestra ínfima en la única ventana con odds, n=10, sin decisión
posible). Esta liga ES la fuente nativa de la feature de SOT en Corners
(`build_betplay_corners_rows_with_sot`, ya en su propio `corners_builder`
de producción) -- no se prueba aquí como "prestada"; solo crosses (para
Corners) y tiros bloqueados/XI (para Cards) son genuinamente prestadas.
Conclusión:

- **Corners "Over": negativo en las 3 ventanas sin excepción**
  (-0.41%/-6.95%/-19.37%, empeorando con el tiempo) -- se excluye.
  **"Under": mixto** (-5.64%/-5.66%/+3.16%, negativo 2/3, positivo en
  la más reciente) -- no cumple el criterio estricto, se mantiene.
  Confirmado con Ronda 2: crosses NO estabiliza "Under" (sigue mixto) y
  empeora "Over" en ambas ventanas grandes en vez de rescatarlo.
- **1X2 "away" y "home": ambos negativos en ambas ventanas con cuota**
  (away -39.75%/-13.04%; home -25.17%/-26.69%, n=56/67, consistente y
  severo) -- se excluyen ambos. **"draw": inconsistente** (+1.61% en
  n=193, -13.51% en n=594) -- se mantiene sin evidencia de sesgo en
  ningún sentido.
- **Cards: muestra ínfima** (n=10 en la única ventana con odds) -- sin
  decisión posible.
- **Ronda 2 (crosses para Corners; tiros bloqueados y XI para Cards)**:
  ninguna cambia la receta -- crosses empeora Corners en ambos lados en
  vez de ayudar; tiros bloqueados y XI no tocan Corners/1X2 y Cards
  sigue sin muestra suficiente.

## Paso (a)-(c): baseline y desagregación por lado, 3 ventanas disjuntas

Ventanas: W0 cutoff 2019-10-24/test-end 2021-10-24; W1 cutoff
2021-10-24/test-end 2023-10-24; W2 cutoff 2023-10-24/test-end 2025-10-24.

| Mercado | Lado | W0 (2019-21) | W1 (2021-23) | W2 (2023-25) |
|---|---|---:|---:|---:|
| Corners | Over | n=453, -0.41% | n=1012, -6.95% | n=468, -19.37% |
| Corners | Under | n=524, -5.64% | n=1258, -5.66% | n=2093, +3.16% |
| 1X2 | home | -- (sin cuota) | n=56, -25.17% | n=67, -26.69% |
| 1X2 | draw | -- (sin cuota) | n=193, +1.61% | n=594, -13.51% |
| 1X2 | away | -- (sin cuota) | n=244, -39.75% | n=478, -13.04% |

Totales originales por ventana (sin desagregar): W0 Corners -3.21%
(n=977, sin 1X2/Cards); W1 Corners -6.23% (n=2270), 1X2 -21.90%
(n=493); W2 Corners -0.95% (n=2561), 1X2 -14.09% (n=1139), Cards
+53.75% (n=10).

## Ronda 2 -- features genuinamente "prestadas" aquí

Solo crosses es realmente "prestada" para Corners (SOT ya es nativo);
tiros bloqueados y XI se probaron para Cards. Validadas en las 2
ventanas disjuntas grandes (2021-23, 2023-25) vía
`scripts/experiment_betplay_enriched.py`:

| Feature agregada | Fuente | Corners Over W1/W2 | Corners Under W1/W2 | Cards W2 | Veredicto |
|---|---|---:|---:|---:|---|
| Crosses precisos en Corners | Argentina (636) | -12.41%/-28.30% | -9.04%/+2.32% | -- | Empeora "Over" en ambas ventanas (vs -6.95%/-19.37% baseline); "Under" sigue mixto -> **Descartada** |
| Tiros bloqueados en Cards | La Liga 2 (567) | -6.95%/-19.37% (= baseline) | -5.66%/+3.16% (= baseline) | +102.07% (n=10, muestra ínfima) | No cambia Corners/1X2, Cards sin muestra suficiente -> **Descartada** |
| XI/alineación en Cards | Portugal (462) | -6.95%/-19.37% (= baseline) | -5.66%/+3.16% (= baseline) | +44.60% (n=7, muestra ínfima) | No cambia Corners/1X2, Cards sin muestra suficiente -> **Descartada** |

**Conclusión de la Ronda 2**: crosses empeora Corners en vez de ayudar
(particularmente "Over", que pasa de -19.37% a -28.30% en W2); ninguna
feature de Cards tiene muestra suficiente para evaluar.

## Receta aplicada a BetPlay

- **Corners: excluir el lado "Over".** Negativo en las 3 ventanas sin
  excepción, confirmado sin rescate (crosses lo empeora). "Under" se
  mantiene (mixto, sin evidencia suficiente para excluirlo).
- **1X2: excluir los lados "away" y "home".** Ambos negativos en las 2
  ventanas con cuota, con muestra razonable (n=56-478). "Draw" se
  mantiene (inconsistente, sin evidencia de sesgo en ningún sentido).
- **Cards: sin cambios.** Muestra ínfima (n=10) en la única ventana
  con odds.

**Aplicado en producción** (2026-10-25): se agregó la entrada `672` en
`LEAGUE_SELECTION_OVERRIDES` (`scripts/generate_picks_per_league.py`),
con `exclude_corners_sides: {"over"}` y
`exclude_1x2_sides: {"away", "home"}`. Verificado con un
`build_candidates` de prueba que las otras ligas no se ven afectadas.

## Conclusión final

(a) baseline en 3 ventanas disjuntas para Corners (2 para 1X2), (b)-(c)
desagregación por lado con exclusión de Corners-Over y de 2 de los 3
lados de 1X2 (away, home), dejando "draw" habilitado sin evidencia en
ningún sentido (mismo patrón que Chile/663, pero aquí con muestra mucho
mayor en "home" y "away"), (d) Ronda 2 con crosses/tiros bloqueados/XI
confirmando que ninguna rescata ni estabiliza nada -- **se cierra esta
liga**. Segunda liga consecutiva (después de Chile/663) donde se
excluyen 2 de los 3 lados de 1X2 a la vez.

## Archivos de origen

- `backtest_historico_betplay_baseline_w0_2019-10-24.json` /
  `w1_2021-10-24` / `w2_2023-10-24` -- baseline, paso (a)-(c).
- `scripts/experiment_betplay_enriched.py` -- Ronda 2, 3 features
  prestadas (crosses corners, blocked/XI cards), 2 ventanas disjuntas
  grandes.
