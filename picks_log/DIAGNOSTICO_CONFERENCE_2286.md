# Diagnóstico Conference League (2286) — calidad predictiva

## Actualizacion (2026-11-05) — equipos sin historia en la competicion

**Veredicto: NO VALIDADO, CON SENAL.** Modelo sin cambios. `elo`, la variante elegida en DEV, baja mucho el log-loss 1X2 en las 3 ventanas, pero empeora el ECE 1X2 en 2023-24 por encima de la tolerancia.

### Que se midio
`TeamMeanPoisson` 540/8, el goles real de `scripts/predict_european_competition.py`, contra 4 variantes con k=8 fijo: encoger al promedio (`encoge`), historia en las tres competiciones UEFA (`uefa`), historia en todas las competiciones (`todas`) y encoger hacia un prior de Elo unico (`elo`). Datos hasta el 5-nov-2026 (incluye los 1,076 partidos recargados y los 55 europeos). La base reproduce el modelo real partido por partido en la muestra. Criterio fijado antes de mirar, en el docstring del script: DEV elige una; cada ventana de prueba debe bajar log-loss 1X2 en todos y en los partidos sin historia, con ECE 1X2 <= actual+0.005 y log-loss de totales y BTTS <= actual+0.001; IC95 del delta acumulado sin cero.

### Tabla por ventana (ronda limpia, `elo`)
| Ventana | n | sin historia | LL 1X2 | ECE 1X2 | LL totales | LL BTTS | LL 1X2 sin historia |
|---|---:|---:|---|---|---|---|---|
| 2023-07..2024-07 | 417 | 387 | 1.0356 a 0.9591 | 0.0281 a 0.0514 | 0.6179 a 0.6125 | 0.6946 a 0.6927 | 1.0430 a 0.9631 |
| 2024-07..2025-07 | 407 | 338 | 1.0350 a 1.0025 | 0.0580 a 0.0581 | 0.6222 a 0.6206 | 0.7055 a 0.6999 | 1.0331 a 0.9954 |
| 2025-07..2026-11 | 703 | 619 | 1.0475 a 0.9909 | 0.0331 a 0.0348 | 0.6233 a 0.6179 | 0.7001 a 0.6962 | 1.0495 a 0.9871 |

### Criterio aplicado
Falla b en 2023-24: ECE +0.0233 contra tolerancia 0.005. El resto se cumple. Delta 1X2 acumulado -0.05559, IC95 [-0.06985, -0.04166]. Una ronda limpia, 4 variantes. Ventanas anuales por la poca historia, todas bajo n=500 salvo la ultima.

### Como leer el resultado
El corte duro afecta a casi todo: 619 de 703 partidos en la ultima ventana. El fallo es de una sola ventana, sin causa comprobada. El local sigue subestimado (44% contra 48-50% observado).

### Decision
Sin cambios en el modelo. Aplicar `elo` seria una excepcion que decide el usuario; la evidencia limpia siguiente son partidos futuros de 2026/27.

Reproduccion: [script](../scripts/experiment_uefa_equipos_sin_historial.py).

## Actualización (2026-11-02) — evaluación offline

Evaluación solo de calidad predictiva, conforme a la opción elegida. No se
estima ROI, no se generan picks y no se activa el registro de producción.

### Datos y decisiones estructurales

- Se incluyeron las cinco temporadas completas 2021/22–2025/26 y se excluyó
  2026/27 por estar en curso. Hay 2,070 partidos con goles, 1,921 targets
  válidos de Corners y 1,790 targets de Cards con split por equipo.
- Las temporadas 2021/22–2023/24 preceden a la fase liga; 2024/25 y 2025/26
  usan el nuevo formato. Se conservaron las cinco temporadas, con estratos
  separados. Solo hay dos temporadas completas de fase liga.
- Los features de forma y Elo usan historial de los clubes por `team_id` en
  ligas domésticas y otras competiciones. La mediana es 62.5 partidos
  previos fuera de Conference y el 87.6% de apariciones tiene al menos cinco.
  El bucket julio–junio alinea temporadas de ligas distintas al construir la
  forma.
- `own_league_position` se omitió porque no existe una tabla doméstica en la
  fila de competición; trailing-reaction tampoco forma parte del baseline.
- Las vueltas se dejan sin ajuste por marcador agregado y se reportan aparte.
  Sedes neutrales no entran en el fit de Dixon–Coles y reciben ventaja local
  cero al predecir.
- Hay cero fixtures con filas reales de `odds` para 1X2/corners/cards
  (`market_id` 1/67/255). Los 2,346 flags `has_odds` son solo flags de API;
  no permiten calcular ROI.

### Goles — tres ventanas de test disjuntas

Log-loss pooled de medias de equipo frente a Dixon–Coles; menor es mejor.
`Totales+BTTS` promedia las líneas del harness.

| Ventana de test | n | 1X2: pooled / DC | Totales+BTTS: pooled / DC |
|---|---:|---:|---:|
| 2022-10-06–2023-12-14 | 481 | 1.0410 / 1.2504 | 0.5010 / 0.8150 |
| 2024-02-15–2025-03-06 | 431 | 1.0425 / 1.3593 | 0.5146 / 0.6905 |
| 2025-03-13–2026-05-27 | 430 | 1.0306 / 1.2918 | 0.4959 / 0.6533 |

Dixon–Coles pierde en 3/3 ventanas frente al baseline pooled. No es un
baseline viable para esta competición con la implementación probada.

### Corners y Cards — log-loss por línea/lado

Se compara LightGBM-NB con una NB de media simple del train. El promedio
incluye Over/Under de las líneas totales y por equipo; delta negativo
favorece al modelo. Es una métrica predictiva, no ROI.

| Mercado / ventana | Test | n | LightGBM-NB | Media train | Delta |
|---|---|---:|---:|---:|---:|
| Corners W1 | 2022-10-06–2023-12-14 | 454 | 0.5886 | 0.5804 | +0.0081 |
| Corners W2 | 2024-02-15–2025-03-06 | 396 | 0.5926 | 0.5877 | +0.0048 |
| Corners W3 | 2025-03-13–2026-05-27 | 397 | 0.5485 | 0.5683 | -0.0198 |
| Cards W1 | 2022-10-06–2023-12-14 | 454 | 0.5029 | 0.5080 | -0.0051 |
| Cards W2 | 2024-02-15–2025-03-06 | 265 | 0.5517 | 0.5543 | -0.0026 |
| Cards W3 | 2025-03-13–2026-05-27 | 397 | 0.5121 | 0.5111 | +0.0010 |

Corners empeora en W1/W2 y mejora en W3; solo el grupo away 2.5 tiene menor
log-loss en todas las ventanas, sin que eso implique edge económico. Cards
mejora el promedio en W1/W2 y se invierte por poco en W3. Aunque home 0.5,
home 2.5, home 3.5 y away 2.5 mejoran en las tres ventanas, la métrica
agregada del mercado no se mantiene positiva.

Separación del cambio de formato (predicciones out-of-sample acumuladas;
log-loss medio de líneas y lados, menor es mejor):

| Mercado | Formato | n | LightGBM-NB | Media train | Delta |
|---|---|---:|---:|---:|---:|
| Corners | pre-2024/25 | 492 | 0.5902 | 0.5815 | +0.0087 |
| Corners | Swiss 2024/25+ | 755 | 0.5686 | 0.5772 | -0.0086 |
| Cards | pre-2024/25 | 492 | 0.5054 | 0.5078 | -0.0023 |
| Cards | Swiss 2024/25+ | 624 | 0.5275 | 0.5298 | -0.0023 |

Los resultados cambian por formato para Corners y muestran mejora muy
pequeña frente a la media en Cards. Solo hay dos temporadas completas bajo
fase liga; la muestra no basta para concluir que el modelo absorbe el cambio
ni para excluir el historial viejo como regla.

### Decisión

- **Goles:** no hay baseline Dixon–Coles de calidad suficiente; el baseline
  pooled de medias de equipo rinde mejor en las tres ventanas.
- **Corners:** calidad predictiva global inconsistente. No se selecciona una
  línea para producción por su log-loss.
- **Cards:** mejora agregada en 2/3 ventanas, con inversión en W3; no se
  valida un baseline completo estable.
- **Producción:** no activar ninguno de los mercados. Aun las mejoras
  predictivas por línea carecen de validación ROI y las cuotas reales no
  están en la base.
- **Formato:** no se excluyeron temporadas anteriores al 2024/25; se dejan
  como historial de investigación y se reportan en estratos. La calidad no
  es uniforme para Corners entre eras, y Cards no demuestra un margen
  estable suficiente para producción.

Reproducción: [evaluate_european_competitions_quality.py](../scripts/evaluate_european_competitions_quality.py).
Resultados completos: [UEFA_CALIDAD_PREDICTIVA_2026-11-02.json](UEFA_CALIDAD_PREDICTIVA_2026-11-02.json).
