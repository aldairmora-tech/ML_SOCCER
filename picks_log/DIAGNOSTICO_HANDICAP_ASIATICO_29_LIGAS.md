# Handicap Asiático — las 29 ligas

Fecha: 2026-10-30. Estado: **CERRADO, 0 de 29 ligas. Sin cambio en producción.**

## Método

`python -m scripts.backtest_asian_handicap` (nuevo), en dos pasos:

1. `--dump`: re-entrena el modelo de goles **de producción** de cada liga
   solo con datos hasta el corte (W1 2021-10-24, W2 2023-10-24, W3
   2025-10-24, con partidos jugados de temporadas en curso). Guarda lambdas
   y rho por partido en `picks_log/goal_diff_dist_<liga>_<bloque>.json`
   (87 archivos). La lógica del modelo de goles se extrajo a
   `backtest_historical_roi_v1.predict_goals_test()`; el backtest de
   siempre da resultados idénticos (verificado: 7349/7349 picks iguales en
   Argentina y diferencia 0.0 en 1X2 de 72/82).
2. Evaluación: distribución de diferencia de goles → EV de cada línea y
   lado (los cuartos de línea se liquidan en dos mitades, con devolución).
   Se usa la misma matriz que `GoalLines`: P(local) coincide con producción
   en ~1e-16 en team_poisson, dixon_coles y dixon_coles_residual.
   Hay 5 ventanas anuales disjuntas (2021-22 a 2025-26), con la misma regla
   que en Doble Oportunidad.

## Cuotas: tres problemas de datos que fabricaban ventaja

La primera corrida dio un "candidato" fuerte: **Serie A (384) visitante
underdog**, positivo en las 5 temporadas con IC95% [+4.3%, +15.4%]. Era
falso. La pista fue que "visitante +0.5" (= X2) daba +13.6% mientras X2 en
Doble Oportunidad era negativo para la misma liga.

1. **La convención de signo depende de la casa**, no de la etiqueta. Con
   "Home/Away", unas casas ponen el handicap del local en ambas filas (35,
   16, 20, 23, 5...) y otras el propio de cada lado (38, 58, 64, 40, 65, 59,
   66, 60). Ahora se detecta por (casa, estilo de etiqueta, año) con el
   overround de los pares, y se descarta la combinación si es ambigua
   (<85%).
2. **Cada cuota exige el par de su misma casa** con overround 1.00–1.15.
3. **Filtro de consenso**: se descartan cuotas a más del 10% de la mediana
   entre casas. La casa 38 cotiza pares coherentes entre sí pero absurdos
   (Cremonese–Udinese 2022-10-30: visitante +0.5 a 8.75 con X2 a 1.27).

Control: cuota AH(visitante +0.5) / cuota X2 pasó de un p99 de 1.28 a
0.95–1.09 en el 98% de los partidos (AH paga ~2% más, por su menor margen).
El filtro EV>0 elige justamente las cuotas infladas, así que sin estos
controles un error de carga aparece como "ventaja".

## Resultado (cuotas limpias)

| Variante | Picks | ROI | Candidatos |
|---|---:|---:|---|
| Todas las líneas, EV>0 | 385.894 | −6.71% | ninguno |
| Solo línea principal, EV>0 | 38.506 | −3.32% | ninguno |
| Tau Dixon-Coles simple, EV>0 | 385.663 | −6.75% | ninguno |
| Todas las líneas, EV>0.03 | 318.763 | −7.40% | ninguno |
| Solo línea principal, EV>0.03 | 33.957 | −3.42% | ninguno |
| Todas las líneas, EV>0.06 | 265.184 | −7.98% | 636 local hcp 0 (ver abajo) |
| Solo línea principal, EV>0.06 | 29.647 | −3.12% | ninguno |

### Argentina (636) local con handicap 0 ("empate no válido" del local) — no pasa

Solo aparece como candidato si se elige EV>0.06 a posteriori: +8.6 / +12.5 /
+26.2 / +14.1 / +4.6% (n=70 en 2025-26), IC95% [+3.1%, +20.9%].
Entre EV 0.06 y 0.12 es positivo en las 5 temporadas y el ROI crece con el
EV. Además le gana a apostar a ciegas en todas las temporadas, por 5–10
puntos. Pero:

- Con la regla de producción (EV>0), 2025-26 es negativo en las 4 variantes
  de limpieza de cuotas (desvío máx. 5%/20%, ≥3/≥5 casas): −0.7%, −3.4%,
  −2.3%, −2.1%. El pooled sí da IC>0 (+6.5% a +7.7%).
- Con desvío máx. 20%, EV>0.06 también da negativo en 2025-26 (−1.4%).
- Apostar a ciegas al local "empate no válido" pasó de +2.7 / +4.6 / +10.0%
  (2021-24) a −2.0 / −5.2% (2024-26): el mercado se corrigió en contra del
  local.

Es el mismo patrón que Doble Oportunidad "1X" en Argentina: positivo hasta
2024-25 y plano o negativo en 2025-26. Es el hallazgo que más vale
re-chequear cuando termine la temporada 2026 de Argentina (diciembre),
corriendo `--dump --league-ids 636` y luego
`python -m scripts.backtest_asian_handicap --league-ids 636`.

Serie A visitante underdog con cuotas limpias: +2.37% (n=3480), con
2022-23 en −2.0%; no pasa. Los pocos grupos con todas las ventanas
positivas (1034 local favorito, 1034 local underdog, 651 local) tienen IC
que cruza cero por mucho y alguna ventana con n<20.

En el agregado de las 29 ligas, los favoritos pierden más (−13% a −14%) y
los underdogs menos (−3% a −4%), pero ninguno llega a cero: el modelo no le
gana al margen de las casas en este mercado.

## Observación lateral: tau de Dixon-Coles aplicada dos veces en producción

`DixonColesModel.predict` y `_fit_dc_with_residual` entregan la matriz
**ya corregida** con tau y además `rho`, y
`models/score_lines.derive_lines_from_matrix` vuelve a aplicar tau si
rho≠0. Las probabilidades de producción de las ligas Dixon-Coles usan tau
dos veces: cambia P(local) hasta ~0.01 y sube los empates. Probar tau
simple (`--single-tau`) no cambia la conclusión en Handicap Asiático. No se
tocó producción. Vale la pena revisarlo por separado en 1X2/goles.

## Cambios de código

- `scripts/backtest_asian_handicap.py` + `tests/test_asian_handicap.py`.
- `scripts/backtest_historical_roi_v1.py`: `predict_goals_test()` extraída
  (sin cambio de comportamiento).
- No se agregó el mercado a producción.
