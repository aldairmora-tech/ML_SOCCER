# Diagnóstico Eredivisie (72) -- proceso de "arreglar liga por liga"

## Actualizacion (2026-11-09) — ajuste del nivel de goles de la temporada

**Veredicto: RECHAZADO.** No cambia el modelo de goles: multiplicar las lambdas por el ratio reciente de goles reales sobre esperados no mejora de forma estable los totales.

### Que se midio
Modelo de goles de produccion (dixon_coles, config del manifest) en walk-forward sin mirar el futuro, reajuste semanal. Variante: lambdas × f = (A + k) / (E + k), con A y E los goles reales y esperados de la liga en los ultimos D dias. Rejilla D ∈ {60, 120, 240}, k ∈ {25, 75, 200}: 9 variantes. Datos hasta el 2026-11-08. Criterio fijado antes de abrir las pruebas en `scripts/experiment_ajuste_goles_temporada.py`: elegir en DEV, y en T1, T2 y T3 bajar el log-loss de totales (O1.5, O2.5, O3.5), no empeorar el ECE de O2.5 ni el de O3.5 en mas de 0.005 ni el log-loss 1X2 en mas de 0.001, con IC95 del bootstrap pareado del delta acumulado bajo cero.

### Tabla por ventana
| Ventana | Fechas | n | log-loss totales base → variante | ECE O2.5 | ECE O3.5 | log-loss 1X2 | sesgo goles base (esp − real) |
|---|---|---|---|---|---|---|---|
| DEV | 2012-08-05 a 2016-02-28 | 1158 | 0.6018 → 0.6018 | 0.0454 → 0.0432 | 0.0474 → 0.0509 | 0.9965 → 0.9973 | +0.016 |
| T1 | 2016-02-28 a 2019-09-22 | 1082 | 0.5854 → 0.5861 | 0.0267 → 0.0236 | 0.0161 → 0.0302 | 0.9443 → 0.9441 | -0.058 |
| T2 | 2019-09-22 a 2023-04-16 | 1051 | 0.6102 → 0.6100 | 0.0382 → 0.0211 | 0.0369 → 0.0307 | 0.9616 → 0.9615 | +0.196 |
| T3 | 2023-04-16 a 2026-11-07 | 1088 | 0.5877 → 0.5872 | 0.0382 → 0.0347 | 0.0469 → 0.0402 | 0.9681 → 0.9701 | -0.138 |

### Criterio aplicado
Variante elegida en DEV: 120_200 (delta DEV -0.0000). T1: delta +0.0007, no cumple; T2: delta -0.0002, cumple; T3: delta -0.0005, no cumple. IC95 del delta acumulado: [-0.0017, +0.0017] (no queda entero bajo cero). Una sola ronda, limpia.

### Como leer el resultado
Lo motivo el post-mortem de voletas del 02-08/11: en sep-oct 2026 la base registra 2.96 goles por partido, contra 2.65-2.78 en todos los anios desde 2007. Desde agosto 2026 (fuera del criterio), el sesgo del modelo base es -0.66 goles por partido y con la variante -0.40. En la historia, el desvio reciente de goles de la liga no sirve para predecir el siguiente tramo: la rejilla casi siempre elige el encogimiento maximo (k = 200), es decir, casi no mover nada.

### Decision
Produccion sin cambios. El aumento de goles de 2026 queda en observacion con partidos nuevos; el mercado ya lo descuenta, asi que en voletas manda la probabilidad de mercado para los Under de goles.

Reproduccion: [scripts/experiment_ajuste_goles_temporada.py](../scripts/experiment_ajuste_goles_temporada.py), salida `picks_log/experiment_ajuste_goles_temporada.json`.


## Resumen

Backtest histórico sin leakage, validado en **3 ventanas disjuntas** para
Corners (y 2 para 1X2 -- sin cuota 1X2 confiable antes de 2021-10-24,
igual que en otras ligas del proyecto). Conclusión:

- **Los 3 mercados salen con ROI pooled negativo en todas las ventanas
  disponibles.** No es un caso de "un lado se invierte entre ventanas"
  como en Premier League -- aqui el mercado completo pierde,
  independientemente de como se desagregue.
- **Corners**: pooled negativo en las 3 ventanas (-0.73%, -3.12%,
  -10.21%). El lado "bueno" (Over vs Under) se invierte entre ventanas
  (Under +17.47% en W0 pero -11.42%/-9.80% en W1/W2; Over -13.44% en W0
  pero +2.90% en W1 y -11.00% en W2) -- no hay ninguna exclusion de lado
  que arregle las 3 ventanas a la vez.
- **1X2**: los 3 lados (home, draw, away) son negativos en **ambas**
  ventanas con cuota disponible -- no es un sesgo de un lado, es el
  mercado completo.
- **Ronda 2 (features prestadas)**: ninguna de las 4 rescata Corners ni
  Cards -- quedan negativos con y sin cada feature.
- **Decisión operativa**: dejar de servir Corners y 1X2 (goles) por
  completo en esta liga. Cards queda sin cambios (una sola ventana con
  cuota confiable, n=207, insuficiente para decidir).

## Paso (a)-(c): baseline y desagregación, 3 ventanas disjuntas

Ventanas: W0 cutoff 2019-10-24/test-end 2021-10-24; W1 cutoff
2021-10-24/test-end 2023-10-24; W2 cutoff 2023-10-24/test-end
2025-10-24.

| Mercado | Lado | W0 (2019-21) | W1 (2021-23) | W2 (2023-25) |
|---|---|---:|---:|---:|
| Corners | Over | n=1220, -13.44% | n=1074, +2.90% | n=649, -11.00% |
| Corners | Under | n=852, +17.47% | n=779, -11.42% | n=1228, -9.80% |
| 1X2 | home | -- (sin cuota) | n=125, -27.65% | n=263, -14.26% |
| 1X2 | draw | -- (sin cuota) | n=129, -8.35% | n=321, -5.44% |
| 1X2 | away | -- (sin cuota) | n=87, -53.05% | n=189, -12.55% |
| Cards | Over | -- (sin cuota) | -- (sin cuota) | n=102, -17.26% |
| Cards | Under | -- (sin cuota) | -- (sin cuota) | n=105, -4.29% |

Corners pooled por ventana: W0 -0.73%, W1 -3.12%, W2 -10.21% -- negativo
en las 3, aunque el lado que más pierde cambia cada vez (no hay un filtro
de lado estable). 1X2: los 3 lados negativos en ambas ventanas con cuota
(home -27.65%/-14.26%, draw -8.35%/-5.44%, away -53.05%/-12.55%) --
magnitud distinta entre ventanas pero misma dirección en los 3 lados, lo
que apunta a un problema del modelo de goles en esta liga, no de un lado
en particular.

## Ronda 2 -- features "prestadas" de otras ligas

Las 4 features estándar (Eredivisie usa los builders genéricos, sin
nada nativo tipo XI/SOT), validadas en las 2 ventanas disjuntas grandes
(2021-23, 2023-25) vía `scripts/experiment_eredivisie_enriched.py`:

| Feature agregada | Funciona en | W1 (2021-23) | W2 (2023-25) | Veredicto |
|---|---|---:|---:|---|
| SOT en Corners | La Liga 2 (567) | Corners -3.12% -> -2.37% | Corners -10.21% -> -10.66% | Mixto, sigue negativo en ambas -> **Descartada** |
| Tiros bloqueados en Cards | La Liga 2 (567) | (sin cuota Cards) | Cards -10.68% -> -9.00% | Sigue muy negativo -> **Descartada** |
| Crosses precisos en Corners | Argentina (636) | Corners -3.12% -> -2.21% | Corners -10.21% -> -11.74% | Mixto, sigue negativo en ambas -> **Descartada** |
| XI/alineación en Cards | Portugal (462) | (sin cuota Cards) | Cards -10.68% -> -11.10% | Empeora -> **Descartada** |

**Conclusión de la Ronda 2**: ninguna de las 4 features prestadas revierte
el signo de Corners o Cards en ninguna ventana. Confirma que el problema
no es "falta una señal ya existente en el código" -- en esta liga,
distinto de las demás analizadas, da la impresión de que el propio
modelo de probabilidades (no solo la selección post-hoc) necesita
revisión antes de poder servir picks de Corners o 1X2 con algún edge.

## Receta aplicada a Eredivisie

- **Corners: no servir este mercado.** Negativo pooled en las 3
  ventanas; ningún filtro de lado lo arregla de forma consistente
  (el lado "bueno" se invierte entre ventanas); ninguna de las 4
  features prestadas lo rescata.
- **1X2 (goles): no servir este mercado.** Los 3 lados son negativos en
  ambas ventanas con cuota -- no hay un lado "seguro" que excluir
  selectivamente, hay que excluir el mercado completo.
- **Cards: sin cambios.** Solo 1 ventana con cuota confiable (n=207);
  insuficiente para decidir nada, igual que en las demás ligas del
  proyecto con este mismo límite de cobertura histórica.

**Aplicado en producción** (2026-10-24): se agregó la entrada `72` en
`LEAGUE_SELECTION_OVERRIDES` (`scripts/generate_picks_per_league.py`),
excluyendo "Corners Over/Under" y "1X2 (goles)" por completo. Esto
requirió extender el mecanismo para poder excluir el mercado 1X2 entero
(antes solo soportaba excluir lados individuales vía
`exclude_1x2_sides`, usado para Championship/9).

## Conclusión final

(a) baseline en 3 ventanas disjuntas, (b)-(c) desagregación sin ningún
filtro de lado que arregle Corners o 1X2 de forma estable, y (d) las 4
features prestadas de la Ronda 2 sin éxito -- **se cierra esta liga**.
De las 3 ligas cerradas hasta ahora (La Liga, Premier League,
Championship, Eredivisie), esta es la que requiere el cambio operativo
más drástico: solo queda habilitado el mercado Cards, y con una sola
ventana de evidencia. Cualquier intento futuro de recuperar Corners o
1X2 en esta liga probablemente necesite revisar el modelo de
probabilidades de base (no solo la capa de selección), ya que ni el
filtrado por lado ni las features adicionales cambian el signo.

## Archivos de origen

- `backtest_historico_eredivisie_baseline_w0_2019-10-24.json` / `w1_2021-10-24` / `w2_2023-10-24` -- baseline, paso (a)-(c).
- `scripts/experiment_eredivisie_enriched.py` -- Ronda 2, las 4 features, 2 ventanas grandes.
