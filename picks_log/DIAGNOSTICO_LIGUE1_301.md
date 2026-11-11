# Diagnóstico Ligue 1 / Francia (301) -- proceso de "arreglar liga por liga"

## Actualizacion (2026-11-09) — ajuste del nivel de goles de la temporada

**Veredicto: RECHAZADO.** No cambia el modelo de goles: multiplicar las lambdas por el ratio reciente de goles reales sobre esperados no mejora de forma estable los totales.

### Que se midio
Modelo de goles de produccion (dixon_coles, config del manifest) en walk-forward sin mirar el futuro, reajuste semanal. Variante: lambdas × f = (A + k) / (E + k), con A y E los goles reales y esperados de la liga en los ultimos D dias. Rejilla D ∈ {60, 120, 240}, k ∈ {25, 75, 200}: 9 variantes. Datos hasta el 2026-11-08. Criterio fijado antes de abrir las pruebas en `scripts/experiment_ajuste_goles_temporada.py`: elegir en DEV, y en T1, T2 y T3 bajar el log-loss de totales (O1.5, O2.5, O3.5), no empeorar el ECE de O2.5 ni el de O3.5 en mas de 0.005 ni el log-loss 1X2 en mas de 0.001, con IC95 del bootstrap pareado del delta acumulado bajo cero.

### Tabla por ventana
| Ventana | Fechas | n | log-loss totales base → variante | ECE O2.5 | ECE O3.5 | log-loss 1X2 | sesgo goles base (esp − real) |
|---|---|---|---|---|---|---|---|
| DEV | 2012-08-06 a 2016-02-29 | 1418 | 0.6214 → 0.6224 | 0.0581 → 0.0510 | 0.0406 → 0.0387 | 1.0234 → 1.0233 | -0.056 |
| T1 | 2016-02-29 a 2019-09-22 | 1302 | 0.6050 (no se evaluó la variante) | 0.0344 | 0.0224 | 1.0023 | -0.071 |
| T2 | 2019-09-22 a 2023-04-16 | 1282 | 0.6183 (no se evaluó la variante) | 0.0338 | 0.0329 | 1.0151 | -0.069 |
| T3 | 2023-04-16 a 2026-11-07 | 1077 | 0.6116 (no se evaluó la variante) | 0.0357 | 0.0282 | 0.9978 | -0.073 |

### Criterio aplicado
Falla el paso 1: la mejor variante en DEV (240_200, D días y k goles) no baja el log-loss de totales (+0.0009). No se abrieron las ventanas de prueba con la variante. Una sola ronda, limpia.

### Como leer el resultado
Lo motivo el post-mortem de voletas del 02-08/11: en sep-oct 2026 la base registra 2.96 goles por partido, contra 2.65-2.78 en todos los anios desde 2007. En la historia, el desvio reciente de goles de la liga no sirve para predecir el siguiente tramo: la rejilla casi siempre elige el encogimiento maximo (k = 200), es decir, casi no mover nada.

### Decision
Produccion sin cambios. El aumento de goles de 2026 queda en observacion con partidos nuevos; el mercado ya lo descuenta, asi que en voletas manda la probabilidad de mercado para los Under de goles.

Reproduccion: [scripts/experiment_ajuste_goles_temporada.py](../scripts/experiment_ajuste_goles_temporada.py), salida `picks_log/experiment_ajuste_goles_temporada.json`.


## Actualización (2026-11-01) -- revisión de líneas y regla de selección

El scan scripts/scan_all_leagues_corners_lines.py (2026-10-28) evaluó las
líneas y combinaciones del lado Under en W0/W1/W2. No encontró ninguna
positiva en las tres ventanas con n>=30.
El ROI Under baseline fue -8.09% (n=1111), -3.84% (n=1150) y -2.31%
(n=798), respectivamente. Over ya era negativo y estable, y la Ronda 2
no lo rescató.

La auditoría anual de producción (scripts/audit_production_picks.py) a
cuota 1xbet dio Corners-Under 0.00% (n=3513; IC95% [-6.9,+7.2]); por
temporada: +3.1%, -6.1%, -3.2%,
-4.8% y +7.8%. No confirma una señal positiva estable para el lado que
quedaba activo.

**Decisión vigente:** excluir Corners completo; no hay una línea Under
positiva confirmada y ambos lados carecen de evidencia positiva
consistente. Se conserva la regla 1X2 solo-home y Cards sin cambios.
Esta decisión sustituye la receta histórica de mantener Corners-Under.

## Resumen

Backtest histórico sin leakage, validado en **3 ventanas disjuntas**
para Corners (2 para 1X2, sin cuota confiable antes de 2021-10-24) y 1
para Cards. Primera liga del proceso con una señal de selección
**positiva** y consistente (1X2 "home"), no solo exclusiones:

- **Corners: "Over" pierde fuerte y de forma MUY consistente en las 3
  ventanas** (-16.08%, -17.28%, -15.68% -- la señal más estable de
  selección encontrada hasta ahora en todo el proyecto). "Under" es
  negativo pero leve y mejorando (-8.09%, -3.84%, -2.31%). Se excluye
  solo "Over".
- **1X2: "home" es POSITIVO en las 2 ventanas con cuota** (+4.06%,
  +3.52%) -- primera señal positiva real y consistente de este
  proceso. "Draw" se invierte por completo (+4.12% -> -32.21%) y
  "away" es negativo en ambas pero con magnitud muy distinta
  (-19.58%, -3.99%). Se restringe 1X2 a servir SOLO "home".
- **Cards: la única ventana disponible (W2) es positiva en ambos
  lados** (Over +7.89%, Under +1.82%, n=755) -- prometedor pero sin
  2da ventana para validar; las features de la Ronda 2 lo empeoran. Sin
  cambios.
- **Ronda 2 (features prestadas)**: ninguna mejora Corners-Over (sigue
  muy negativo con las 4) ni Cards (las 2 relevantes lo empeoran).

## Paso (a)-(c): baseline y desagregación, 3 ventanas disjuntas

Ventanas: W0 cutoff 2019-10-24/test-end 2021-10-24; W1 cutoff
2021-10-24/test-end 2023-10-24; W2 cutoff 2023-10-24/test-end
2025-10-24.

| Mercado | Lado | W0 (2019-21) | W1 (2021-23) | W2 (2023-25) |
|---|---|---:|---:|---:|
| Corners | Over | n=1492, -16.08% | n=1075, -17.28% | n=899, -15.68% |
| Corners | Under | n=1111, -8.09% | n=1150, -3.84% | n=798, -2.31% |
| 1X2 | home | -- (sin cuota) | n=138, +4.06% | n=286, +3.52% |
| 1X2 | draw | -- (sin cuota) | n=128, +4.12% | n=318, -32.21% |
| 1X2 | away | -- (sin cuota) | n=81, -19.58% | n=144, -3.99% |
| Cards | Over | -- (sin cuota) | -- (sin cuota) | n=532, +7.89% |
| Cards | Under | -- (sin cuota) | -- (sin cuota) | n=223, +1.82% |

Corners Over: negativo y con magnitud casi idéntica en las 3 ventanas
(-16%, -17%, -16%) -- la señal de selección más limpia de todo el
proyecto hasta ahora. Corners Under: negativo en las 3 pero cada vez
menos (tendencia a breakeven). 1X2 home: positivo en las 2 ventanas con
cuota, con magnitud parecida (+4.06%, +3.52%) -- señal real, no ruido
de una sola muestra. Draw y away no son servibles (draw se invierte
violentamente, away muy negativo con muestra chica en W1).

## Ronda 2 -- features "prestadas" de otras ligas

Las 4 features estándar (esta liga usa un corners_builder nativo con
"passes" -- `build_corners_rows_with_passes` -- distinto de
SOT/crosses), validadas en las 2 ventanas disjuntas grandes (2021-23,
2023-25) vía `scripts/experiment_ligue1_enriched.py`:

| Feature agregada | Funciona en | Corners Over W1/W2 | Cards W2 (solo si aplica) | Veredicto |
|---|---|---:|---:|---|
| SOT en Corners | La Liga 2 (567) | -23.51%/-12.26% | -- | Empeora W1 fuerte -> **Descartada** |
| Tiros bloqueados en Cards | La Liga 2 (567) | (sin cambio en Corners) | +6.90% pooled (Under -7.50%) | Empeora el lado Under de Cards -> **Descartada** |
| Crosses precisos en Corners | Argentina (636) | -19.70%/-13.50% | -- | Sigue muy negativo -> **Descartada** |
| XI/alineación en Cards | Portugal (462) | (sin cambio en Corners) | +2.92% pooled, peor que baseline +6.10% | Empeora -> **Descartada** |

**Conclusión de la Ronda 2**: Corners-Over sigue muy negativo con las 4
features (en el mejor caso -12.26%, siempre peor que breakeven); las
2 features de Cards empeoran el baseline nativo (+6.10% pooled). Nota
metodológica: un override de `cards_builder` cambia también el
conjunto de fixtures que entran en el backtest (requiere que los 3
mercados tengan predicción válida), lo que desplaza ligeramente los
números de 1X2 reportados en esas filas de la tabla Ronda 2 -- no
afecta la conclusión sobre Corners/Cards, pero significa que esos
números de 1X2 no son directamente comparables al baseline puro.

## Receta aplicada a Ligue 1

- **Corners: excluir el lado "Over".** Negativo y estable en las 3
  ventanas (-16%, -17%, -16%), confirmado con las 4 features
  prestadas. "Under" se mantiene (negativo leve, mejorando con el
  tiempo).
- **1X2: restringir a servir SOLO el lado "home".** Único lado
  positivo y consistente en las 2 ventanas con cuota; "draw" y "away"
  se excluyen (draw se invierte violentamente, away consistentemente
  negativo).
- **Cards: sin cambios.** Único dato disponible es positivo en ambos
  lados (+7.89%/+1.82%), pero 1 sola ventana y las features prestadas
  lo empeoran -- no se toca el cards_builder nativo. Revisar cuando
  haya una 2da ventana de cuota de Cards para esta liga.

**Aplicado en producción** (2026-10-24): se agregó la entrada `301` en
`LEAGUE_SELECTION_OVERRIDES` (`scripts/generate_picks_per_league.py`),
con `exclude_corners_sides: {"over"}` (mismo mecanismo que Superliga/271)
y `exclude_1x2_sides: {"draw", "away"}` (mismo mecanismo que
Championship/9, pero aqui con 2 lados en vez de 1 -- el resultado neto
es servir 1X2 solo para "home").

## Conclusión final

(a) baseline en 3 ventanas disjuntas, (b)-(c) desagregación con DOS
señales reales (Corners-Over negativo estable, 1X2-home positivo
estable), y (d) las 4 features prestadas de la Ronda 2 sin éxito -- **se
cierra esta liga**. Primera liga del proceso donde la desagregación
encontró una señal de selección positiva que vale la pena mantener en
producción (1X2 home), no solo exclusiones de lo que pierde. El mercado
de Cards queda como la pista más prometedora para revisar a futuro
cuando haya más historial de cuota.

## Archivos de origen

- `backtest_historico_ligue1_baseline_w0_2019-10-24.json` / `w1_2021-10-24` / `w2_2023-10-24` -- baseline, paso (a)-(c).
- `scripts/experiment_ligue1_enriched.py` -- Ronda 2, las 4 features, 2 ventanas grandes.
