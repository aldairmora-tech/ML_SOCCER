# Diagnóstico Bundesliga (82) -- proceso de "arreglar liga por liga"

## Actualizacion (2026-11-09) — ajuste del nivel de goles de la temporada

**Veredicto: RECHAZADO.** No cambia el modelo de goles: multiplicar las lambdas por el ratio reciente de goles reales sobre esperados no mejora de forma estable los totales.

### Que se midio
Modelo de goles de produccion (dixon_coles_residual, config del manifest) en walk-forward sin mirar el futuro, reajuste semanal; Bundesliga sin el booster residual. Variante: lambdas × f = (A + k) / (E + k), con A y E los goles reales y esperados de la liga en los ultimos D dias. Rejilla D ∈ {60, 120, 240}, k ∈ {25, 75, 200}: 9 variantes. Datos hasta el 2026-11-08. Criterio fijado antes de abrir las pruebas en `scripts/experiment_ajuste_goles_temporada.py`: elegir en DEV, y en T1, T2 y T3 bajar el log-loss de totales (O1.5, O2.5, O3.5), no empeorar el ECE de O2.5 ni el de O3.5 en mas de 0.005 ni el log-loss 1X2 en mas de 0.001, con IC95 del bootstrap pareado del delta acumulado bajo cero.

### Tabla por ventana
| Ventana | Fechas | n | log-loss totales base → variante | ECE O2.5 | ECE O3.5 | log-loss 1X2 | sesgo goles base (esp − real) |
|---|---|---|---|---|---|---|---|
| DEV | 2008-08-10 a 2013-03-03 | 1438 | 0.6153 → 0.6154 | 0.0441 → 0.0424 | 0.0361 → 0.0418 | 1.0397 → 1.0398 | -0.024 |
| T1 | 2013-03-03 a 2017-09-24 | 1368 | 0.6166 (no se evaluó la variante) | 0.0329 | 0.0275 | 0.9989 | -0.057 |
| T2 | 2017-09-24 a 2022-04-16 | 1438 | 0.5910 (no se evaluó la variante) | 0.0321 | 0.0310 | 1.0014 | -0.107 |
| T3 | 2022-04-16 a 2026-11-07 | 1341 | 0.5875 (no se evaluó la variante) | 0.0349 | 0.0498 | 0.9975 | -0.127 |

### Criterio aplicado
Falla el paso 1: la mejor variante en DEV (60_200, D días y k goles) no baja el log-loss de totales (+0.0001). No se abrieron las ventanas de prueba con la variante. Una sola ronda, limpia.

### Como leer el resultado
Lo motivo el post-mortem de voletas del 02-08/11: en sep-oct 2026 la base registra 2.96 goles por partido, contra 2.65-2.78 en todos los anios desde 2007. En la historia, el desvio reciente de goles de la liga no sirve para predecir el siguiente tramo: la rejilla casi siempre elige el encogimiento maximo (k = 200), es decir, casi no mover nada.

### Decision
Produccion sin cambios. El aumento de goles de 2026 queda en observacion con partidos nuevos; el mercado ya lo descuenta, asi que en voletas manda la probabilidad de mercado para los Under de goles.

Reproduccion: [scripts/experiment_ajuste_goles_temporada.py](../scripts/experiment_ajuste_goles_temporada.py), salida `picks_log/experiment_ajuste_goles_temporada.json`.


## Actualizacion (2026-11-06) — Error del modelo en rondas finales

**Veredicto: NO VALIDADO, CON SENAL.** Goles, menos de 3.5 y tarjetas tienen signo estable e IC95 sin cero, pero no pasan Benjamini-Hochberg. Sin cambios; queda en observacion con datos nuevos.

### Que se midio
Modelo de produccion de esta liga, entrenado solo antes de la ronda T-7 de cada etapa. Delta = residuo en rondas T-2 a T menos residuo en T-7 a T-3. Criterio fijado en el docstring antes de correr: DEV 2021-07/2023-06, 3 ventanas anuales, signo esperado en todas, IC95 sin cero y BH q<=0.10 sobre 108 celdas (27 ligas x 4 metricas). Ronda limpia, sin variantes.

### Tabla por ventana
| Metrica | DEV | 2023-24 | 2024-25 | 2025-26 | Delta prueba (IC95) | Aprobada |
|---|---|---|---|---|---|---|
| goles | 0.7702 (n=54) | 0.6962 (n=27) | 0.6406 (n=27) | 0.0586 (n=27) | +0.465 [0.0085, 0.9289] | no |
| under35 | -0.1116 (n=54) | -0.2105 (n=27) | -0.2227 (n=27) | -0.1515 (n=27) | -0.195 [-0.3289, -0.0623] | no |
| tarjetas | 0.3128 (n=54) | -1.0745 (n=27) | -1.0947 (n=27) | -0.2974 (n=27) | -0.822 [-1.4733, -0.2103] | no |
| corners | 0.2405 (n=54) | -0.4341 (n=26) | 0.1634 (n=25) | -0.2291 (n=27) | -0.167 [-1.1086, 0.7673] | no |

Menos de 3.5, en prueba, ultimas 3 rondas frente a las 5 previas: real 0.407 vs 0.607, modelo 0.633 vs 0.638, mercado 0.549 vs 0.605. Patas del filtro de voletas: 37 con ROI -0.323 vs 45 con ROI -0.101.

### Como leer el resultado
El modelo no ve la motivacion, pero esto no prueba que la causa sea esa. El ROI del filtro tiene muestra chica y no decide nada.

### Decision
No cambia produccion. Falta confirmar con partidos futuros.

Reproduccion: `scripts/experiment_fin_temporada_modelo.py`.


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
