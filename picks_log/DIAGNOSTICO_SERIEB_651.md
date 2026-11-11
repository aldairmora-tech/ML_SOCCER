# Diagnóstico Serie B / Brasil (651) -- proceso de "arreglar liga por liga"

## Actualizacion (2026-11-09) — ajuste del nivel de goles de la temporada

**Veredicto: RECHAZADO.** No cambia el modelo de goles: multiplicar las lambdas por el ratio reciente de goles reales sobre esperados no mejora de forma estable los totales.

### Que se midio
Modelo de goles de produccion (team_poisson, config del manifest) en walk-forward sin mirar el futuro. Variante: lambdas × f = (A + k) / (E + k), con A y E los goles reales y esperados de la liga en los ultimos D dias. Rejilla D ∈ {60, 120, 240}, k ∈ {25, 75, 200}: 9 variantes. Datos hasta el 2026-11-08. Criterio fijado antes de abrir las pruebas en `scripts/experiment_ajuste_goles_temporada.py`: elegir en DEV, y en T1, T2 y T3 bajar el log-loss de totales (O1.5, O2.5, O3.5), no empeorar el ECE de O2.5 ni el de O3.5 en mas de 0.005 ni el log-loss 1X2 en mas de 0.001, con IC95 del bootstrap pareado del delta acumulado bajo cero.

### Tabla por ventana
| Ventana | Fechas | n | log-loss totales base → variante | ECE O2.5 | ECE O3.5 | log-loss 1X2 | sesgo goles base (esp − real) |
|---|---|---|---|---|---|---|---|
| DEV | 2019-05-12 a 2021-03-26 | 730 | 0.5954 → 0.5969 | 0.0298 → 0.0273 | 0.0336 → 0.0254 | 1.0789 → 1.0788 | -0.034 |
| T1 | 2021-03-26 a 2023-02-08 | 760 | 0.5814 (no se evaluó la variante) | 0.0278 | 0.0131 | 1.0821 | -0.010 |
| T2 | 2023-02-08 a 2024-12-23 | 760 | 0.5881 (no se evaluó la variante) | 0.0397 | 0.0045 | 1.0745 | -0.040 |
| T3 | 2024-12-23 a 2026-11-08 | 747 | 0.5941 (no se evaluó la variante) | 0.0401 | 0.0056 | 1.0719 | -0.078 |

### Criterio aplicado
Falla el paso 1: la mejor variante en DEV (120_200, D días y k goles) no baja el log-loss de totales (+0.0015). No se abrieron las ventanas de prueba con la variante. Una sola ronda, limpia.

### Como leer el resultado
Lo motivo el post-mortem de voletas del 02-08/11: en sep-oct 2026 la base registra 2.96 goles por partido, contra 2.65-2.78 en todos los anios desde 2007. En la historia, el desvio reciente de goles de la liga no sirve para predecir el siguiente tramo: la rejilla casi siempre elige el encogimiento maximo (k = 200), es decir, casi no mover nada.

### Decision
Produccion sin cambios. El aumento de goles de 2026 queda en observacion con partidos nuevos; el mercado ya lo descuenta, asi que en voletas manda la probabilidad de mercado para los Under de goles.

Reproduccion: [scripts/experiment_ajuste_goles_temporada.py](../scripts/experiment_ajuste_goles_temporada.py), salida `picks_log/experiment_ajuste_goles_temporada.json`.


## Actualizacion (2026-11-06) — Error del modelo en rondas finales

**Veredicto: RECHAZADO.** Ninguna metrica muestra un error estable en las rondas finales. Sin cambios.

### Que se midio
Modelo de produccion de esta liga, entrenado solo antes de la ronda T-7 de cada etapa. Delta = residuo en rondas T-2 a T menos residuo en T-7 a T-3. Criterio fijado en el docstring antes de correr: DEV 2021-07/2023-06, 3 ventanas anuales, signo esperado en todas, IC95 sin cero y BH q<=0.10 sobre 108 celdas (27 ligas x 4 metricas). Ronda limpia, sin variantes.

### Tabla por ventana
| Metrica | DEV | 2023-24 | 2024-25 | 2025-26 | Delta prueba (IC95) | Aprobada |
|---|---|---|---|---|---|---|
| goles | 0.0468 (n=60) | 0.3587 (n=30) | -0.0405 (n=30) | -0.2609 (n=30) | +0.019 [-0.3711, 0.407] | no |
| under35 | -0.0299 (n=60) | -0.1372 (n=30) | -0.0267 (n=30) | 0.0213 (n=30) | -0.048 [-0.1577, 0.0579] | no |
| tarjetas | 0.5352 (n=60) | -0.0141 (n=30) | -0.2625 (n=30) | 0.6402 (n=30) | +0.121 [-0.6132, 0.8908] | no |
| corners | 0.4005 (n=60) | 0.5894 (n=30) | -0.4057 (n=30) | 0.7058 (n=30) | +0.296 [-0.6332, 1.1762] | no |

Menos de 3.5, en prueba, ultimas 3 rondas frente a las 5 previas: real 0.756 vs 0.807, modelo 0.828 vs 0.831, mercado 0.765 vs 0.792. Patas del filtro de voletas: 28 con ROI -0.085 vs 15 con ROI -0.155.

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
| FINAL over25 | 0.122 (n=60) | 0.0903 (n=30) | 0.0322 (n=30) | -0.0292 (n=30) | +0.030 [-0.0743, 0.1367] |
| FINAL favorito | 0.0392 (n=60) | 0.0164 (n=30) | -0.0672 (n=30) | 0.0165 (n=30) | -0.012 [-0.1132, 0.0931] |
| FINAL corners | 0.0265 (n=59) | -0.0763 (n=30) | 0.0483 (n=30) | 0.1171 (n=30) | +0.030 [-0.0762, 0.1384] |
| FINAL tarjetas | None (n=0) | None (n=0) | -0.1371 (n=29) | -0.0389 (n=22) | -0.109 [-0.2446, 0.0289] |
| DISPAR con_meta | -0.0447 (n=7) | 0.3182 (n=10) | 0.008 (n=7) | -0.1907 (n=8) | +0.069 [-0.0915, 0.234] |

Real en FINAL frente a base: goles 2.42 vs 2.16, corners 10.66 vs 10.33, tarjetas 5.04 vs 5.05. Dos equipos sin meta: solo 8 partidos en toda la historia, sin muestra.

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
solo tiene 1 ventana con odds, n=211, insuficiente según la regla de
oro). Esta liga ya usa nativamente una feature de "saves" en su
`cards_builder` de producción (`build_belgium_cards_rows_with_saves`,
igual que Pro League/208, Veikkausliiga/292, Besta deild/345 y
Brasil/648) -- pero "saves" es distinta de "tiros bloqueados" (La Liga
2/567), así que las 4 features estándar de la Ronda 2 son genuinamente
"prestadas" aquí (mismo razonamiento que 345/648). Conclusión:

- **Corners "Over": negativo en las 3 ventanas sin excepción**
  (-12.72%/-7.58%/-2.65%, magnitud decreciente pero mismo signo
  siempre) -- se excluye. **"Under": mixto** (-6.98%/-9.62%/+5.64%,
  negativo 2/3, positivo en la más reciente) -- no cumple el criterio
  estricto, se mantiene. Confirmado con Ronda 2: ninguna de las 2
  features de Corners (SOT, crosses) estabiliza "Under" (sigue mixto en
  ambas ventanas grandes con cualquiera de las 2) ni rescata "Over" a
  positivo (sigue negativo en ambas ventanas grandes con cualquiera de
  las 2, aunque algo menos severo).
- **1X2 "away": negativo y consistente en ambas ventanas con cuota**
  (-15.18%/-14.78%, prácticamente idéntico) -- se excluye. **"draw":
  inconsistente** (+10.07%/-30.09%, se invierte severamente) -- se
  mantiene sin evidencia de sesgo. **"home": positivo en ambas
  ventanas pero con muestra minúscula** (n=17, +0.70%; n=51, +36.85%)
  -- demasiado pequeño para confiar como señal real (ver regla de oro:
  preferir n>500 cuando sea posible), se mantiene habilitado sin
  destacarlo como hallazgo.
- **Cards: muestra insignificante** (solo 1 ventana con odds, n=211,
  pooled +1.37%) -- sin 2da ventana, no se puede decidir nada.
- **Ronda 2 (las 4 features, todas genuinamente prestadas)**: ninguna
  cambia la receta de producción -- SOT y crosses no estabilizan
  "Under" ni rescatan "Over"; tiros bloqueados y XI no tocan
  Corners/1X2 y dan resultados similares al baseline en la única
  ventana de Cards disponible.

## Paso (a)-(c): baseline y desagregación por lado, 3 ventanas disjuntas

Ventanas: W0 cutoff 2019-10-24/test-end 2021-10-24; W1 cutoff
2021-10-24/test-end 2023-10-24; W2 cutoff 2023-10-24/test-end 2025-10-24.

| Mercado | Lado | W0 (2019-21) | W1 (2021-23) | W2 (2023-25) |
|---|---|---:|---:|---:|
| Corners | Over | n=886, -12.72% | n=1196, -7.58% | n=1198, -2.65% |
| Corners | Under | n=728, -6.98% | n=1259, -9.62% | n=1219, +5.64% |
| 1X2 | home | -- (sin cuota) | n=17, +0.70% | n=51, +36.85% |
| 1X2 | draw | -- (sin cuota) | n=68, +10.07% | n=172, -30.09% |
| 1X2 | away | -- (sin cuota) | n=289, -15.18% | n=653, -14.78% |
| Cards | over | -- (sin cuota) | -- (sin odds) | n=104, -13.38% |
| Cards | under | -- (sin cuota) | -- (sin odds) | n=107, +15.71% |

Totales originales por ventana (sin desagregar): W0 Corners -10.13%
(n=1614, sin 1X2/Cards); W1 Corners -8.62% (n=2455), 1X2 -9.87%
(n=374); W2 Corners +1.53% (n=2417), 1X2 -14.78% (n=876), Cards +1.37%
(n=211).

## Ronda 2 -- las 4 features, todas genuinamente "prestadas"

Validadas en las 2 ventanas disjuntas grandes (2021-23, 2023-25) vía
`scripts/experiment_serieb_enriched.py`:

| Feature agregada | Fuente | Corners Over W1/W2 | Corners Under W1/W2 | Cards W2 | Veredicto |
|---|---|---:|---:|---:|---|
| SOT en Corners | La Liga 2 (567) | -7.65%/-2.41% | -4.62%/+4.12% | -- | "Over" sigue negativo en ambas; "Under" sigue mixto -> **Descartada** |
| Tiros bloqueados en Cards | La Liga 2 (567) | -7.58%/-2.65% (= baseline) | -9.62%/+5.64% (= baseline) | +9.53% (vs +1.37% baseline) | No cambia Corners/1X2, mejora Cards en la unica ventana pero sin 2da para validar -> **No actionable** |
| Crosses precisos en Corners | Argentina (636) | -7.83%/-0.55% | -9.51%/+0.09% | -- | "Over" sigue negativo en ambas; "Under" sigue mixto -> **Descartada** |
| XI/alineación en Cards | Portugal (462) | -7.58%/-2.65% (= baseline) | -9.62%/+5.64% (= baseline) | +0.74% (vs +1.37% baseline) | No cambia Corners/1X2, Cards practicamente igual -> **Descartada** |

**Conclusión de la Ronda 2**: ninguna feature prestada rescata "Over" a
positivo ni estabiliza "Under" a un signo consistente; 1X2 permanece
idéntico en las 4 variantes (las features de Corners/Cards no afectan
el subconjunto de partidos de 1X2 en esta liga).

## Receta aplicada a Serie B

- **Corners: excluir el lado "Over".** Negativo en las 3 ventanas sin
  excepción, confirmado sin rescate con SOT ni crosses. "Under" se
  mantiene (mixto, sin evidencia suficiente para excluirlo, tampoco se
  estabiliza con la Ronda 2).
- **1X2: excluir solo el lado "away".** Negativo y consistente en
  ambas ventanas con cuota. "Home" y "draw" se mantienen (home es
  positivo pero con muestra demasiado pequeña para confiar; draw se
  invierte entre ventanas).
- **Cards: sin cambios.** Solo 1 ventana con odds (n=211), insuficiente
  para decidir.

**Aplicado en producción** (2026-10-25): se agregó la entrada `651` en
`LEAGUE_SELECTION_OVERRIDES` (`scripts/generate_picks_per_league.py`),
con `exclude_corners_sides: {"over"}` y `exclude_1x2_sides: {"away"}`.
Verificado con un `build_candidates` de prueba que las otras ligas no
se ven afectadas.

## Conclusión final

(a) baseline en 3 ventanas disjuntas para Corners (2 para 1X2), (b)-(c)
desagregación por lado con 2 exclusiones de lado razonables
(Corners-Over, 1X2-away), (d) Ronda 2 con las 4 features prestadas
aplicables confirmando que ninguna cambia la receta -- **se cierra esta
liga**. Caso similar en estructura a La Liga 2 (567) y Argentina (636):
un lado de Corners limpio para excluir, el otro ambiguo y sin rescate
por Ronda 2; un lado de 1X2 limpio para excluir (away), el resto sin
evidencia suficiente (home con muestra demasiado chica para confiar a
pesar de ser positivo en ambas ventanas).

## Archivos de origen

- `backtest_historico_serieb_baseline_w0_2019-10-24.json` /
  `w1_2021-10-24` / `w2_2023-10-24` -- baseline, paso (a)-(c).
- `scripts/experiment_serieb_enriched.py` -- Ronda 2, 4 features
  prestadas, 2 ventanas disjuntas grandes.
