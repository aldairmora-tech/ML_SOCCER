# Top 5 de Europa a precio de 1xbet

Fecha: 2026-10-30. Pedido: "al menos pocas ganancias en las top 5 ligas de
Europa". Estado: **sin reglas nuevas validadas. Sin cambios en producción.**

## Método

- Re-entreno anual para 564, 8, 82, 384 y 301
  (`scripts/experiment_la_liga_annual_refit.py --league-id <id> --run`),
  temporadas 2021-22 .. 2025-26. Ligue 1 también 2018-19 .. 2020-21.
- `python -m scripts.scan_bookmaker_rules --league-ids ...`: cada mercado ×
  lado (× línea) con EV>0 contra la cuota de **1xbet** y liquidado a esa
  cuota (≥3 casas cotizando). Candidato = positivo en todas las temporadas con
  n≥20 (al menos 4) e IC95% > 0, y se controla con Pinnacle y el promedio.
- Control: Perú Under 8.5 (+18.8%, IC [+4.5, +33.9]) y Noruega Under 7.5
  (+28.6%, IC [+1.9, +55.6]) pasan como candidatos a precio de 1xbet; con
  la cuota promedio el IC de ambos cruzaba cero.

## Resultado

| Liga | Lo mejor | Veredicto |
|---|---|---|
| La Liga 564 | Corners Under 13.5 +1.3% (falla 2024-25) | nada |
| Premier 8 | Corners Under 6.5 +19.6% (falla 2023-24); con cuota promedio −5.2% | depende de una casa, no |
| Bundesliga 82 | nada cercano | nada |
| Serie A 384 | Corners Under en casi todas las líneas positivo 2021-25 (U7.5 +12.2% IC [+1.1, +23.1], falla 2023-24); 2025-26 negativo en la mayoría | patrón amplio pero se apaga en 2025-26; la regla actual U10.5 sigue |
| Ligue 1 301 | 1X2 local: con 4 temporadas +9.7% (1xbet) / +9.4% (Pinnacle) | con 8 temporadas: 1xbet +6.4% (2/8 negativas), Pinnacle +1.9% (4/8), promedio −3.2%. No |

El empate en 1X2 pierde en todas las ligas y temporadas (Ligue 1: −24% a
−32%), consistente con todo el proyecto.

## Arreglos de datos hechos

1. `backtest_historical_roi_v1.load_1x2_odds(_batch)`: ahora lee también
   las etiquetas "1"/"X"/"2" (SportMonks las usó hasta ~2022). Antes todo
   backtest de 1X2 perdía 2017-2022.
2. **Marathonbet (casa 16) tiene cuotas 1X2 corruptas entre 2021-08 y
   2022-04**: apostar al favorito con ella da +6% a +26% por mes, mientras
   las otras ~45 casas dan −3% a −10%. Es el origen de las cuotas 1X2
   "anómalas" de 2021-22. Se excluye en ese período (backtest y
   `scan_bookmaker_rules.py`).
3. `experiment_la_liga_annual_refit.py` acepta temporadas 2018-19 .. 2020-21.

## Conclusión

En las top 5 no apareció ninguna regla nueva que aguante todas las
temporadas, ni siquiera con la cuota de 1xbet. Lo único sostenido en ligas
grandes sigue siendo la regla de Serie A Corners Under 10.5, ya en
producción, que hay que vigilar porque 2025-26 viene negativo. Las ventajas
reales del proyecto siguen en ligas chicas (Perú, Noruega).
