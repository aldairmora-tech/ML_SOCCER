# Diagnóstico Premier League (8) -- proceso de "arreglar liga por liga"

## Actualizacion (2026-11-09) — ajuste del nivel de goles de la temporada

**Veredicto: RECHAZADO.** No cambia el modelo de goles: multiplicar las lambdas por el ratio reciente de goles reales sobre esperados no mejora de forma estable los totales.

### Que se midio
Modelo de goles de produccion (dixon_coles, config del manifest) en walk-forward sin mirar el futuro, reajuste semanal. Variante: lambdas × f = (A + k) / (E + k), con A y E los goles reales y esperados de la liga en los ultimos D dias. Rejilla D ∈ {60, 120, 240}, k ∈ {25, 75, 200}: 9 variantes. Datos hasta el 2026-11-08. Criterio fijado antes de abrir las pruebas en `scripts/experiment_ajuste_goles_temporada.py`: elegir en DEV, y en T1, T2 y T3 bajar el log-loss de totales (O1.5, O2.5, O3.5), no empeorar el ECE de O2.5 ni el de O3.5 en mas de 0.005 ni el log-loss 1X2 en mas de 0.001, con IC95 del bootstrap pareado del delta acumulado bajo cero.

### Tabla por ventana
| Ventana | Fechas | n | log-loss totales base → variante | ECE O2.5 | ECE O3.5 | log-loss 1X2 | sesgo goles base (esp − real) |
|---|---|---|---|---|---|---|---|
| DEV | 2012-08-13 a 2016-03-05 | 1418 | 0.6370 → 0.6372 | 0.0462 → 0.0534 | 0.0419 → 0.0527 | 0.9944 → 0.9947 | +0.022 |
| T1 | 2016-03-05 a 2019-09-26 | 1302 | 0.6137 (no se evaluó la variante) | 0.0404 | 0.0389 | 0.9541 | -0.107 |
| T2 | 2019-09-26 a 2023-04-17 | 1386 | 0.6075 (no se evaluó la variante) | 0.0228 | 0.0130 | 0.9993 | +0.016 |
| T3 | 2023-04-17 a 2026-11-07 | 1309 | 0.6124 (no se evaluó la variante) | 0.0523 | 0.0456 | 1.0122 | -0.139 |

### Criterio aplicado
Falla el paso 1: la mejor variante en DEV (240_200, D días y k goles) no baja el log-loss de totales (+0.0002). No se abrieron las ventanas de prueba con la variante. Una sola ronda, limpia.

### Como leer el resultado
Lo motivo el post-mortem de voletas del 02-08/11: en sep-oct 2026 la base registra 2.96 goles por partido, contra 2.65-2.78 en todos los anios desde 2007. En la historia, el desvio reciente de goles de la liga no sirve para predecir el siguiente tramo: la rejilla casi siempre elige el encogimiento maximo (k = 200), es decir, casi no mover nada.

### Decision
Produccion sin cambios. El aumento de goles de 2026 queda en observacion con partidos nuevos; el mercado ya lo descuenta, asi que en voletas manda la probabilidad de mercado para los Under de goles.

Reproduccion: [scripts/experiment_ajuste_goles_temporada.py](../scripts/experiment_ajuste_goles_temporada.py), salida `picks_log/experiment_ajuste_goles_temporada.json`.


## Actualización (2026-11-01) -- evaluación del candidato Under 7.5

El scan scripts/scan_no_override_leagues_corners_lines.py (2026-10-28)
tenía dos ventanas disjuntas disponibles y encontró Corners-Under 7.5
positiva en ambas:

| Línea/lado | W1 (2021-23) | W2 (2023-25) |
|---|---:|---:|
| Under 7.5 | +16.49% (n=237) | +5.68% (n=304) |

No hubo una combinación Over positiva en las dos ventanas. Se volvió a
evaluar Under 7.5 con scripts/audit_production_picks.py, las cuotas
1xbet y las predicciones con reentreno anual:

| Ventana anual | ROI Under 7.5 |
|---|---:|
| 2021-22 | +25.4% (n=198) |
| 2022-23 | -9.0% (n=104) |
| 2023-24 | -26.6% (n=197) |
| 2024-25 | +42.0% (n=223) |
| 2025-26 | -3.4% (n=144) |

Pooled: +8.92% (n=866; IC95% [-4.3,+22.4]). El ROI agregado Under
para todas las líneas es +3.85% (n=5165; IC95% [-3.7,+11.1]), también
mixto por temporada. Los resultados anualizados no sostienen el candidato
7.5 del scan de dos ventanas.

**Decisión vigente:** excluir Corners completo. Over tiene evidencia
negativa; Under y la línea 7.5 no mantienen el signo en las cinco
temporadas y sus intervalos incluyen cero. Se retira Corners-Under del
flujo hasta que haya evidencia positiva estable. Cards y 1X2 no cambian.

## Resumen

Backtest histórico sin leakage (reentrenando con corte temporal), validado
en ventanas disjuntas (`--test-end`). Conclusión:

- **No hay edge de selección confiable con las features actuales.** Los
  sesgos por lado/línea no son estables entre ventanas (ver tabla abajo):
  lo que se ve en una ventana grande se invierte o se diluye en la
  siguiente.
- **Ronda 2 (features prestadas de otras ligas)**: ninguna de las 4
  transfiere de forma limpia a Premier League. Tres empeoran o son
  inconsistentes; la cuarta (XI en Cards) mejora en 2 de 3 ventanas
  anuales pero el mercado Cards en esta liga es en sí mismo muy volátil
  (+12% / -7.5% / -3.3% en el baseline), así que no se puede distinguir
  una mejora real de ruido.
- **Decisión operativa**: no aplicar ningún filtro de selección adicional
  ni ninguna de las 4 features prestadas en Premier League. Servir los 3
  mercados con la configuración de producción actual (sin cambios).

## Paso (a)-(c): baseline y desagregación por lado/línea, 2 ventanas disjuntas

Ventanas: W1 cutoff 2021-10-24 / test-end 2023-10-24; W2 cutoff 2023-10-24
/ test-end 2025-10-24 (archivos
`backtest_historico_premier_baseline_w1_2021-10-24.json` y
`..._w2_2023-10-24.json`).

| Mercado | Lado | W1 (2021-23) | W2 (2023-25) | Patrón |
|---|---|---:|---:|---|
| 1X2 (goles) | home | n=140, -6.04% | n=337, -23.37% | negativo en ambas, pero magnitud muy distinta |
| 1X2 (goles) | draw | n=139, -17.09% | n=340, +1.29% | **se invierte** |
| 1X2 (goles) | away | n=117, -33.49% | n=293, -13.93% | negativo en ambas |
| Corners | Under | n=1362, +8.43% | n=2027, -4.11% | **se invierte** |
| Corners | Over | n=1234, -1.66% | n=630, -4.27% | negativo en ambas, chico |
| Cards | Over | -- (sin cuota confiable) | n=840, -3.83% | solo 1 ventana |
| Cards | Under | -- (sin cuota confiable) | n=375, +11.92% | solo 1 ventana |

Lectura: ningún sesgo por lado/línea se sostiene de forma limpia en las 2
ventanas grandes. El único candidato con la misma dirección en ambas
ventanas es "away" en 1X2 (negativo ambas veces, -33.49% y -13.93%), pero
la magnitud cambia demasiado (factor ~2.4x) como para tratarlo como señal
estable sin una tercera ventana -- no se investigó más a fondo porque la
Ronda 2 (features prestadas) tampoco mostró mejora en 1X2/goles y cerrar
esta liga no depende de resolverlo. Cards no tiene cobertura de cuota
confiable antes de ~2023, igual que en La Liga.

## Ronda 2 -- features "prestadas" de otras ligas

Mismas 4 features que se probaron en La Liga (564), aplicadas a Premier
League (8) y validadas en las 2 ventanas disjuntas grandes (2021-23,
2023-25) vía `scripts/experiment_premier_enriched.py`:

| Feature agregada | Funciona en | W1 (2021-23) | W2 (2023-25) | Veredicto |
|---|---|---:|---:|---|
| SOT en Corners | La Liga 2 (567) | Corners +3.64% -> -0.42% | Corners -4.15% -> -4.72% | Empeora en ambas -> **Descartada** |
| Tiros bloqueados en Cards | La Liga 2 (567) | (sin cuota Cards) | Cards +1.03% -> -2.25% | Empeora -> **Descartada** |
| Crosses precisos en Corners | Argentina (636) | Corners +3.64% -> +0.50% | Corners -4.15% -> -3.29% | Peor en W1, "menos malo" pero sigue negativo en W2 -> **Inconsistente, descartada** |
| XI/alineación en Cards | Portugal (462) | (sin cuota Cards) | Cards +1.03% -> +2.45% | Solo 1 ventana disponible -- requiere validación adicional (ver abajo) |

(Baseline de referencia sin override: Corners W1 +3.64% n=2596, Corners W2
-4.15% n=2657, Cards W2 +1.03% n=1215.)

### Validación extra de XI en Cards (3 ventanas anuales disjuntas)

La única feature que mejoraba el baseline (W2, 2023-25) es XI/alineación
en Cards, pero solo había 1 ventana con cuota de Cards disponible en el
primer corte. Se repitió el experimento con el panel de 3 ventanas
anuales disjuntas que ya usa `picks_log/CROSS_LIGA_SIGNALS_2026-10-24.md`
para Cards (2023-24 / 2024-25 / 2025-26, las únicas con cobertura de cuota
confiable) vía `scripts/experiment_premier_xi_cards_validate.py`:

| Ventana | Baseline Cards | XI en Cards | Diferencia |
|---|---:|---:|---:|
| W1 2023-24 | n=562, +12.02% | n=626, +14.12% | mejora (+2.1pp) |
| W2 2024-25 | n=618, -7.55% | n=552, -4.04% | mejora (+3.5pp) |
| W3 2025-26 | n=252, -3.33% | n=249, -4.93% | **empeora (-1.6pp)** |

**Veredicto: inconcluso, descartada.** Mejora en 2 de 3 ventanas pero se
invierte en la tercera, y el baseline mismo oscila violentamente entre
ventanas (+12.02% / -7.55% / -3.33%) -- el mercado de Cards en esta liga
es demasiado ruidoso (muestras de ~250-620 picks por ventana anual) para
separar una mejora real de 2-4pp de la varianza del propio mercado. No se
cumple la regla de oro (consistencia de dirección en todas las ventanas).

**Conclusión de la Ronda 2**: ninguna de las 4 features transferidas de
otras ligas aporta una mejora reproducible a Premier League. Igual que en
La Liga, esto descarta la hipótesis de "falta una señal ya existente en
el código".

## Receta aplicada a Premier League

- Goles, Corners, Cards: **sin cambios** respecto a la configuración de
  producción actual (`scripts/predict_per_league.py`, registro liga 8).
  No se encontró ningún filtro de selección ni feature prestada que
  mejore de forma consistente en ventanas disjuntas.
- No se investigó más a fondo el sesgo "away" en 1X2 (negativo en ambas
  ventanas grandes, pero con magnitud muy distinta) porque no hay
  evidencia de que una feature nueva lo resuelva, y el patrón no alcanza
  el estándar de 2-3 ventanas consistentes sin una tercera ventana que
  no se justificó generar solo para esto.

## Conclusión final

Después de (a) baseline en 2 ventanas disjuntas, (b)-(c) desagregación
por lado/línea sin sesgo estable, y (d) las 4 features prestadas de la
Ronda 2 (una descartada por falta de consistencia tras validación extra
en 3 ventanas), **se cierra esta liga en el estado actual de producción**.
Cualquier mejora futura necesitaría datos que hoy no existen en el
pipeline (lineups confirmados pre-partido, lesiones, cuotas en vivo), no
más ingeniería sobre lo ya disponible -- mismo diagnóstico que en La Liga
(564).

## Archivos de origen

- `backtest_historico_premier_baseline_w1_2021-10-24.json` / `..._w2_2023-10-24.json` -- baseline, paso (a)-(c).
- `scripts/experiment_premier_enriched.py` -- Ronda 2, las 4 features, 2 ventanas grandes.
- `scripts/experiment_premier_xi_cards_validate.py` -- validación extra de XI en Cards, 3 ventanas anuales.
