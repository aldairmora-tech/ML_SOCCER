# Diagnóstico Veikkausliiga / Finlandia (292) -- proceso de "arreglar liga por liga"

## Resumen

Backtest histórico sin leakage, validado en **3 ventanas disjuntas**
para Corners (2 para 1X2 -- sin cuota 1X2 confiable antes de
2021-10-24). Liga chica (temporada de verano, ~280-340 partidos de test
por ventana de 2 años), así que las conclusiones tienen menos potencia
estadística que en ligas grandes. Conclusión:

- **Corners: ningún lado se sostiene en las 3 ventanas.** "Over" pasó
  de +18.49% (W0) a -7.19% (W1) a -2.75% (W2) -- se invierte
  completamente. "Under" es negativo en las 3 pero sin magnitud
  estable (-11.44%, -12.17%, -1.67%). No hay filtro de lado que
  funcione en las 3 ventanas a la vez.
- **1X2: negativo pooled en ambas ventanas con cuota** (-13.32%,
  -5.72%), sin ningún lado estable (home y draw invierten signo entre
  ventanas, away también).
- **Cards: nunca generó picks EV>0 en ninguna ventana** (ni baseline ni
  con las features prestadas) -- hay cuota de Cards disponible (870
  filas en la base), pero el modelo nunca cruza el umbral de EV>0 para
  esta liga en el período evaluado. No es una exclusión, simplemente no
  hay nada que decidir ahí por ahora.
- **Decisión operativa**: dejar de servir Corners y 1X2 (goles) por
  completo, mismo patrón que Eredivisie (72), Bundesliga (82) y Pro
  League (208). Cards sin cambios (no aplica, no genera picks).

## Paso (a)-(c): baseline y desagregación, 3 ventanas disjuntas

Ventanas: W0 cutoff 2019-10-24/test-end 2021-10-24; W1 cutoff
2021-10-24/test-end 2023-10-24; W2 cutoff 2023-10-24/test-end
2025-10-24.

| Mercado | Lado | W0 (2019-21) | W1 (2021-23) | W2 (2023-25) |
|---|---|---:|---:|---:|
| Corners | Over | n=497, +18.49% | n=648, -7.19% | n=718, -2.75% |
| Corners | Under | n=550, -11.44% | n=758, -12.17% | n=571, -1.67% |
| 1X2 | home | -- (sin cuota) | n=25, -52.39% | n=99, -9.30% |
| 1X2 | draw | -- (sin cuota) | n=17, -51.21% | n=67, +9.45% |
| 1X2 | away | -- (sin cuota) | n=113, +1.03% | n=203, -8.99% |

Corners pooled: W0 +2.77%, W1 -9.87%, W2 -2.27% -- positivo solo en 1 de
3. 1X2: todos los lados invierten signo entre ventanas o tienen
muestras muy chicas (n=17-25 en W1) -- sin ninguna señal estable, pero
el mercado completo pierde en ambas ventanas (-13.32%, -5.72%).

## Ronda 2 -- features "prestadas" de otras ligas

Las 4 features estándar (esta liga usa un cards_builder nativo con
"saves" -- igual que Pro League/208 -- distinto de "tiros
bloqueados"/"XI"), validadas en las 2 ventanas disjuntas grandes
(2021-23, 2023-25) vía `scripts/experiment_veikkausliiga_enriched.py`:

| Feature agregada | Funciona en | W1 Over/Under | W2 Over/Under | Veredicto |
|---|---|---:|---:|---|
| SOT en Corners | La Liga 2 (567) | -12.37%/-8.98% | -4.00%/-14.77% | Empeora Under en W2 (-1.67%->-14.77%) -> **Descartada** |
| Tiros bloqueados en Cards | La Liga 2 (567) | (sin cambio, sigue sin Cards) | (sin cambio) | Sin efecto -> **Descartada** |
| Crosses precisos en Corners | Argentina (636) | -4.71%/-6.87% (mejora ambos) | -8.27%/-1.20% (Over empeora) | Mixto, no consistente -> **Descartada** |
| XI/alineación en Cards | Portugal (462) | (sin cambio, sigue sin Cards) | (sin cambio) | Sin efecto -> **Descartada** |

**Conclusión de la Ronda 2**: ninguna feature rescata Corners de forma
consistente en ambas ventanas y ambos lados; las 2 features de Cards no
tienen ningún efecto porque el modelo nunca genera picks de Cards para
esta liga en el período evaluado, con o sin la feature.

## Receta aplicada a Veikkausliiga

- **Corners: no servir este mercado.** Ningún lado se sostiene en las 3
  ventanas ("Over" se invierte por completo, "Under" negativo sin
  magnitud estable).
- **1X2 (goles): no servir este mercado.** Pooled negativo en ambas
  ventanas, sin lado estable.
- **Cards: sin cambios.** No genera picks EV>0 en el período evaluado;
  no hay nada que decidir todavía.

**Aplicado en producción** (2026-10-24): se agregó la entrada `292` en
`LEAGUE_SELECTION_OVERRIDES` (`scripts/generate_picks_per_league.py`),
excluyendo "Corners Over/Under" y "1X2 (goles)" por completo -- mismo
patrón que Eredivisie (72), Bundesliga (82) y Pro League (208).

## Conclusión final

(a) baseline en 3 ventanas disjuntas, (b)-(c) desagregación sin ningún
lado estable para Corners o 1X2, y (d) las 4 features prestadas de la
Ronda 2 sin éxito -- **se cierra esta liga**. Cuarta liga (junto con
Eredivisie, Bundesliga y Pro League) con el patrón "excluir Corners y
1X2 por completo"; Superliga (271) sigue siendo la única excepción con
un filtro de lado útil en Corners. Dado que esta liga es chica (pocos
partidos por temporada), cualquier revisión futura debería esperar a
acumular más historial antes de volver a intentarlo.

## Ronda 3 (2026-11-01): forma reciente explicita (rolling10 y momentum5)

Misma idea probada en La Liga (564, Rondas 5/6) aplicada aca a pedido del
usuario ("probemos en una liga mas chica, menos popular"). Corners y
Cards ya usan `own_{corners,cards}_rolling5`; se probo exponer tambien
`rolling10` (nivel bruto) y el momentum (`rolling5 - tasa base`), propio
y del rival. `scripts/experiment_veikkausliiga_recent_form.py`, mismas
3 ventanas disjuntas de siempre para esta liga (W0 2019-21, W1 2021-23,
W2 2023-25).

| Variante | W0 | W1 | W2 | Veredicto |
|---|---:|---:|---:|---|
| Corners +rolling10 | +2.61% (vs +2.77%) | -13.16% (vs -9.87%) | -5.69% (vs -2.27%) | Empeora en W1/W2, casi igual en W0 -- descartada |
| Corners +momentum5 | -0.12% (vs +2.77%) | -10.81% (vs -9.87%) | -2.55% (vs -2.27%) | **Empeora en las 3 ventanas** -- descartada |
| Cards +rolling10 / +momentum5 | identico al baseline | identico | identico | Cards nunca genera un solo pick EV>0 en ninguna ventana (confirma el hallazgo de la re-investigacion de 2026-10-27) -- ninguna feature nueva puede probarse mientras eso siga asi |

**Decision: no se aplica ningun cambio a produccion.** Igual que en La
Liga, ni el nivel bruto (rolling10) ni el momentum de forma reciente
ayudan aqui -- de hecho empeoran Corners de forma consistente. Confirma
que esta familia de features (forma de muy corto plazo) no es la palanca
que le falta a las ligas chicas de este proyecto.

## Archivos de origen

- `backtest_historico_veikkausliiga_baseline_w0_2019-10-24.json` / `w1_2021-10-24` / `w2_2023-10-24` -- baseline, paso (a)-(c).
- `scripts/experiment_veikkausliiga_enriched.py` -- Ronda 2, las 4 features, 2 ventanas grandes.
