# Cards por línea específica — Bundesliga (82) y Eredivisie (72)

Fecha: 2026-10-30. Estado: **RECHAZADO, sin cambio en producción.**

## Pregunta

En otro entorno se reportó que "Cards Under, línea 3.5" era positivo en las 2
ventanas disponibles en ambas ligas, y se aplicó
`cards_lines_allowed: {3.5}` a `LEAGUE_SELECTION_OVERRIDES[82]` y `[72]`.
Acá se revalidó con los backtests ya guardados (sin re-entrenar), partiendo
la ventana 2023-25 en sus dos años.

## Datos (picks EV>0 de `scripts/backtest_historical_roi_v1.py`, sin shrinkage)

Ventanas anuales disjuntas (rango de fechas verificado contra `fixtures`):

| Liga | 2023-24 | 2024-25 | 2025-26 |
|---|---:|---:|---:|
| 82 Under 3.5 | +8.52% (n=71) | **−16.13% (n=35)** | +21.04% (n=19) |
| 72 Under 3.5 | +3.06% (n=6) | **−7.36% (n=37)** | +28.55% (n=20) |

Archivos: `cross29_w1_2023-10-24` (2023-24), `cards_check_sub2_2024-10-24`
(82, 2024-25), `cross21_w2_2024-10-24` (72, 2024-25), `cross13_w3_2025-10-24`
(2025-26).

Vista de 2 ventanas (la que hacía parecer positivo el hallazgo): 2023-25
pooled +6.13% (82, n=108) / +5.02% (72, n=44), y 2025-26 positivo. El
positivo de 2023-25 viene entero de 2023-24; 2024-25 es negativo en ambas.

Pooled de las 3 ventanas, bootstrap por partido (10.000 remuestreos):

- 82: +3.52%, n=125, IC95% [−17.05%, +24.04%]
- 72: +5.03%, n=63, IC95% [−17.51%, +28.18%]

## Decisión

No pasa la regla de oro (negativo en 1 de 3 ventanas disjuntas en ambas
ligas; IC95% muy por encima y por debajo de cero, n chico). Se agregó el
mecanismo `cards_lines_allowed` a `scripts/generate_picks_per_league.py`
(mismo patrón que `corners_lines_allowed`) pero **ninguna liga lo usa**.
`tests/test_generate_picks_cards_lines.py` fija que 82/72 no lo tengan.

Herramienta para repetir esto en otra liga:
`python -m scripts.analyze_cards_lines_by_league --league-id <id> [--files ...]`.

Re-chequear cuando haya una temporada 2026-27 completa con cuotas de Cards.
