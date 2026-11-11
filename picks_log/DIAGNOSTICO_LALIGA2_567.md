# Diagnóstico La Liga 2 (567) -- proceso de "arreglar liga por liga"

## Actualizacion (2026-11-09) — ajuste del nivel de goles de la temporada

**Veredicto: RECHAZADO.** No cambia el modelo de goles: multiplicar las lambdas por el ratio reciente de goles reales sobre esperados no mejora de forma estable los totales.

### Que se midio
Modelo de goles de produccion (team_poisson, config del manifest) en walk-forward sin mirar el futuro. Variante: lambdas × f = (A + k) / (E + k), con A y E los goles reales y esperados de la liga en los ultimos D dias. Rejilla D ∈ {60, 120, 240}, k ∈ {25, 75, 200}: 9 variantes. Datos hasta el 2026-11-08. Criterio fijado antes de abrir las pruebas en `scripts/experiment_ajuste_goles_temporada.py`: elegir en DEV, y en T1, T2 y T3 bajar el log-loss de totales (O1.5, O2.5, O3.5), no empeorar el ECE de O2.5 ni el de O3.5 en mas de 0.005 ni el log-loss 1X2 en mas de 0.001, con IC95 del bootstrap pareado del delta acumulado bajo cero.

### Tabla por ventana
| Ventana | Fechas | n | log-loss totales base → variante | ECE O2.5 | ECE O3.5 | log-loss 1X2 | sesgo goles base (esp − real) |
|---|---|---|---|---|---|---|---|
| DEV | 2018-08-19 a 2020-09-08 | 926 | 0.5958 → 0.5965 | 0.0215 → 0.0162 | 0.0058 → 0.0059 | 1.0889 → 1.0894 | -0.004 |
| T1 | 2020-09-08 a 2022-09-28 | 1012 | 0.5920 (no se evaluó la variante) | 0.0187 | 0.0051 | 1.0746 | -0.032 |
| T2 | 2022-09-28 a 2024-10-18 | 958 | 0.6007 (no se evaluó la variante) | 0.0242 | 0.0117 | 1.0870 | +0.011 |
| T3 | 2024-10-18 a 2026-11-07 | 973 | 0.6263 (no se evaluó la variante) | 0.0470 | 0.0407 | 1.0631 | -0.126 |

### Criterio aplicado
Falla el paso 1: la mejor variante en DEV (240_200, D días y k goles) no baja el log-loss de totales (+0.0007). No se abrieron las ventanas de prueba con la variante. Una sola ronda, limpia.

### Como leer el resultado
Lo motivo el post-mortem de voletas del 02-08/11: en sep-oct 2026 la base registra 2.96 goles por partido, contra 2.65-2.78 en todos los anios desde 2007. En la historia, el desvio reciente de goles de la liga no sirve para predecir el siguiente tramo: la rejilla casi siempre elige el encogimiento maximo (k = 200), es decir, casi no mover nada.

### Decision
Produccion sin cambios. El aumento de goles de 2026 queda en observacion con partidos nuevos; el mercado ya lo descuenta, asi que en voletas manda la probabilidad de mercado para los Under de goles.

Reproduccion: [scripts/experiment_ajuste_goles_temporada.py](../scripts/experiment_ajuste_goles_temporada.py), salida `picks_log/experiment_ajuste_goles_temporada.json`.


## Actualizacion (2026-11-06) — Error del modelo en rondas finales

**Veredicto: VALIDADO como error del modelo en tarjetas.** Tarjetas cumple el criterio. El modelo sobrestima tarjetas en las ultimas 3 rondas. No prueba ganancia: solo hay 32 partidos con mercado de tarjetas en prueba. No cambia produccion; activarlo lo decide el usuario.

### Que se midio
Modelo de produccion de esta liga, entrenado solo antes de la ronda T-7 de cada etapa. Delta = residuo en rondas T-2 a T menos residuo en T-7 a T-3. Criterio fijado en el docstring antes de correr: DEV 2021-07/2023-06, 3 ventanas anuales, signo esperado en todas, IC95 sin cero y BH q<=0.10 sobre 108 celdas (27 ligas x 4 metricas). Ronda limpia, sin variantes.

### Tabla por ventana
| Metrica | DEV | 2023-24 | 2024-25 | 2025-26 | Delta prueba (IC95) | Aprobada |
|---|---|---|---|---|---|---|
| goles | 0.2534 (n=66) | 0.2346 (n=33) | -0.1759 (n=33) | -0.2296 (n=33) | -0.057 [-0.4513, 0.334] | no |
| under35 | -0.0309 (n=66) | -0.0836 (n=33) | 0.0604 (n=33) | 0.0717 (n=33) | +0.016 [-0.0891, 0.1191] | no |
| tarjetas | -0.7277 (n=66) | -1.0322 (n=33) | -0.9028 (n=33) | -1.3585 (n=33) | -1.098 [-1.693, -0.4524] | si |
| corners | -0.0023 (n=66) | -0.3189 (n=33) | -0.8874 (n=33) | -0.5298 (n=33) | -0.579 [-1.3578, 0.2074] | no |

Menos de 3.5, en prueba, ultimas 3 rondas frente a las 5 previas: real 0.737 vs 0.727, modelo 0.766 vs 0.772, mercado 0.688 vs 0.736. Patas del filtro de voletas: 66 con ROI 0.036 vs 55 con ROI -0.139.

### Como leer el resultado
El modelo no ve la motivacion, pero esto no prueba que la causa sea esa. El ROI del filtro tiene muestra chica y no decide nada.

### Decision
No cambia produccion. Falta confirmar con partidos futuros.

Reproduccion: `scripts/experiment_fin_temporada_modelo.py`.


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
