# Tau de Dixon-Coles aplicada dos veces — ¿importa?

Fecha: 2026-10-30. Estado: **sin cambio en producción (efecto despreciable).**

## El problema

`fit_dixon_coles` estima `rho` con la verosimilitud estándar (tau una vez).
Pero `DixonColesModel.predict`, `_fit_dc_with_residual` (backtest) y la
predicción en vivo (`predict_per_league.py`) entregan la matriz **ya
corregida** con tau y además `rho`, y `derive_lines_from_matrix` vuelve a
aplicar tau. Todas las probabilidades de goles/1X2 de las 11 ligas
Dixon-Coles (8, 72, 82, 301, 384, 462, 564, 636, 648, 672, 743) usan tau dos
veces: suben los 0-0 y 1-1, y con ellos los empates.

## Medición

`python -m scripts.experiment_dc_tau`: 19.749 partidos, predicciones sin
leakage (W1/W2/W3, las mismas de Handicap Asiático), 5 temporadas.

| | tau ×0 | tau ×1 (libro) | tau ×2 (producción) |
|---|---:|---:|---:|
| Log-loss 1X2 | 1.0146 | **1.0141** | 1.0146 |
| Log-loss O/U 2.5 | 0.6828 | 0.6828 | 0.6829 |
| Log-loss BTTS | 0.6933 | 0.6927 | **0.6922** |
| Empates predichos (real 0.263) | 0.247 | **0.259** | 0.271 |
| ROI 1X2 EV>0 | — | −13.07% | −11.94% |

Bootstrap pareado por partido (×1 − ×2): 1X2 −0.00051 [−0.00095, −0.00006]
(×1 mejor); BTTS +0.00042 [+0.00025, +0.00059] (×2 mejor); Brier de empate
−0.00018 [−0.00036, 0.00000]. Son diferencias detectables pero del orden
de 0.05% y en direcciones opuestas.

Por liga cambia cuál acierta mejor la tasa de empates: ×2 en 636, 72 y 384
(ligas con muchos empates), ×1 en 82, 672 y 743. Nada sistemático.

## Decisión

No se toca. Corregirlo no mejora nada de forma material. Además hoy no
afecta ningún pick: el único consumidor de las probabilidades de goles en
`generate_picks_per_league.py` es 1X2, apagado con `DISABLE_1X2 = True`.
Dejé un comentario en `models/score_lines.derive_lines_from_matrix` para que
no se "arregle" sin medir.

Si en algún momento se re-entrena Dixon-Coles o se reactiva un mercado de
goles, lo coherente sería elegir una convención y re-estimar `rho` con ella.
