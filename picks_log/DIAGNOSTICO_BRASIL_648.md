# Diagnóstico Brasileirão / Brasil (648) -- proceso de "arreglar liga por liga"

## Actualizacion (2026-11-09) — ajuste del nivel de goles de la temporada

**Veredicto: RECHAZADO.** No cambia el modelo de goles: multiplicar las lambdas por el ratio reciente de goles reales sobre esperados no mejora de forma estable los totales.

### Que se midio
Modelo de goles de produccion (dixon_coles, config del manifest) en walk-forward sin mirar el futuro, reajuste semanal. Variante: lambdas × f = (A + k) / (E + k), con A y E los goles reales y esperados de la liga en los ultimos D dias. Rejilla D ∈ {60, 120, 240}, k ∈ {25, 75, 200}: 9 variantes. Datos hasta el 2026-11-08. Criterio fijado antes de abrir las pruebas en `scripts/experiment_ajuste_goles_temporada.py`: elegir en DEV, y en T1, T2 y T3 bajar el log-loss de totales (O1.5, O2.5, O3.5), no empeorar el ECE de O2.5 ni el de O3.5 en mas de 0.005 ni el log-loss 1X2 en mas de 0.001, con IC95 del bootstrap pareado del delta acumulado bajo cero.

### Tabla por ventana
| Ventana | Fechas | n | log-loss totales base → variante | ECE O2.5 | ECE O3.5 | log-loss 1X2 | sesgo goles base (esp − real) |
|---|---|---|---|---|---|---|---|
| DEV | 2020-05-06 a 2021-12-21 | 760 | 0.5989 → 0.5998 | 0.0361 → 0.0510 | 0.0307 → 0.0328 | 1.0484 → 1.0479 | +0.007 |
| T1 | 2021-12-21 a 2023-08-07 | 558 | 0.6065 (no se evaluó la variante) | 0.0624 | 0.0276 | 1.0355 | -0.081 |
| T2 | 2023-08-07 a 2025-03-23 | 582 | 0.5978 (no se evaluó la variante) | 0.0687 | 0.0387 | 1.0352 | -0.080 |
| T3 | 2025-03-23 a 2026-11-06 | 719 | 0.6168 (no se evaluó la variante) | 0.0593 | 0.0319 | 1.0011 | -0.104 |

### Criterio aplicado
Falla el paso 1: la mejor variante en DEV (120_200, D días y k goles) no baja el log-loss de totales (+0.0010). No se abrieron las ventanas de prueba con la variante. Una sola ronda, limpia.

### Como leer el resultado
Lo motivo el post-mortem de voletas del 02-08/11: en sep-oct 2026 la base registra 2.96 goles por partido, contra 2.65-2.78 en todos los anios desde 2007. En la historia, el desvio reciente de goles de la liga no sirve para predecir el siguiente tramo: la rejilla casi siempre elige el encogimiento maximo (k = 200), es decir, casi no mover nada.

### Decision
Produccion sin cambios. El aumento de goles de 2026 queda en observacion con partidos nuevos; el mercado ya lo descuenta, asi que en voletas manda la probabilidad de mercado para los Under de goles.

Reproduccion: [scripts/experiment_ajuste_goles_temporada.py](../scripts/experiment_ajuste_goles_temporada.py), salida `picks_log/experiment_ajuste_goles_temporada.json`.


## Actualizacion (2026-11-07) — viaje y altitud del visitante frente al mercado

**Veredicto: RECHAZADO en los 3 mercados.** El viaje y la altitud no agregan informacion sobre la probabilidad del mercado. Produccion no cambia.

### Que se midio
Logistica walk-forward mensual: mercado sin margen + intercepto (base) frente a base + altitud ganada, viaje o ambas. DEV 2021-22 elige una variante; pruebas 2023, 2024 y 2025-26. Exige mejorar en las 3 ventanas, IC95 del bootstrap pareado bajo cero y BH q=0.05 sobre las celdas de las 5 ligas probadas. Datos hasta el 2026-11-01. No mide si el modelo propio mejoraria con estas variables.

### Tabla por ventana
Delta de log-loss; negativo significa que la variante mejora.

| Mercado | Variante | 2023 | 2024 | 2025-26 | Delta acumulado (IC95) | Veredicto |
|---|---|---|---|---|---|---|
| local | ambas | +0.00197 (n=365) | +0.00092 (n=358) | +0.00030 (n=573) | +0.00094 [+0.00001, +0.00186] | RECHAZADO |
| goles | alt_gain | +0.00050 (n=339) | +0.00211 (n=358) | +0.00078 (n=559) | +0.00108 [-0.00033, +0.00254] | RECHAZADO |
| corners | - | - | - | - | no gana en DEV | RECHAZADO |

### Criterio aplicado
Ronda limpia unica, con el criterio fijado antes de abrir las pruebas. 3 variantes por celda. Ninguna celda de esta liga cumple las 3 ventanas.

### Decision
Sin cambios. Altitud por ciudad, con coordenadas de Open-Meteo y correcciones manuales. No repetir sin datos nuevos.

Reproduccion: [scripts/experiment_viaje_altitud.py](../scripts/experiment_viaje_altitud.py).

## Actualizacion (2026-11-06) — Error del modelo en rondas finales

**Veredicto: NO VALIDADO, CON SENAL.** Goles tiene signo estable e IC95 sin cero, pero no pasa Benjamini-Hochberg y DEV es casi cero. Sin cambios; queda en observacion con datos nuevos.

### Que se midio
Modelo de produccion de esta liga, entrenado solo antes de la ronda T-7 de cada etapa. Delta = residuo en rondas T-2 a T menos residuo en T-7 a T-3. Criterio fijado en el docstring antes de correr: DEV 2021-07/2023-06, 3 ventanas anuales, signo esperado en todas, IC95 sin cero y BH q<=0.10 sobre 108 celdas (27 ligas x 4 metricas). Ronda limpia, sin variantes.

### Tabla por ventana
| Metrica | DEV | 2023-24 | 2024-25 | 2025-26 | Delta prueba (IC95) | Aprobada |
|---|---|---|---|---|---|---|
| goles | 0.0068 (n=60) | 0.4184 (n=30) | 0.5632 (n=30) | 0.4781 (n=30) | +0.487 [0.0958, 0.878] | no |
| under35 | 0.0166 (n=60) | -0.0564 (n=30) | -0.0442 (n=30) | -0.09 (n=30) | -0.064 [-0.1789, 0.0497] | no |
| tarjetas | 0.4947 (n=60) | 0.2818 (n=30) | -0.4836 (n=30) | -1.1049 (n=30) | -0.436 [-1.0312, 0.1469] | no |
| corners | 0.3694 (n=60) | 0.1494 (n=30) | 0.246 (n=30) | -1.4965 (n=30) | -0.367 [-1.1837, 0.5119] | no |

Menos de 3.5, en prueba, ultimas 3 rondas frente a las 5 previas: real 0.722 vs 0.787, modelo 0.772 vs 0.773, mercado 0.727 vs 0.746. Patas del filtro de voletas: 33 con ROI -0.102 vs 42 con ROI -0.037.

### Como leer el resultado
El modelo no ve la motivacion, pero esto no prueba que la causa sea esa. El ROI del filtro tiene muestra chica y no decide nada.

### Decision
No cambia produccion. Falta confirmar con partidos futuros.

Reproduccion: `scripts/experiment_fin_temporada_modelo.py`.


## Actualizacion (2026-11-05) — Final de temporada y equipos sin meta

**Veredicto: RECHAZADO contra el mercado.** Ninguna celda cumple el criterio. No cambia el modelo ni ninguna regla de picks o voletas.

### Que se midio
Partidos desde 2021-07 con rondas de la API. Residuo real menos mercado sin margen, solo esta liga. Grupos: FINAL (ultimas 3 rondas) y DISPAR (un equipo sin meta). Criterio fijado en el docstring del script antes de abrir datos: DEV 2021-07/2023-06 y 3 ventanas anuales de prueba, signo de DEV en todas, IC95 sin cero y BH q<=0.10.

### Tabla por ventana
| Grupo y mercado | DEV | 2023-24 | 2024-25 | 2025-26 | Delta prueba (IC95) |
|---|---|---|---|---|---|
| FINAL over25 | -0.0283 (n=60) | 0.0957 (n=30) | 0.1462 (n=30) | 0.0384 (n=30) | +0.092 [-0.0161, 0.194] |
| FINAL favorito | 0.0424 (n=60) | 0.0272 (n=30) | 0.0722 (n=30) | 0.0785 (n=30) | +0.059 [-0.0444, 0.1623] |
| FINAL corners | 0.0602 (n=60) | 0.0128 (n=30) | 0.0648 (n=30) | -0.012 (n=30) | +0.021 [-0.0851, 0.13] |
| FINAL tarjetas | None (n=0) | -0.0774 (n=13) | 0.0438 (n=28) | -0.0489 (n=27) | -0.020 [-0.1429, 0.1044] |
| DISPAR con_meta | 0.0277 (n=13) | -0.1393 (n=12) | 0.0083 (n=10) | 0.1124 (n=6) | -0.033 [-0.1956, 0.1325] |

Real en FINAL frente a base: goles 2.72 vs 2.42, corners 10.38 vs 10.35, tarjetas 4.74 vs 4.9. Dos equipos sin meta: solo 11 partidos en toda la historia, sin muestra.

### Criterio aplicado
Ronda limpia, una sola definicion, 9 celdas por liga. Ninguna celda de esta liga con muestra cumple.

### Como leer el resultado
La definicion usa zonas genericas (25% arriba, 20% abajo) y no cuenta a equipos ya descendidos o ya clasificados. No se evaluo el modelo de produccion, que no ve la motivacion: el mercado no deja residuo, pero el modelo podria dejarlo.

### Decision
Queda igual. Sirve solo como contexto cualitativo en una voleta. Evidencia pendiente: residuo del modelo en rondas finales.

Reproduccion: `scripts/fetch_rondas_historicas.py` y `scripts/experiment_fin_temporada.py`.


## Resumen

Backtest histórico sin leakage, validado en **3 ventanas disjuntas**
para Corners (2 para 1X2, sin cuota confiable antes de 2021-10-24; Cards
solo tiene 1 ventana con odds, n=557, insuficiente según la regla de
oro). Esta liga ya usa nativamente una feature de "saves" en su
`cards_builder` de producción (`build_cards_rows_with_saves`, igual que
Pro League/208, Veikkausliiga/292 y Besta deild/345) -- pero "saves" es
una feature DISTINTA de "tiros bloqueados" (La Liga 2/567), así que las
4 features estándar de la Ronda 2 son genuinamente "prestadas" aquí
(mismo razonamiento que en Besta deild/345). Conclusión:

- **Corners: ningún lado estable, se invierte COMPLETAMENTE entre
  ventanas** -- "Over": +0.09% (W0), +1.62% (W1), -18.94% (W2); "Under":
  -6.83% (W0), -7.43% (W1), +5.01% (W2). Cada lado es positivo en las
  ventanas más antiguas y se vuelve severamente negativo (Over) o
  positivo (Under) en la más reciente -- justo lo opuesto entre sí. Se
  excluye el mercado completo.
- **1X2: los 3 lados negativos en ambas ventanas con cuota** (home
  -3.41%/-9.36%, draw -15.27%/-12.12%, away -17.90%/-22.95%) -- se
  excluye el mercado completo.
- **Cards: muestra insignificante para validar** (solo 1 ventana con
  odds, n=557, ROI pooled -3.13%: "Over" -7.48%, "Under" +11.01%) -- sin
  2da ventana, no se puede decidir nada adicional; la regla global
  "solo Under" ya es coherente con este único dato.
- **Ronda 2 (las 4 features, todas genuinamente prestadas)**: confirmado
  que NINGUNA estabiliza Corners -- tanto SOT como crosses reproducen el
  mismo patrón de inversión entre ventanas que el baseline (Over positivo
  en W1, muy negativo en W2; Under al revés), sin excepción. Tiros
  bloqueados y XI no tocan Corners/1X2 (solo Cards) y no mejoran Cards de
  forma validable (solo 1 ventana).

## Paso (a)-(c): baseline y desagregación por lado, 3 ventanas disjuntas

Ventanas: W0 cutoff 2019-10-24/test-end 2021-10-24; W1 cutoff
2021-10-24/test-end 2023-10-24; W2 cutoff 2023-10-24/test-end 2025-10-24.

| Mercado | Lado | W0 (2019-21) | W1 (2021-23) | W2 (2023-25) |
|---|---|---:|---:|---:|
| Corners | Over | n=1994, +0.09% | n=1686, +1.62% | n=1480, -18.94% |
| Corners | Under | n=1296, -6.83% | n=1308, -7.43% | n=1558, +5.01% |
| 1X2 | home | -- (sin cuota) | n=90, -3.41% | n=267, -9.36% |
| 1X2 | draw | -- (sin cuota) | n=114, -15.27% | n=168, -12.12% |
| 1X2 | away | -- (sin cuota) | n=133, -17.90% | n=350, -22.95% |
| Cards | over | -- (sin cuota) | -- (sin odds) | n=426, -7.48% |
| Cards | under | -- (sin cuota) | -- (sin odds) | n=131, +11.01% |

Totales originales por ventana (sin desagregar): W0 Corners -2.64%
(n=3290, sin 1X2/Cards); W1 Corners -2.33% (n=2994), 1X2 -13.14%
(n=337); W2 Corners -6.66% (n=3038), 1X2 -16.01% (n=785), Cards -3.13%
(n=557).

Corners es el caso más claro de "inversión completa de signo entre
lados y ventanas" visto hasta ahora -- Over y Under literalmente
intercambian de signo entre W1 y W2, al mismo tiempo. Ningún filtro de
lado puede capturar esto de forma estable.

## Ronda 2 -- las 4 features, todas genuinamente "prestadas"

Validadas en las 2 ventanas disjuntas grandes (2021-23, 2023-25) vía
`scripts/experiment_brazil_enriched.py`:

| Feature agregada | Fuente | Corners Over W1/W2 | Corners Under W1/W2 | Cards W2 | Veredicto |
|---|---|---:|---:|---:|---|
| SOT en Corners | La Liga 2 (567) | +3.82%/-14.60% | -3.86%/+4.54% | -- | Mismo patrón de inversión que el baseline -> **Descartada** |
| Tiros bloqueados en Cards | La Liga 2 (567) | +1.62%/-18.94% (= baseline) | -7.43%/+5.01% (= baseline) | -4.88% (vs -3.13% baseline) | No cambia Corners/1X2, empeora Cards levemente -> **Descartada** |
| Crosses precisos en Corners | Argentina (636) | +5.20%/-19.42% | -8.16%/+1.85% | -- | Mismo patrón de inversión que el baseline -> **Descartada** |
| XI/alineación en Cards | Portugal (462) | +1.62%/-18.94% (= baseline) | -7.43%/+5.01% (= baseline) | -2.66% (vs -3.13% baseline) | No cambia Corners/1X2, mejora Cards muy levemente, sin 2da ventana -> **No actionable** |

**Conclusión de la Ronda 2**: ninguna de las 4 features prestadas
estabiliza la inversión de signo en Corners ni mejora 1X2; la inversión
es un patrón estructural de la ventana más reciente (W2), no un
artefacto de la selección de features.

## Receta aplicada a Brasil

- **Corners: excluir el mercado completo.** Ningún lado es estable --
  ambos invierten de signo entre ventanas, confirmado sin rescate con
  las 2 features aplicables (SOT, crosses).
- **1X2: excluir el mercado completo.** Los 3 lados negativos en ambas
  ventanas con cuota.
- **Cards: sin cambios.** Solo 1 ventana con odds (n=557), insuficiente
  para decidir; la regla global "solo Under" ya es coherente con el
  único dato disponible (Under +11.01% vs Over -7.48%).

**Aplicado en producción** (2026-10-25): se agregó la entrada `648` en
`LEAGUE_SELECTION_OVERRIDES` (`scripts/generate_picks_per_league.py`),
con `exclude_markets: {"Corners Over/Under", "1X2 (goles)"}`. Verificado
con un `build_candidates` de prueba que las otras ligas no se ven
afectadas.

## Conclusión final

(a) baseline en 3 ventanas disjuntas para Corners (2 para 1X2), (b)-(c)
desagregación por lado revelando una inversión completa de signo entre
ventanas en Corners (sin lado estable posible) y 1X2 negativo en todos
los lados en ambas ventanas, (d) las 4 features prestadas probadas sin
éxito -- **se cierra esta liga**. Mismo patrón de exclusión completa que
Eredivisie (72), Bundesliga (82), Pro League (208) y Veikkausliiga
(292), pero con una causa distinta en Corners: no es que ambos lados
pierdan de forma estable, sino que invierten de signo simultáneamente
entre ventanas -- un caso nuevo de "inconsistencia" para el proyecto.

## Archivos de origen

- `backtest_historico_brazil_baseline_w0_2019-10-24.json` /
  `w1_2021-10-24` / `w2_2023-10-24` -- baseline, paso (a)-(c).
- `scripts/experiment_brazil_enriched.py` -- Ronda 2, 4 features
  prestadas, 2 ventanas disjuntas grandes.
