# ¿Cuánto cambia el ROI según dónde se apuesta?

Fecha: 2026-10-30. Estado: **medido, sin cambios en producción.**

`python -m scripts.analyze_best_odds`. Las 6 reglas de Corners Under por
línea en producción (Uruguay, Perú, Noruega, China, Serie A, Serie B Brasil)
sobre los backtests con re-entreno anual 2021-22 .. 2025-26. En cada
escenario el pick se elige con EV>0 contra la cuota de ese escenario y se
liquida a esa cuota.

| Escenario | Picks | ROI | IC95% | 21-22 | 22-23 | 23-24 | 24-25 | 25-26 |
|---|---:|---:|---|---:|---:|---:|---:|---:|
| Cuota promedio (lo que asumen los backtests) | 2495 | +5.48% | [+0.7, +10.7] | +7.5 | +7.2 | +8.0 | +2.3 | +0.6 |
| **Mejor cuota** (descartando >10% sobre la mediana) | 3337 | **+8.57%** | [+4.2, +13.0] | +8.6 | +11.1 | +12.5 | +5.6 | +3.7 |
| Mejor cuota sin filtro | 3536 | +9.87% | [+5.5, +14.3] | +9.0 | +12.3 | +13.4 | +7.3 | +6.6 |
| Solo 1xbet (casa 35) | 2935 | +7.84% | [+3.5, +12.7] | +6.1 | +11.0 | +10.2 | +6.2 | +5.2 |
| Solo Unibet (23) | 2296 | +6.72% | [+1.5, +12.0] | +5.7 | +9.4 | +16.6 | +2.9 | −2.3 |
| Solo Betway (39) | 1424 | +5.99% | [+0.8, +11.1] | +10.1 | +11.2 | +4.7 | +0.7 | (21) |
| **Solo Pinnacle (20)** | 1506 | +5.20% | [+0.6, +9.9] | +6.5 | +10.3 | +1.0 | +4.4 | +3.9 |
| Solo 888Sport (5) | 1106 | +7.45% | [−0.4, +15.6] | +4.7 | +10.3 | +7.6 | — | — |
| Solo Marathonbet (16) | 1487 | +5.07% | [−1.4, +11.5] | — | +10.5 | +8.4 | +2.9 | −3.7 |
| Solo bwin (28) | 354 | −5.08% | [−14.0, +4.4] | +1.7 | +5.3 | −7.5 | −13.8 | (18) |

La mejor cuota supera al promedio en +3.7% (mediana). La que más veces da la
mejor cuota es 1xbet (1170 picks), seguida de Unibet (609) y Pinnacle (485).

## Lectura

- **Comparar casas sube el ROI de +5.5% a +8.6%** y vuelve positiva con
  margen la temporada más reciente (+0.6% → +3.7%).
- **Una sola casa bien elegida ya alcanza:** 1xbet sola da +7.8%, positiva
  en las 5 temporadas. Cubre casi todas las líneas (8113 de 8142).
- **Pinnacle es la señal más fuerte de que la ventaja es real.** Es la casa
  más "afilada" del mundo, la que menos se equivoca. Ganarle a sus cuotas en
  las 5 temporadas (+5.2%, IC sobre cero) es la prueba estándar de que el
  modelo sabe algo.
- bwin es la única claramente mala para estas reglas.

## Cuidados

- Las casas se capturan en momentos distintos (`latest_bookmaker_update`),
  así que "mejor cuota" puede mezclar horarios que en la práctica no
  conviven. El escenario de casa única no tiene ese problema.
- Las casas "blandas" (1xbet, Unibet, Betway) suelen limitar a quien gana
  seguido; Pinnacle no. Hay que verificar qué casas operan legalmente en el
  país de quien apuesta.
- Las reglas se eligieron con datos que se solapan con estas temporadas;
  solo 2025-26 es fuera de muestra (con 1xbet: +5.2%; con Pinnacle: +3.9%).
