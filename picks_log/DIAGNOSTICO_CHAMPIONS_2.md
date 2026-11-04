# Diagnóstico Champions League (2) — calidad predictiva

## Actualización (2026-11-02) — evaluación offline

Esta fase se limita a calidad predictiva, según la decisión del usuario. No
estima ROI, no genera candidatos a pick y no activa mercados en producción.

### Datos y decisiones estructurales

- Temporadas completas: 2000/01–2025/26; se excluyó 2026/27 por estar en
  curso. Hay 5,704 partidos con goles, 2,622 targets válidos de Corners y
  4,458 targets de Cards con split local/visitante.
- La Champions cambió a fase liga en 2024/25. Se conservaron temporadas
  anteriores para entrenar; los resultados se separan en fase pre-Swiss y
  2024/25+ (solo dos temporadas completas nuevas disponibles).
- El rating Elo y la forma incorporan partidos previos de otras
  competiciones por `team_id`. En la muestra, la mediana es 70 partidos
  previos fuera de Champions y el 84.5% de las apariciones tiene al menos
  cinco. Para forma/contexto, las claves de temporada se alinean a julio–junio
  para que los IDs de temporada propios de cada torneo no reinicien el equipo
  cuando alterna liga doméstica y UEFA.
- `own_league_position` se eliminó de Corners/Cards: la posición en grupos o
  fase liga no representa la tabla doméstica del equipo. El baseline no usa
  trailing-reaction.
- Las vueltas se predicen sin marcador agregado previo; se reportan aparte.
  Las sedes neutrales se excluyen del ajuste de fuerzas de Dixon–Coles y se
  predicen con ventaja local cero. La bandera real `neutral_venue` cubre
  también partidos distintos de las finales.
- La tabla `odds` no tiene filas para Champions en 1X2/corners/cards
  (`market_id` 1/67/255: 0 partidos). Los 2,134 flags `has_odds` no son
  cuotas verificadas. Por eso no se puede inferir rentabilidad.

### Goles — tres ventanas de test disjuntas

Log-loss para el baseline pooled de medias de equipo y Dixon–Coles, en ese
orden. En ambos pares, menor es mejor. `Totales+BTTS` promedia las líneas
evaluadas por el harness.

| Ventana de test | n | 1X2: pooled / DC | Totales+BTTS: pooled / DC |
|---|---:|---:|---:|
| 2007-02-20–2013-05-25 | 1,307 | 1.0520 / 1.1532 | 0.4945 / 0.5743 |
| 2013-07-02–2019-11-27 | 1,468 | 1.0583 / 1.1152 | 0.5011 / 0.5545 |
| 2019-12-10–2026-05-30 | 1,421 | 1.0422 / 1.1187 | 0.5179 / 0.5636 |

Dixon–Coles pierde contra el baseline pooled en las tres ventanas y en ambas
familias de métricas; no queda validado como baseline de producción.

### Corners y Cards — log-loss por línea/lado

Cada celda compara LightGBM-NB base con una NB de media simple ajustada solo
con el train de esa ventana. La métrica promedia probabilidades Over/Under de
todas las líneas totales y por equipo; delta negativo favorece al modelo.
Over y Under comparten log-loss por complementariedad. Esto mide calidad de
probabilidades, no ROI.

| Mercado / ventana | Test | n | LightGBM-NB | Media train | Delta |
|---|---|---:|---:|---:|---:|
| Corners W1 | No evaluable | — | — | — | — |
| Corners W2 | 2016-07-19–2021-05-29 | 978 | 0.5822 | 0.5886 | -0.0064 |
| Corners W3 | 2021-06-22–2026-05-06 | 1,158 | 0.5640 | 0.5808 | -0.0168 |
| Cards W1 | 2010-09-28–2015-12-08 | 1,126 | 0.5101 | 0.5208 | -0.0106 |
| Cards W2 | 2015-12-09–2021-02-17 | 1,024 | 0.5028 | 0.5113 | -0.0085 |
| Cards W3 | 2021-02-23–2026-05-06 | 1,172 | 0.5072 | 0.5218 | -0.0147 |

El primer corte de Corners solo tenía 11 partidos con target hasta 2011-08-23
(22 filas de equipo, menos del mínimo de 200); las dos ventanas válidas son
disjuntas. Frente a la media train, las líneas por equipo mejoran en ambas
ventanas (12/12 grupos home/away); ninguna línea total mejora en las dos.
Cards mejora el promedio en 3/3 ventanas. También reduce log-loss en las tres
ventanas para las líneas totales 1.5, 3.5, 4.5 y 5.5; home 0.5, 1.5, 2.5 y
4.5; away 1.5, 2.5, 3.5 y 4.5.

Separación del cambio de formato (predicciones out-of-sample acumuladas; la
métrica promedia las líneas y lados; menor es mejor):

| Mercado | Formato | n | LightGBM-NB | Media train | Delta |
|---|---|---:|---:|---:|---:|
| Corners | pre-2024/25 | 1,596 | 0.5757 | 0.5852 | -0.0094 |
| Corners | Swiss 2024/25+ | 540 | 0.5623 | 0.5821 | -0.0199 |
| Cards | pre-2024/25 | 2,792 | 0.5063 | 0.5175 | -0.0112 |
| Cards | Swiss 2024/25+ | 530 | 0.5096 | 0.5222 | -0.0126 |

En este corte de calidad ambos mercados mantienen ventaja frente a la media
simple en los dos formatos. Goles DC, en el último test, sube de 1.096 a
1.153 en log-loss 1X2 y de 0.547 a 0.589 en `Totales+BTTS` entre pre-Swiss y
Swiss. Solo hay dos temporadas completas post-cambio; no alcanza para
validar un edge ni para una exclusión definitiva de temporadas viejas.

### Decisión

- **Goles:** Dixon–Coles no supera el baseline pooled en ninguna ventana.
- **Corners:** la mejora de calidad aparece en dos ventanas y en líneas por
  equipo, pero la primera ventana no es evaluable y no hay mejora estable en
  líneas totales.
- **Cards:** LightGBM-NB base sí mejora el baseline predictivo en las tres
  ventanas.
- **Producción:** no registrar ni habilitar mercados todavía. Sin cuotas
  verificadas no hay resultado de ROI ni selección de lado/línea. Las señales
  de log-loss anteriores no son evidencia de edge de apuestas.
- **Formato:** no se excluyeron temporadas antiguas para esta evaluación.
  Corners/Cards muestran mejora predictiva en ambos periodos, pero no hay
  backtest de precios que permita decidir si conservar esa historia ayuda al
  ROI. Goles DC no se aprueba en ninguno de los dos periodos.

Reproducción: [evaluate_european_competitions_quality.py](../scripts/evaluate_european_competitions_quality.py).
Resultados completos: [UEFA_CALIDAD_PREDICTIVA_2026-11-02.json](UEFA_CALIDAD_PREDICTIVA_2026-11-02.json).
