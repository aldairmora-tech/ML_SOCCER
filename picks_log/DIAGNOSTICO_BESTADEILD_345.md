# Diagnóstico Besta deild / Islandia (345) -- proceso de "arreglar liga por liga"

## Resumen

Backtest histórico sin leakage, validado en **3 ventanas disjuntas**
para Corners (2 para 1X2, sin cuota confiable antes de 2021-10-24).
Liga chica (temporada de verano, ~240-325 partidos de test por ventana
de 2 años). Conclusión:

- **Corners: sin lado estable, pero pooled negativo en las 3
  ventanas** (-17.74%, -10.71%, -5.24% -- tendencia a mejorar, pero
  todavía negativo en la más reciente). "Over" mejora con el tiempo
  (-13.90% -> -9.32% -> +1.25%) pero no llega a ser consistentemente
  positivo; "Under" sigue negativo en las 3. Se excluye el mercado
  completo.
- **1X2: "away" es muy negativo y extremadamente robusto -- se
  mantiene igual (entre -20% y -34%) en TODAS las variantes probadas**
  (baseline y las 4 features de la Ronda 2, en ambas ventanas). "Home"
  y "draw" se invierten de signo entre ventanas, sin evidencia de
  sesgo real. Se excluye solo "away".
- **Cards: nunca generó picks EV>0** en ninguna ventana ni con ninguna
  feature (igual que Veikkausliiga/292) -- no aplica ningún cambio.
- **Ronda 2 (features prestadas)**: ninguna mejora Corners de forma
  consistente; varias lo empeoran bastante (ej. crosses: Under pasa de
  -8.86% a -29.65% en W2).

## Paso (a)-(c): baseline y desagregación, 3 ventanas disjuntas

Ventanas: W0 cutoff 2019-10-24/test-end 2021-10-24; W1 cutoff
2021-10-24/test-end 2023-10-24; W2 cutoff 2023-10-24/test-end
2025-10-24.

| Mercado | Lado | W0 (2019-21) | W1 (2021-23) | W2 (2023-25) |
|---|---|---:|---:|---:|
| Corners | Over | n=337, -13.90% | n=646, -9.32% | n=408, +1.25% |
| Corners | Under | n=340, -21.53% | n=503, -12.50% | n=730, -8.86% |
| 1X2 | home | -- (sin cuota) | n=43, -20.16% | n=61, +30.95% |
| 1X2 | draw | -- (sin cuota) | n=22, +16.66% | n=56, -10.31% |
| 1X2 | away | -- (sin cuota) | n=104, -34.25% | n=200, -33.14% |

Corners: ambos lados mejoran con el tiempo pero ninguno cruza a
positivo de forma confiable en las 3 ventanas -- "Over" casi llega a
breakeven en W2 (+1.25%) pero viene de -13.90%/-9.32%, muy poca
evidencia para aceptarlo todavía. 1X2 away: la señal más limpia de esta
liga -- negativo con magnitud casi idéntica en ambas ventanas
(-34.25%, -33.14%), y se mantiene igual en las 4 variantes de la Ronda
2 (porque los overrides de corners/cards no cambian el conjunto de
fixtures con 1X2 en esta liga, a diferencia de lo que pasó en Ligue 1).

## Ronda 2 -- features "prestadas" de otras ligas

Las 4 features estándar (esta liga usa un cards_builder nativo con
"saves", igual que Pro League/208 y Veikkausliiga/292), validadas en
las 2 ventanas disjuntas grandes (2021-23, 2023-25) vía
`scripts/experiment_bestadeild_enriched.py`:

| Feature agregada | Funciona en | W1 Over/Under | W2 Over/Under | Veredicto |
|---|---|---:|---:|---|
| SOT en Corners | La Liga 2 (567) | -9.23%/-13.07% | -5.60%/-27.51% | Empeora mucho el Under de W2 -> **Descartada** |
| Tiros bloqueados en Cards | La Liga 2 (567) | (sin cambio, sigue sin Cards) | (sin cambio) | Sin efecto -> **Descartada** |
| Crosses precisos en Corners | Argentina (636) | -11.21%/-6.85% | -4.47%/-29.65% | Empeora mucho el Under de W2 -> **Descartada** |
| XI/alineación en Cards | Portugal (462) | (sin cambio, sigue sin Cards) | (sin cambio) | Sin efecto -> **Descartada** |

**Conclusión de la Ronda 2**: ninguna feature de Corners mejora de
forma consistente (SOT y crosses incluso empeoran bastante el lado
Under en W2); las 2 features de Cards no tienen ningún efecto porque
esta liga nunca genera picks de Cards, con o sin feature.

## Receta aplicada a Besta deild

- **Corners: no servir este mercado.** Pooled negativo en las 3
  ventanas, sin lado estable (el que mejora -- Over -- no llega a ser
  consistentemente positivo), y ninguna feature prestada lo rescata.
- **1X2: excluir solo el lado "away".** Negativo y extremadamente
  estable en ambas ventanas (-34.25%, -33.14%), confirmado igual en
  las 4 variantes de la Ronda 2. "Home" y "draw" se mantienen (sin
  evidencia de sesgo real, invierten signo entre ventanas).
- **Cards: sin cambios.** Nunca genera picks EV>0; no aplica ningún
  cambio.

**Aplicado en producción** (2026-10-24): se agregó la entrada `345` en
`LEAGUE_SELECTION_OVERRIDES` (`scripts/generate_picks_per_league.py`),
excluyendo "Corners Over/Under" por completo y el lado "away" de 1X2.

## Conclusión final

(a) baseline en 3 ventanas disjuntas, (b)-(c) desagregación con una
señal de exclusión muy limpia en 1X2 ("away") pero sin lado estable en
Corners, y (d) las 4 features prestadas de la Ronda 2 sin éxito -- **se
cierra esta liga**. El hallazgo de "away" aquí es de los más robustos
de todo el proceso (idéntico en las 4 variantes de features probadas),
similar en limpieza al de Championship (9) pero con magnitud mayor.

## Archivos de origen

- `backtest_historico_bestadeild_baseline_w0_2019-10-24.json` / `w1_2021-10-24` / `w2_2023-10-24` -- baseline, paso (a)-(c).
- `scripts/experiment_bestadeild_enriched.py` -- Ronda 2, las 4 features, 2 ventanas grandes.
