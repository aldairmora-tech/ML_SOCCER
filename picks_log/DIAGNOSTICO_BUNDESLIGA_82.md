# Diagnóstico Bundesliga (82) -- proceso de "arreglar liga por liga"

## Resumen

Backtest histórico sin leakage, validado en **3 ventanas disjuntas** para
Corners (2 para 1X2 -- sin cuota 1X2 confiable antes de 2021-10-24, igual
que en Championship/Eredivisie). Conclusión:

- **Corners y 1X2: ROI pooled negativo en todas las ventanas
  disponibles, sin ningún lado que se sostenga como filtro de
  selección.** Mismo patrón que Eredivisie (72): el lado "bueno" de
  Corners se invierte entre ventanas, y en 1X2 ningún lado ofrece una
  señal positiva estable (home pasa de +1.44% en muestra chica a -21.63%
  en la ventana grande).
- **Ronda 2 (features prestadas)**: ninguna de las 4 mejora Corners,
  Cards o 1X2 -- en varios casos los empeora bastante (SOT en Corners:
  -4.19%/-5.00% baseline -> -11.09%/-7.38%).
- **Cards**: negativo en la única ventana con cuota confiable (-4.74%),
  pero el lado Under (el único que ya se sirve en producción por la
  regla global "Cards solo Under") está cerca de breakeven (-1.73%,
  n=465) -- no se encontró evidencia para excluirlo también, y la regla
  global ya mitiga la mayor parte del problema.
- **Decisión operativa**: dejar de servir Corners y 1X2 (goles) por
  completo en esta liga, igual que en Eredivisie. Cards sin cambios
  (cubierto por la regla global existente).

## Paso (a)-(c): baseline y desagregación, 3 ventanas disjuntas

Ventanas: W0 cutoff 2019-10-24/test-end 2021-10-24; W1 cutoff
2021-10-24/test-end 2023-10-24; W2 cutoff 2023-10-24/test-end
2025-10-24.

| Mercado | Lado | W0 (2019-21) | W1 (2021-23) | W2 (2023-25) |
|---|---|---:|---:|---:|
| Corners | Over | n=635, -24.93% | n=763, +0.88% | n=645, -13.52% |
| Corners | Under | n=2278, +3.94% | n=1267, -7.24% | n=1321, -0.84% |
| 1X2 | home | -- (sin cuota) | n=88, +1.44% | n=235, -21.63% |
| 1X2 | draw | -- (sin cuota) | n=179, -24.52% | n=380, -9.61% |
| 1X2 | away | -- (sin cuota) | n=60, -14.56% | n=176, -10.15% |
| Cards | Over | -- (sin cuota) | -- (sin cuota) | n=333, -8.94% |
| Cards | Under | -- (sin cuota) | -- (sin cuota) | n=465, -1.73% |

Corners pooled por ventana: W0 -2.35%, W1 -4.19%, W2 -5.00% -- negativo
en las 3, con el lado "bueno" (Over vs Under) cambiando cada vez (no hay
filtro de lado estable). 1X2: draw y away negativos en ambas ventanas
con cuota (consistente en dirección); home es el único que parece
positivo en una muestra chica (n=88, +1.44%) pero se invierte fuerte en
la ventana grande (n=235, -21.63%) -- ningún lado ofrece una señal
positiva confiable, y el mercado completo pierde en las 2 ventanas
(-15.71%, -13.30%).

## Ronda 2 -- features "prestadas" de otras ligas

Las 4 features estándar (Bundesliga usa los builders genéricos),
validadas en las 2 ventanas disjuntas grandes (2021-23, 2023-25) vía
`scripts/experiment_bundesliga_enriched.py`:

| Feature agregada | Funciona en | W1 (2021-23) | W2 (2023-25) | Veredicto |
|---|---|---:|---:|---|
| SOT en Corners | La Liga 2 (567) | Corners -4.19% -> -11.09% | Corners -5.00% -> -7.38% | Empeora mucho en ambas -> **Descartada** |
| Tiros bloqueados en Cards | La Liga 2 (567) | (sin cuota Cards) | Cards -4.74% -> -8.07% | Empeora -> **Descartada** |
| Crosses precisos en Corners | Argentina (636) | Corners -4.19% -> -8.10% | Corners -5.00% -> -9.06% | Empeora en ambas -> **Descartada** |
| XI/alineación en Cards | Portugal (462) | (sin cuota Cards) | Cards -4.74% -> -2.85% | Mejora pero sigue negativo, 1 sola ventana -> **Descartada (inconcluso)** |

**Conclusión de la Ronda 2**: ninguna de las 4 features prestadas revierte
el signo de Corners o Cards; en el caso de Corners, dos de las features
(SOT, crosses) empeoran notablemente el ROI respecto al baseline en
ambas ventanas. Mismo diagnóstico que Eredivisie: el problema parece
estar en el modelo de probabilidades base de esta liga, no en features
adicionales sobre la capa de selección.

## Receta aplicada a Bundesliga

- **Corners: no servir este mercado.** Negativo pooled en las 3
  ventanas; sin filtro de lado estable; empeora con las 4 features
  prestadas.
- **1X2 (goles): no servir este mercado.** Negativo pooled en ambas
  ventanas con cuota; ningún lado ofrece una señal positiva confiable
  (home se invierte entre ventanas, draw y away negativos en ambas).
- **Cards: sin cambios.** La regla global "Cards solo Under" ya mitiga
  la mayor parte del problema (-1.73% en la única ventana con cuota,
  cerca de breakeven); no hay evidencia de 2+ ventanas para justificar
  excluirlo también.

**Aplicado en producción** (2026-10-24): se agregó la entrada `82` en
`LEAGUE_SELECTION_OVERRIDES` (`scripts/generate_picks_per_league.py`),
excluyendo "Corners Over/Under" y "1X2 (goles)" por completo -- mismo
patrón que Eredivisie (72).

## Conclusión final

(a) baseline en 3 ventanas disjuntas, (b)-(c) desagregación sin ningún
filtro de lado que arregle Corners o 1X2, y (d) las 4 features prestadas
de la Ronda 2 sin éxito (empeorando en varios casos) -- **se cierra esta
liga**. Segunda liga (junto con Eredivisie) donde solo queda habilitado
el mercado Cards (vía la regla global Under-only). El patrón se repite:
cuando TODOS los lados de un mercado pierden en TODAS las ventanas
disponibles, no hay features de este proyecto que lo arreglen -- el
modelo de probabilidades de base necesitaría revisión, no más ingeniería
de selección o features adicionales.

## Archivos de origen

- `backtest_historico_bundesliga_baseline_w0_2019-10-24.json` / `w1_2021-10-24` / `w2_2023-10-24` -- baseline, paso (a)-(c).
- `scripts/experiment_bundesliga_enriched.py` -- Ronda 2, las 4 features, 2 ventanas grandes.
