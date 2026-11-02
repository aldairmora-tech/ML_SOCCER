# Diagnóstico Ligue 1 / Francia (301) -- proceso de "arreglar liga por liga"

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
