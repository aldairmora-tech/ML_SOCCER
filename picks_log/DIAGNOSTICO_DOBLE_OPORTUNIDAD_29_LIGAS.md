# Doble Oportunidad (1X/12/X2) — las 29 ligas

Fecha: 2026-10-30. Estado: **CERRADO, 0 de 29 ligas. Sin cambio en producción.**
Reemplaza al piloto `DIAGNOSTICO_DOBLE_OPORTUNIDAD_PILOTO_2026-10-30.md`.

## Método

`python -m scripts.backtest_double_chance` (nuevo):

- Probabilidades: las del modelo de goles **de producción** de cada liga
  (team_poisson, dixon_coles, dixon_coles_residual), tomadas de los volcados
  sin leakage `backtest_historico_calib_all_w{1,2,3}_*.json`
  (`--min-ev -1`). P(1X)=p_home+p_draw, etc. No hubo que re-entrenar.
- Cuotas: market_id=2, promedio entre casas, cada casa cuenta una vez por
  clase, ≥3 casas. El script viejo (`experiment_goals_doublechance.py`) no
  reconocía las etiquetas más comunes ("1X", "X2", "12", "1/X", ...) ni
  los nombres cortos o en orden invertido ("Draw or QPR"). Ahora se clasifica
  el 99.9% de las filas. La orientación 1X/X2 de las etiquetas con nombre
  coincide con el modelo igual que la de las genéricas (76% vs 77%).
- Ventanas anuales disjuntas: 2022-23, 2023-24, 2024-25, 2025-26. 2021-22 no
  tiene volcado de 1X2. Regla: positivo en todas las ventanas con n≥20, al
  menos 3 de ellas, e IC95% bootstrap por partido > 0.

## Resultado (EV>0, regla de producción)

Agregado de las 29 ligas: 23.023 picks, ROI −11.43%; negativo en todas las
ventanas y en las 3 clases (1X −11.15%, 12 −6.87%, X2 −11.92%). Con EV>0.05
y EV>0.10 empeora (−13.48%, −15.06%): cuanto más "ventaja" cree tener el
modelo, peor le va. Es sobreconfianza frente a este mercado.

Un solo (liga, clase) pasó el primer filtro: **Argentina (636) "1X"**, con
+8.9% (n=81), +18.2% (45) y +20.8% (95) en 2022-25, IC95% [+5.0%, +23.0%].
Era robusto a ≥3/5/8 casas y a varios umbrales de EV, y le ganaba a apostar
1X a ciegas (≈0% en esas temporadas). Pero su ventana 2025-26 tenía solo 8
picks, porque el backtest descarta entera la temporada en curso (2026 en
Argentina). Se regeneró con `--include-in-progress`
(`backtest_historico_calib_636_w3_inprogress_2025-10-24.json`, 480 partidos
en vez de 180): **2025-26 = −6.8% (n=77)**. No pasa. Con ~116
combinaciones liga×clase probadas, un falso positivo así era esperable.

Ninguna otra liga podía pasar con más datos de 2026: todas ya tienen alguna
ventana 2022-25 negativa en cada clase.

## Cambios de código

- `scripts/backtest_double_chance.py` + `tests/test_double_chance.py`.
- `scripts/backtest_historical_roi_v1.py`: nueva opción
  `--include-in-progress` (apagada por defecto) que conserva los partidos
  ya jugados de temporadas en curso. Es útil para cualquier revalidación en
  ligas de temporada calendario.
- No se agregó el mercado a `generate_picks_per_league.py` ni a
  `settle_picks.py`.
