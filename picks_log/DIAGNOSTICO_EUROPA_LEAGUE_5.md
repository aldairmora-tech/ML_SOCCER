# Diagnóstico Europa League (5) — calidad predictiva

## Actualizacion (2026-11-05) — equipos sin historia en la competicion

**Veredicto: NO VALIDADO, CON SENAL.** Modelo sin cambios. `encoge`, la variante elegida en DEV, mejora el log-loss 1X2 en las 3 ventanas, pero falla por 0.00001 la tolerancia de totales en 2017-21.

### Que se midio
`TeamMeanPoisson` 540/8, el goles real de `scripts/predict_european_competition.py`, contra 4 variantes con k=8 fijo: encoger al promedio (`encoge`), historia en las tres competiciones UEFA (`uefa`), historia en todas las competiciones (`todas`) y encoger hacia un prior de Elo unico (`elo`). Datos hasta el 5-nov-2026 (incluye los 1,076 partidos recargados y los 55 europeos). La base reproduce el modelo real partido por partido en la muestra. Criterio fijado antes de mirar, en el docstring del script: DEV elige una; cada ventana de prueba debe bajar log-loss 1X2 en todos y en los partidos sin historia, con ECE 1X2 <= actual+0.005 y log-loss de totales y BTTS <= actual+0.001; IC95 del delta acumulado sin cero.

### Tabla por ventana (ronda limpia, `encoge`)
| Ventana | n | sin historia | LL 1X2 | ECE 1X2 | LL totales | LL BTTS | LL 1X2 sin historia |
|---|---:|---:|---|---|---|---|---|
| 2017-07..2021-07 | 1,813 | 1,326 | 1.0561 a 1.0355 | 0.0414 a 0.0406 | 0.6198 a 0.6208 | 0.6958 a 0.6966 | 1.0612 a 1.0389 |
| 2021-07..2024-07 | 525 | 353 | 1.0512 a 1.0412 | 0.0434 a 0.0455 | 0.6216 a 0.6165 | 0.6966 a 0.6942 | 1.0686 a 1.0611 |
| 2024-07..2026-11 | 675 | 469 | 1.0409 a 1.0335 | 0.0467 a 0.0425 | 0.6287 a 0.6258 | 0.7024 a 0.7002 | 1.0414 a 1.0344 |

### Criterio aplicado
Falla c en 2017-21: totales +0.00101 contra tolerancia 0.001. El resto se cumple. Delta 1X2 acumulado -0.01577, IC95 [-0.02042, -0.01125]. Una ronda limpia, 4 variantes.

### Como leer el resultado
El corte duro afecta a la mayoria: 1,326 de 1,813 partidos en 2017-21. En DEV, `elo` tuvo el mejor log-loss (1.0135 contra 1.0687), pero quedo fuera por ECE +0.00504 contra tolerancia 0.005. Mirada despues de ver resultados, NO es prueba limpia: `elo` da LL 0.9887, 0.9978 y 0.9745, delta -0.0647, IC95 [-0.07427, -0.05514], con ECE 0.0337, 0.0490 y 0.0575; empeora la calibracion en las dos ventanas recientes (+0.0056 y +0.0108). El local sigue subestimado con cualquier variante (42-43% contra 47-48% observado).

### Decision
Sin cambios en el modelo. Aplicar `encoge` o `elo` seria una excepcion que decide el usuario; la evidencia limpia siguiente son partidos futuros de 2026/27.

Reproduccion: [script](../scripts/experiment_uefa_equipos_sin_historial.py).

## Actualización (2026-11-02) — evaluación offline

Esta fase mide solo calidad predictiva. No evalúa ROI, no genera picks y no
habilita mercados en producción.

### Datos y decisiones estructurales

- Temporadas completas: 2000/01–2025/26; 2026/27 está incompleta y se
  excluyó. Hay 9,634 partidos con goles, 3,648 targets válidos de Corners y
  6,858 targets de Cards con split local/visitante.
- En 2024/25 la Europa League pasó de grupos a fase liga. Se conservaron las
  temporadas antiguas como historial y se reportan por separado los tests
  pre-Swiss y 2024/25+; solo hay dos temporadas completas bajo el formato
  nuevo.
- Forma y Elo aprovechan los partidos previos de los equipos en otras
  competiciones (`team_id`): mediana de 21 partidos fuera de Europa League y
  66.2% de las apariciones con cinco o más. Las temporadas de forma/contexto
  se alinean a julio–junio para no reiniciar historial al alternar
  competiciones.
- Se quitó `own_league_position`, que no tiene significado para la tabla de
  la competición UEFA, y se dejó fuera trailing-reaction.
- La vuelta no usa el marcador agregado; se desglosa como estrato. Los
  partidos neutrales no entran al ajuste de Dixon–Coles y se predicen con
  ventaja local cero.
- `odds` contiene cero fixtures de Europa League para los mercados 1/67/255.
  Los 2,999 flags `has_odds` no acreditan cuotas reales; no es posible medir
  ROI.

### Goles — tres ventanas de test disjuntas

Log-loss del baseline pooled de medias de equipo frente a Dixon–Coles. Menor
es mejor; `Totales+BTTS` promedia las líneas evaluadas.

| Ventana de test | n | 1X2: pooled / DC | Totales+BTTS: pooled / DC |
|---|---:|---:|---:|
| 2007-02-14–2013-05-15 | 2,693 | 1.0672 / 1.2126 | 0.4988 / 0.5968 |
| 2013-07-02–2019-11-28 | 3,331 | 1.0644 / 1.1501 | 0.4940 / 0.5629 |
| 2019-12-12–2026-05-20 | 1,502 | 1.0524 / 1.1382 | 0.5006 / 0.5910 |

Dixon–Coles queda por detrás del baseline pooled en las tres ventanas para
1X2 y totales; no se valida como baseline.

### Corners y Cards — log-loss por línea/lado

LightGBM-NB base se compara con una NB de media simple del train. La métrica
promedia Over/Under en todas las líneas totales y por equipo; delta negativo
favorece LightGBM-NB. Es calidad probabilística, no retorno económico.

| Mercado / ventana | Test | n | LightGBM-NB | Media train | Delta |
|---|---|---:|---:|---:|---:|
| Corners W1 | 2014-04-03–2018-04-12 | 1,172 | 0.6810 | 0.5790 | +0.1020 |
| Corners W2 | 2018-04-26–2022-04-28 | 1,489 | 0.5765 | 0.5841 | -0.0077 |
| Corners W3 | 2022-05-05–2026-05-20 | 849 | 0.5576 | 0.5709 | -0.0133 |
| Cards W1 | 2012-08-02–2017-02-23 | 2,152 | 0.5032 | 0.5107 | -0.0075 |
| Cards W2 | 2017-03-09–2021-09-30 | 1,854 | 0.5033 | 0.5163 | -0.0130 |
| Cards W3 | 2021-10-19–2026-05-20 | 947 | 0.5141 | 0.5232 | -0.0091 |

Corners empeora fuertemente en W1 y mejora en W2/W3; ninguna línea/lado
vence al baseline en las tres ventanas. Cards mejora el promedio 3/3. En
Card lines, las mejoras 3/3 abarcan total 2.5–6.5; home 0.5–3.5; away
0.5–4.5. Estas son métricas de log-loss, no lados seleccionados para apostar.

Separación del cambio de formato (predicciones out-of-sample acumuladas;
log-loss medio de líneas y lados, menor es mejor):

| Mercado | Formato | n | LightGBM-NB | Media train | Delta |
|---|---|---:|---:|---:|---:|
| Corners | pre-2024/25 | 2,999 | 0.6147 | 0.5801 | +0.0346 |
| Corners | Swiss 2024/25+ | 511 | 0.5606 | 0.5738 | -0.0132 |
| Cards | pre-2024/25 | 4,444 | 0.5044 | 0.5147 | -0.0104 |
| Cards | Swiss 2024/25+ | 509 | 0.5139 | 0.5192 | -0.0053 |

El comportamiento de Corners no se transfiere bien entre periodos: el
modelo pierde calidad en el agregado pre-Swiss y mejora en la muestra
post-Swiss. Cards mantiene mejora contra la media train en ambos periodos.
El Dixon–Coles, dentro del último test, queda con 1X2/`Totales+BTTS` de
1.131/0.607 pre-Swiss y 1.151/0.563 post-Swiss; sigue superado por el
baseline pooled en los tres tests generales. Hay solo dos temporadas
completas del nuevo formato.

### Decisión

- **Goles:** Dixon–Coles no supera al baseline pooled en ninguna ventana.
- **Corners:** patrón mixto; no hay una línea/lado con mejora predictiva
  consistente en las tres ventanas.
- **Cards:** LightGBM-NB base supera la media train en las tres ventanas y
  tiene grupos de líneas con mejora de log-loss consistente.
- **Producción:** no registrar ni habilitar picks todavía. La mejora de
  predicción de Cards necesita backtest con cuotas reales para decidir si
  produce ROI positivo. La tabla `odds` no contiene esas cuotas.
- **Formato:** no se excluyeron temporadas antiguas en esta evaluación, pero
  tampoco se puede afirmar que el modelo de Corners absorba el cambio: el
  log-loss cambia de signo entre los periodos. Cards sí conserva mejora
  predictiva en ambos. Mantener el corte de formato en la próxima validación
  de ROI; no aceptar un edge combinado mientras falten cuotas.

Reproducción: [evaluate_european_competitions_quality.py](../scripts/evaluate_european_competitions_quality.py).
Resultados completos: [UEFA_CALIDAD_PREDICTIVA_2026-11-02.json](UEFA_CALIDAD_PREDICTIVA_2026-11-02.json).
