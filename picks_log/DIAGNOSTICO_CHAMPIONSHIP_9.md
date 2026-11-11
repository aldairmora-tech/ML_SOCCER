# Diagnóstico Championship (9) -- proceso de "arreglar liga por liga"

## Actualizacion (2026-11-09) — ajuste del nivel de goles de la temporada

**Veredicto: RECHAZADO.** No cambia el modelo de goles: multiplicar las lambdas por el ratio reciente de goles reales sobre esperados no mejora de forma estable los totales.

### Que se midio
Modelo de goles de produccion (team_poisson, config del manifest) en walk-forward sin mirar el futuro. Variante: lambdas × f = (A + k) / (E + k), con A y E los goles reales y esperados de la liga en los ultimos D dias. Rejilla D ∈ {60, 120, 240}, k ∈ {25, 75, 200}: 9 variantes. Datos hasta el 2026-11-08. Criterio fijado antes de abrir las pruebas en `scripts/experiment_ajuste_goles_temporada.py`: elegir en DEV, y en T1, T2 y T3 bajar el log-loss de totales (O1.5, O2.5, O3.5), no empeorar el ECE de O2.5 ni el de O3.5 en mas de 0.005 ni el log-loss 1X2 en mas de 0.001, con IC95 del bootstrap pareado del delta acumulado bajo cero.

### Tabla por ventana
| Ventana | Fechas | n | log-loss totales base → variante | ECE O2.5 | ECE O3.5 | log-loss 1X2 | sesgo goles base (esp − real) |
|---|---|---|---|---|---|---|---|
| DEV | 2012-08-05 a 2016-02-28 | 2073 | 0.6158 → 0.6160 | 0.0087 → 0.0216 | 0.0100 → 0.0200 | 1.0742 → 1.0738 | +0.023 |
| T1 | 2016-02-28 a 2019-09-22 | 1921 | 0.6114 (no se evaluó la variante) | 0.0270 | 0.0036 | 1.0634 | -0.023 |
| T2 | 2019-09-22 a 2023-04-15 | 2077 | 0.6130 (no se evaluó la variante) | 0.0152 | 0.0174 | 1.0663 | +0.021 |
| T3 | 2023-04-15 a 2026-11-07 | 1907 | 0.6107 (no se evaluó la variante) | 0.0339 | 0.0067 | 1.0653 | -0.050 |

### Criterio aplicado
Falla el paso 1: la mejor variante en DEV (60_200, D días y k goles) no baja el log-loss de totales (+0.0002). No se abrieron las ventanas de prueba con la variante. Una sola ronda, limpia.

### Como leer el resultado
Lo motivo el post-mortem de voletas del 02-08/11: en sep-oct 2026 la base registra 2.96 goles por partido, contra 2.65-2.78 en todos los anios desde 2007. En la historia, el desvio reciente de goles de la liga no sirve para predecir el siguiente tramo: la rejilla casi siempre elige el encogimiento maximo (k = 200), es decir, casi no mover nada.

### Decision
Produccion sin cambios. El aumento de goles de 2026 queda en observacion con partidos nuevos; el mercado ya lo descuenta, asi que en voletas manda la probabilidad de mercado para los Under de goles.

Reproduccion: [scripts/experiment_ajuste_goles_temporada.py](../scripts/experiment_ajuste_goles_temporada.py), salida `picks_log/experiment_ajuste_goles_temporada.json`.


## Actualizacion (2026-11-06) — Error del modelo en rondas finales

**Veredicto: VALIDADO como error del modelo en goles.** Goles cumple el criterio. El modelo subestima goles en las ultimas 3 rondas. No prueba ganancia: contra el mercado, mas de 2.5 goles da +8.4 puntos con IC95 [-1.75, +18.25]. No cambia produccion; activarlo lo decide el usuario.

### Que se midio
Modelo de produccion de esta liga, entrenado solo antes de la ronda T-7 de cada etapa. Delta = residuo en rondas T-2 a T menos residuo en T-7 a T-3. Criterio fijado en el docstring antes de correr: DEV 2021-07/2023-06, 3 ventanas anuales, signo esperado en todas, IC95 sin cero y BH q<=0.10 sobre 108 celdas (27 ligas x 4 metricas). Ronda limpia, sin variantes.

### Tabla por ventana
| Metrica | DEV | 2023-24 | 2024-25 | 2025-26 | Delta prueba (IC95) | Aprobada |
|---|---|---|---|---|---|---|
| goles | 0.1179 (n=72) | 0.3246 (n=36) | 0.6866 (n=36) | 0.8251 (n=36) | +0.612 [0.2341, 0.9919] | si |
| under35 | 0.0537 (n=72) | -0.0332 (n=36) | -0.1838 (n=36) | -0.2007 (n=36) | -0.139 [-0.25, -0.0255] | no |
| tarjetas | -0.9419 (n=72) | -0.1008 (n=34) | -0.1023 (n=36) | -0.3655 (n=36) | -0.190 [-0.6851, 0.294] | no |
| corners | -0.7922 (n=72) | 0.487 (n=36) | 0.5528 (n=36) | -0.5761 (n=36) | +0.154 [-0.7196, 0.9932] | no |

Menos de 3.5, en prueba, ultimas 3 rondas frente a las 5 previas: real 0.657 vs 0.794, modelo 0.748 vs 0.746, mercado 0.681 vs 0.715. Patas del filtro de voletas: 65 con ROI -0.015 vs 63 con ROI 0.128.

### Como leer el resultado
El modelo no ve la motivacion, pero esto no prueba que la causa sea esa. El ROI del filtro tiene muestra chica y no decide nada.

### Decision
No cambia produccion. Falta confirmar con partidos futuros.

Reproduccion: `scripts/experiment_fin_temporada_modelo.py`.


## Resumen

Backtest histórico sin leakage, validado en **3 ventanas disjuntas** para
Corners/1X2 y 1 ventana (única con cuota de Cards confiable) para Cards.
Conclusión:

- **Corners: señal negativa robusta y consistente -- dejar de servir este
  mercado.** Negativo en las 3 ventanas (-12.30%, -5.32%, -7.26%), en
  ambos lados (Over y Under) en cada ventana, y sigue negativo probando
  las 3 features prestadas de la Ronda 2. Es el hallazgo más limpio de
  todo el proceso hasta ahora (La Liga tampoco encontró fix para Corners,
  pero ahí el ROI era más chico, -8% a -12%; aquí llega a -15% en un
  lado de una ventana).
- **1X2: excluir el lado "away" del filtro EV>0.** Negativo en las 2
  ventanas con cuota 1X2 disponible (-14.20% n=288, -7.02% n=811). No se
  pudo conseguir una 3ra ventana porque no hay cuota 1X2 confiable antes
  de 2021-10-24 en esta liga (solo había cuota de Corners). "Draw" y
  "home" no muestran un sesgo estable (home invierte signo entre
  ventanas, draw con muestra chica en W1).
- **Cards: sin cambios.** Solo 1 ventana con cuota confiable (2023-25,
  ROI pooled +0.49%, n=1198); desagregado, Under +6.66% / Over -11.74%.
  Ninguna de las features prestadas mejora el pooled. El cards_builder de
  producción de esta liga ya usa nativamente una feature de XI propia
  (`scripts/train_championship_production.build_cards_rows_with_xi`), así
  que no hay nada más que probar sin datos adicionales.

## Paso (a)-(c): baseline y desagregación, 3 ventanas disjuntas

Ventanas: W0 cutoff 2019-10-24/test-end 2021-10-24 (solo Corners tenía
cuota); W1 cutoff 2021-10-24/test-end 2023-10-24; W2 cutoff
2023-10-24/test-end 2025-10-24.

| Mercado | Lado | W0 (2019-21) | W1 (2021-23) | W2 (2023-25) |
|---|---|---:|---:|---:|
| Corners | Over | n=3278, -15.47% | n=1056, -4.88% | n=961, -6.40% |
| Corners | Under | n=1682, -6.13% | n=2052, -5.54% | n=2510, -7.59% |
| 1X2 | home | -- (sin cuota) | n=65, -6.43% | n=192, +11.23% |
| 1X2 | draw | -- (sin cuota) | n=69, -5.09% | n=231, -11.32% |
| 1X2 | away | -- (sin cuota) | n=288, -14.20% | n=811, -7.02% |
| Cards | Over | -- (sin cuota) | -- (sin cuota) | n=402, -11.74% |
| Cards | Under | -- (sin cuota) | -- (sin cuota) | n=796, +6.66% |

Corners: negativo en los 6 cruces lado×ventana disponibles -- la señal
más consistente de todo el proceso. 1X2 away: negativo en las 2 ventanas
con cuota, con magnitud razonable en ambas (no es un caso de "orden de
magnitud" como Premier League, donde la señal análoga iba de -33% a
-14%).

## Ronda 2 -- features "prestadas" de otras ligas

3 features (no 4 -- XI en Cards ya es nativo de producción en esta liga,
no "prestado"), validadas en las 2 ventanas grandes (2021-23, 2023-25)
vía `scripts/experiment_championship_enriched.py`:

| Feature agregada | Funciona en | W1 (2021-23) | W2 (2023-25) | Veredicto |
|---|---|---:|---:|---|
| SOT en Corners | La Liga 2 (567) | Corners -5.32% -> -8.87% | Corners -7.26% -> -5.03% | Sigue negativo en ambas, no rescata el mercado -> **Descartada** |
| Tiros bloqueados en Cards | La Liga 2 (567) | (sin cuota Cards) | Cards +0.49% -> -5.34% | Empeora -> **Descartada** |
| Crosses precisos en Corners | Argentina (636) | Corners -5.32% -> -6.24% | Corners -7.26% -> -6.04% | Sigue negativo en ambas -> **Descartada** |

**Conclusión de la Ronda 2**: ninguna de las 3 features prestadas revierte
el signo de Corners (sigue negativo en las 2 ventanas con las 3
features) ni mejora Cards. Igual que en La Liga y Premier League, esto
descarta la hipótesis de "falta una señal ya existente en el código" para
esta liga.

## Receta aplicada a Championship

- **Corners: no servir este mercado.** Señal negativa robusta en 3
  ventanas, ambos lados, con y sin las 3 features prestadas -- el
  hallazgo más fuerte y limpio del proceso hasta ahora.
- **1X2: excluir el lado "away" del filtro EV>0.** Confirmado en las 2
  ventanas con cuota disponible (-14.20%, -7.02%); no se pudo validar una
  3ra ventana por falta de cuota 1X2 anterior a 2021.
- **Cards: sin cambios.** Mantener el cards_builder de producción actual
  (con XI nativo); una sola ventana con cuota confiable no permite
  decidir nada más sin acumular más datos reales.

**Aplicado en producción** (2026-10-24): `scripts/generate_picks_per_league.py`
ahora tiene `LEAGUE_SELECTION_OVERRIDES`, un diccionario de exclusiones de
selección por liga. La entrada para la liga 9 excluye el mercado Corners
Over/Under y el lado "away" de 1X2, aplicado dentro de `build_candidates`
(que ahora recibe `league_id`). Es el primer uso de este mecanismo --
antes no existía forma de excluir mercados/lados por liga individual, solo
la regla global "Cards solo Under" para las 29 ligas.

## Conclusión final

(a) baseline en 3 ventanas disjuntas para Corners/1X2 (1 para Cards por
falta de cuota anterior), (b)-(c) desagregación por lado con dos sesgos
estables identificados (Corners negativo siempre, 1X2 away negativo en
ambas ventanas con cuota), y (d) las 3 features prestadas de la Ronda 2
sin éxito -- **se cierra esta liga**. A diferencia de La Liga y Premier
League (sin ningún cambio de producción), aquí sí hay 2 cambios
operativos claros: dejar de servir Corners y excluir "away" de 1X2.
Cualquier mejora futura en Cards necesitaría más historial de cuota
confiable, no más ingeniería sobre lo ya disponible.

## Archivos de origen

- `backtest_historico_championship_baseline_w0_2019-10-24.json` / `w1_2021-10-24` / `w2_2023-10-24` -- baseline, paso (a)-(c).
- `scripts/experiment_championship_enriched.py` -- Ronda 2, las 3 features aplicables, 2 ventanas grandes.
