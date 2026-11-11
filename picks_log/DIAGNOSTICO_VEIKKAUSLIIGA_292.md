# Diagnóstico Veikkausliiga / Finlandia (292) -- proceso de "arreglar liga por liga"

## Actualizacion (2026-11-09) — ajuste del nivel de goles de la temporada

**Veredicto: RECHAZADO.** No cambia el modelo de goles: multiplicar las lambdas por el ratio reciente de goles reales sobre esperados no mejora de forma estable los totales.

### Que se midio
Modelo de goles de produccion (team_poisson, config del manifest) en walk-forward sin mirar el futuro. Variante: lambdas × f = (A + k) / (E + k), con A y E los goles reales y esperados de la liga en los ultimos D dias. Rejilla D ∈ {60, 120, 240}, k ∈ {25, 75, 200}: 9 variantes. Datos hasta el 2026-11-08. Criterio fijado antes de abrir las pruebas en `scripts/experiment_ajuste_goles_temporada.py`: elegir en DEV, y en T1, T2 y T3 bajar el log-loss de totales (O1.5, O2.5, O3.5), no empeorar el ECE de O2.5 ni el de O3.5 en mas de 0.005 ni el log-loss 1X2 en mas de 0.001, con IC95 del bootstrap pareado del delta acumulado bajo cero.

### Tabla por ventana
| Ventana | Fechas | n | log-loss totales base → variante | ECE O2.5 | ECE O3.5 | log-loss 1X2 | sesgo goles base (esp − real) |
|---|---|---|---|---|---|---|---|
| DEV | 2018-04-02 a 2020-05-25 | 365 | 0.6130 → 0.6140 | 0.0102 → 0.0067 | 0.0215 → 0.0151 | 1.0403 → 1.0402 | +0.039 |
| T1 | 2020-05-25 a 2022-07-18 | 378 | 0.6263 (no se evaluó la variante) | 0.0325 | 0.0598 | 1.0174 | -0.139 |
| T2 | 2022-07-18 a 2024-09-09 | 382 | 0.6018 (no se evaluó la variante) | 0.0612 | 0.0195 | 1.0286 | -0.058 |
| T3 | 2024-09-09 a 2026-11-02 | 386 | 0.6174 (no se evaluó la variante) | 0.0199 | 0.0395 | 1.0363 | +0.025 |

### Criterio aplicado
Falla el paso 1: la mejor variante en DEV (60_200, D días y k goles) no baja el log-loss de totales (+0.0009). No se abrieron las ventanas de prueba con la variante. Una sola ronda, limpia.

### Como leer el resultado
Lo motivo el post-mortem de voletas del 02-08/11: en sep-oct 2026 la base registra 2.96 goles por partido, contra 2.65-2.78 en todos los anios desde 2007. En la historia, el desvio reciente de goles de la liga no sirve para predecir el siguiente tramo: la rejilla casi siempre elige el encogimiento maximo (k = 200), es decir, casi no mover nada.

### Decision
Produccion sin cambios. El aumento de goles de 2026 queda en observacion con partidos nuevos; el mercado ya lo descuenta, asi que en voletas manda la probabilidad de mercado para los Under de goles.

Reproduccion: [scripts/experiment_ajuste_goles_temporada.py](../scripts/experiment_ajuste_goles_temporada.py), salida `picks_log/experiment_ajuste_goles_temporada.json`.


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
