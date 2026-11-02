# Diagnóstico Pro League / Bélgica (208) -- proceso de "arreglar liga por liga"

## Resumen

Backtest histórico sin leakage, validado en **3 ventanas disjuntas** para
Corners (2 para 1X2 -- sin cuota 1X2 confiable antes de 2021-10-24, igual
que en las demás ligas del proyecto con este límite). Conclusión:

- **1X2: los 3 lados (home, draw, away) son negativos en ambas
  ventanas con cuota.** Home es el menos malo pero sigue negativo en
  ambas (-2.98%, -18.62%); draw y away son fuertemente negativos y
  consistentes. No hay lado positivo que servir.
- **Corners: inconsistente entre ventanas (-9.83%, +4.55%, -15.35%) --
  positivo solo en 1 de 3, y la que es negativa en W2 sigue siendo muy
  negativa incluso con las 4 features prestadas de la Ronda 2 (mejor
  resultado: -6.56% con crosses, pero sigue perdiendo).**
- **Cards: 1 sola ventana con cuota confiable (-6.45%, n=257).** La
  feature de tiros bloqueados (La Liga 2/567) la mejora a -0.90% en esa
  misma ventana -- cerca de breakeven, pero es un solo dato sin
  validación cruzada, no se puede aceptar (regla de oro).
- **Decisión operativa**: dejar de servir Corners y 1X2 (goles) por
  completo, igual que en Eredivisie (72) y Bundesliga (82). Cards sin
  cambios (cubierto por la regla global "solo Under"; la mejora de
  tiros bloqueados queda anotada para revisar si se junta una 2da
  ventana de cuota de Cards).

## Paso (a)-(c): baseline y desagregación, 3 ventanas disjuntas

Ventanas: W0 cutoff 2019-10-24/test-end 2021-10-24 (train chico, n=626
-- la liga solo tiene historia desde 2017/2018 en la base); W1 cutoff
2021-10-24/test-end 2023-10-24; W2 cutoff 2023-10-24/test-end
2025-10-24.

| Mercado | Lado | W0 (2019-21) | W1 (2021-23) | W2 (2023-25) |
|---|---|---:|---:|---:|
| Corners | Over | n=987, -6.75% | n=994, +4.22% | n=1253, -19.31% |
| Corners | Under | n=1799, -11.51% | n=1663, +4.75% | n=1029, -10.52% |
| 1X2 | home | -- (sin cuota) | n=50, -2.98% | n=124, -18.62% |
| 1X2 | draw | -- (sin cuota) | n=59, -29.15% | n=144, -23.53% |
| 1X2 | away | -- (sin cuota) | n=170, -19.86% | n=422, -27.01% |
| Cards | Over | -- (sin cuota) | -- (sin cuota) | n=82, +15.94% |
| Cards | Under | -- (sin cuota) | -- (sin cuota) | n=175, -16.94% |

Corners pooled: W0 -9.83%, W1 +4.55%, W2 -15.35% -- se invierte en W1 y
vuelve a negativo (y peor) en W2; ningún lado se sostiene (Over y Under
ambos positivos en W1, ambos negativos en W0 y W2). 1X2: los 3 lados
negativos en ambas ventanas, sin excepción -- el mercado completo
pierde.

## Ronda 2 -- features "prestadas" de otras ligas

Las 4 features estándar (Pro League usa un cards_builder nativo con
"saves" -- `build_belgium_cards_rows_with_saves` -- pero eso no es
"tiros bloqueados" ni "XI", asi que las 4 siguen siendo "prestadas"
aquí), validadas en las 2 ventanas disjuntas grandes (2021-23, 2023-25)
vía `scripts/experiment_proleague_enriched.py`:

| Feature agregada | Funciona en | W1 (2021-23) | W2 (2023-25) | Veredicto |
|---|---|---:|---:|---|
| SOT en Corners | La Liga 2 (567) | Corners +4.55% -> +4.99% | Corners -15.35% -> -12.94% | Sigue negativo en W2 -> **Descartada** |
| Tiros bloqueados en Cards | La Liga 2 (567) | (sin cambio en Corners) | Cards -6.45% -> -0.90% | Mejora mucho pero 1 sola ventana -> **Inconcluso, no se aplica** |
| Crosses precisos en Corners | Argentina (636) | Corners +4.55% -> -0.46% | Corners -15.35% -> -6.56% | Empeora W1 (lo pasa a negativo), mejora W2 pero sigue negativo -> **Descartada** |
| XI/alineación en Cards | Portugal (462) | (sin cambio en Corners) | Cards -6.45% -> -4.21% | Mejora algo, sigue negativo, 1 sola ventana -> **Descartada** |

**Conclusión de la Ronda 2**: ninguna feature logra que Corners sea
positivo en ambas ventanas a la vez (W1 ya era positivo sin features;
W2 sigue negativo con las 4, en el mejor caso -6.56%). La mejora de
tiros bloqueados en Cards es la señal más interesante del experimento,
pero con una sola ventana de cuota disponible no cumple la regla de oro
de validación cruzada -- queda anotada, no aplicada.

## Receta aplicada a Pro League

- **Corners: no servir este mercado.** Inconsistente entre ventanas
  (positivo solo en 1 de 3) y la ventana más reciente (W2) sigue muy
  negativa incluso con las 4 features prestadas.
- **1X2 (goles): no servir este mercado.** Los 3 lados negativos en
  ambas ventanas con cuota, sin excepción.
- **Cards: sin cambios.** La regla global "solo Under" ya aplica; la
  mejora de tiros bloqueados (-6.45% -> -0.90%) es prometedora pero
  solo tiene 1 ventana de evidencia -- revisar cuando haya una 2da
  ventana de cuota de Cards disponible para esta liga.

**Aplicado en producción** (2026-10-24): se agregó la entrada `208` en
`LEAGUE_SELECTION_OVERRIDES` (`scripts/generate_picks_per_league.py`),
excluyendo "Corners Over/Under" y "1X2 (goles)" por completo -- mismo
patrón que Eredivisie (72) y Bundesliga (82).

## Conclusión final

(a) baseline en 3 ventanas disjuntas, (b)-(c) desagregación sin ningún
lado/línea estable para Corners o 1X2, y (d) las 4 features prestadas de
la Ronda 2 sin éxito para Corners (aunque con una señal interesante
pero no validada para Cards) -- **se cierra esta liga**. Tercera liga
consecutiva (junto con Eredivisie y Bundesliga) donde el patrón de
"todos los lados pierden en todas las ventanas" se repite para
Corners/1X2 -- empieza a parecer una característica más amplia del
proyecto (quizás el modelo de probabilidades base necesita revisión
para varias ligas), no una casualidad liga por liga.

## Archivos de origen

- `backtest_historico_proleague_baseline_w0_2019-10-24.json` / `w1_2021-10-24` / `w2_2023-10-24` -- baseline, paso (a)-(c).
- `scripts/experiment_proleague_enriched.py` -- Ronda 2, las 4 features, 2 ventanas grandes.
