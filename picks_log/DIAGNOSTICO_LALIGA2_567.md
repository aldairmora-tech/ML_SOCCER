# Diagnóstico La Liga 2 (567) -- proceso de "arreglar liga por liga"

## Resumen

Backtest histórico sin leakage, validado en **3 ventanas disjuntas**
para Corners (2 para 1X2, sin cuota confiable antes de 2021-10-24).
Nota: esta liga ES la fuente nativa de las features de SOT en Corners y
tiros bloqueados en Cards (ya usadas en su propio
corners_builder/cards_builder de producción), así que el baseline de
esta liga YA incluye esas 2 features -- no son "prestadas" aquí.
Conclusión:

- **Corners: "Over" negativo en las 3 ventanas** (-15.79%, -0.34%,
  -16.59% -- severo en 2 de 3, mild en la del medio). "Under" es
  inconsistente (+2.53%, -7.89%, -1.61%, positivo solo en 1 de 3). Se
  excluye solo "Over".
- **1X2: "away" es muy negativo y consistente en ambas ventanas**
  (-26.87%, -18.70%). "Home" es levemente negativo en ambas (-7.28%,
  -3.22% -- no es una señal positiva, pero tampoco lo bastante severa
  para excluirlo). "Draw" se invierte (+7.74% -> -17.01%). Se excluye
  solo "away".
- **Cards: muestra insignificante** (n=16 en W2, ambos lados
  negativos) -- sin datos suficientes para decidir nada.
- **Ronda 2 (features genuinamente prestadas aquí: crosses y XI)**:
  ninguna mejora Corners de forma consistente.

## Paso (a)-(c): baseline y desagregación, 3 ventanas disjuntas

Ventanas: W0 cutoff 2019-10-24/test-end 2021-10-24; W1 cutoff
2021-10-24/test-end 2023-10-24; W2 cutoff 2023-10-24/test-end
2025-10-24.

| Mercado | Lado | W0 (2019-21) | W1 (2021-23) | W2 (2023-25) |
|---|---|---:|---:|---:|
| Corners | Over | n=3869, -15.79% | n=1909, -0.34% | n=821, -16.59% |
| Corners | Under | n=715, +2.53% | n=1157, -7.89% | n=2039, -1.61% |
| 1X2 | home | -- (sin cuota) | n=46, -7.28% | n=78, -3.22% |
| 1X2 | draw | -- (sin cuota) | n=60, +7.74% | n=108, -17.01% |
| 1X2 | away | -- (sin cuota) | n=284, -26.87% | n=774, -18.70% |
| Cards | Over | -- (sin cuota) | -- (sin cuota) | n=4, -100.00% |
| Cards | Under | -- (sin cuota) | -- (sin cuota) | n=12, -19.11% |

Corners Over: negativo en las 3 ventanas sin excepción, aunque con
magnitud muy variable -- señal de exclusión razonable pero no tan
limpia como en otras ligas (Serie A/384, Eliteserien/444). 1X2 away:
negativo y severo en ambas ventanas con cuota, la señal más limpia de
esta liga. Home: levemente negativo en ambas, no justifica exclusión
adicional por sí solo.

## Ronda 2 -- features genuinamente "prestadas" aquí

Solo 2 features son realmente "prestadas" en esta liga (SOT y tiros
bloqueados ya son nativos, forman parte del baseline): crosses en
Corners (Argentina/636) y XI en Cards (Portugal/462), validadas en las
2 ventanas disjuntas grandes (2021-23, 2023-25) vía
`scripts/experiment_laliga2_enriched.py`:

| Feature agregada | Funciona en | Over W1/W2 | Under W1/W2 | Veredicto |
|---|---|---:|---:|---|
| Crosses precisos en Corners | Argentina (636) | -7.39%/-10.79% | -9.54%/-6.44% | Mixto, empeora Under en ambas -> **Descartada** |
| XI/alineación en Cards | Portugal (462) | (sin cambio en Corners) | (sin cambio) | Cards sin muestra suficiente -> **Descartada** |

**Conclusión de la Ronda 2**: ninguna feature mejora Corners de forma
consistente; la XI en Cards no tiene efecto medible dado el tamaño de
muestra insignificante.

## Receta aplicada a La Liga 2

- **Corners: excluir el lado "Over".** Negativo en las 3 ventanas, sin
  mejora con la feature prestada de crosses. "Under" se mantiene
  (inconsistente, sin evidencia suficiente para excluirlo).
- **1X2: excluir solo el lado "away".** Negativo y severo en ambas
  ventanas. "Home" y "draw" se mantienen (sin evidencia suficiente de
  sesgo -- home es levemente negativo pero no catastrófico, draw se
  invierte).
- **Cards: sin cambios.** Muestra insignificante (n=16) para decidir
  cualquier cosa.

**Aplicado en producción** (2026-10-24): se agregó la entrada `567` en
`LEAGUE_SELECTION_OVERRIDES` (`scripts/generate_picks_per_league.py`),
con `exclude_corners_sides: {"over"}` y `exclude_1x2_sides: {"away"}`.

## Conclusión final

(a) baseline en 3 ventanas disjuntas, (b)-(c) desagregación con 2
exclusiones de lado razonables (Corners-Over, 1X2-away) sin necesidad
de excluir ningún mercado completo, y (d) las 2 features genuinamente
prestadas sin éxito -- **se cierra esta liga**. Caso intermedio entre
los extremos vistos antes: ni tan limpio como Championship (9) o Besta
deild (345), ni tan severo como Liga Portugal (462) o Eliteserien
(444).

## Archivos de origen

- `backtest_historico_laliga2_baseline_w0_2019-10-24.json` / `w1_2021-10-24` / `w2_2023-10-24` -- baseline, paso (a)-(c).
- `scripts/experiment_laliga2_enriched.py` -- Ronda 2, 2 features genuinamente prestadas, 2 ventanas grandes.
