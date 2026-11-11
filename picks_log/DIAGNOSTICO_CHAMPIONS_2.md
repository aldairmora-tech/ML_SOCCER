# Diagnóstico Champions League (2) — calidad predictiva

## Actualización (2026-11-04) — sesgo contra el local en goles

**Veredicto: no validado. El modelo no se cambia.** El sesgo existe, pero la
corrección no pasa el criterio fijado de antemano: empeora el ECE 1X2 en
2016-21, y eso le ocurre a las 20 variantes probadas. No hay rama ni cambios en
`models/baselines.py` ni en `predict_european_competition.py`.

### Qué se midió

Walk-forward sobre `TeamMeanPoisson` 540/8, con 5,857 partidos cargados hasta
el 3 de noviembre. Cada predicción usa solo partidos anteriores y los partidos
con la misma hora no se ven entre sí. Los multiplicadores se aprenden como
goles reales / goles base del pasado.

La ventana DEV 2007-16 elige la variante. Se acepta solo si en las tres
ventanas de prueba baja el log-loss 1X2 y el ECE 1X2, no empeora el log-loss de
totales (1.5, 2.5, 3.5) ni el de ambos marcan en más de 0.001, y el IC95 del
bootstrap pareado del delta 1X2 acumulado excluye el cero.

El sesgo de partida se reproduce: con ambos equipos sobre la muestra mínima
desde 2021, local 38.1% predicho frente a 48.8% observado (n=563).

### Tabla por ventana

Cada celda va de actual a variante. Menor es mejor, salvo en la última columna.
Las variantes aplican estos multiplicadores:

- **Ronda 1, `mult_pooled_exp`:** elegida en DEV; aplica el multiplicador a
  todas las sedes.
- **Ronda 2, `r2_grupos_estr_exp`:** elegida en DEV entre las que tratan aparte
  las sedes neutrales. Multiplicadores por bandera y por muestra.
- **Ronda 3, `r3_ambos_exp`:** una sola variante, sin selección. Solo corrige
  con ambos equipos sobre la muestra mínima y sede no neutral.

| Ventana | n | Variante | Log-loss 1X2 | ECE 1X2 | Log-loss totales | ECE totales | Log-loss BTTS | ECE BTTS | Local pred. / obs. (%) |
|---|---:|---|---:|---:|---:|---:|---:|---:|---:|
| 2016-21 | 1,037 | Ronda 1 | 1.0348→1.0377 | 0.0252→0.0489 | 0.5969→0.5964 | 0.0298→0.0328 | 0.6977→0.6950 | 0.0539→0.0442 | 42.0→49.3 / 44.0 |
| 2016-21 | 1,037 | Ronda 2 | 1.0348→1.0327 | 0.0252→0.0388 | 0.5969→0.5964 | 0.0298→0.0329 | 0.6977→0.6961 | 0.0539→0.0418 | 42.0→48.0 / 44.0 |
| 2016-21 | 1,037 | Ronda 3 | 1.0348→1.0321 | 0.0252→0.0366 | 0.5969→0.5966 | 0.0298→0.0326 | 0.6977→0.6966 | 0.0539→0.0497 | 42.0→46.7 / 44.0 |
| 2021-24 | 643 | Ronda 1 | 1.0253→1.0182 | 0.0427→0.0335 | 0.6162→0.6167 | 0.0159→0.0166 | 0.6936→0.6915 | 0.0614→0.0362 | 41.9→48.9 / 47.1 |
| 2021-24 | 643 | Ronda 2 | 1.0253→1.0071 | 0.0427→0.0279 | 0.6162→0.6171 | 0.0159→0.0206 | 0.6936→0.6914 | 0.0614→0.0357 | 41.9→47.7 / 47.1 |
| 2021-24 | 643 | Ronda 3 | 1.0253→1.0164 | 0.0427→0.0285 | 0.6162→0.6159 | 0.0159→0.0098 | 0.6936→0.6929 | 0.0614→0.0496 | 41.9→46.3 / 47.1 |
| 2024-26 | 713 | Ronda 1 | 1.0021→0.9938 | 0.0689→0.0434 | 0.6138→0.6120 | 0.0348→0.0321 | 0.6933→0.6925 | 0.0737→0.0667 | 42.2→49.5 / 51.1 |
| 2024-26 | 713 | Ronda 2 | 1.0021→0.9911 | 0.0689→0.0481 | 0.6138→0.6120 | 0.0348→0.0294 | 0.6933→0.6911 | 0.0737→0.0675 | 42.2→48.4 / 51.1 |
| 2024-26 | 713 | Ronda 3 | 1.0021→0.9948 | 0.0689→0.0510 | 0.6138→0.6117 | 0.0348→0.0274 | 0.6933→0.6938 | 0.0737→0.0734 | 42.2→46.9 / 51.1 |

Criterio aplicado a cada ronda:

| Ronda | Log-loss 1X2 baja 3/3 | ECE 1X2 baja 3/3 | Totales y BTTS sin empeorar | Delta 1X2 acumulado (IC95) | Resultado |
|---|---|---|---|---:|---|
| 1 | No (sube en 2016-21) | No (2016-21) | Sí | -0.0032 [-0.0107, +0.0046] | Rechazada |
| 2 | Sí | No (2016-21) | Sí | -0.0091 [-0.0169, -0.0014] | Rechazada |
| 3 | Sí | No (2016-21) | Sí | -0.0058 [-0.0120, +0.0008] | Rechazada |

### Cómo leer el resultado

- **Las rondas 2 y 3 no son pruebas limpias.** Se agregaron después de ver la
  ronda anterior en las mismas ventanas, así que el IC de la ronda 2 es
  optimista.
- **La ronda 1 no trataba aparte las sedes neutrales**, como pedía el encargo,
  y por eso se añadió la ronda 2.
- **El fallo en 2016-21 no es estadísticamente claro.** El delta de ECE es
  +0.0136 en la ronda 2 (IC95 -0.0109 a +0.0301) y +0.0114 en la ronda 3 (IC95
  -0.0151 a +0.0248). Tampoco se puede descartar como ruido, porque ninguna de
  las 20 variantes mejora a la actual en esa ventana.
- **No se puede culpar a la pandemia.** El local gana 44.0% antes de marzo de
  2020 y 43.8% después. Con ambos equipos con muestra, la ronda 3 predice 49.7%
  y se observan 44.4%: en esa ventana el multiplicador se pasa.
- **Hay señal a favor de la dirección.** La ronda 3 también baja el log-loss 1X2
  en 2002-07, ventana nunca mirada (1.0415→1.0149, IC95 del delta -0.0376 a
  -0.0158, n=1,063), y en DEV. El multiplicador local es estable, cerca de 1.20
  en todos los periodos. Los datos de 2002-07 no entran en el criterio.
- **Los goles en tiempo extra no cambian la lectura.** Con solo partidos `FT`,
  los deltas de la ronda 3 son casi iguales.

### La localía no explica ambos marcan ni el empate

Estos dos sesgos siguen con cualquier variante, así que necesitan otra causa:

- **Ambos marcan:** en 2024-26 pasa de 58.6% a 58.1% predicho en la ronda 2, con
  52.0% observado. En 2016-21 y 2021-24 también sigue alto, 3.5 a 4 puntos.
- **Empate en 2024-26:** pasa de 24.0% a 23.3%, con 17.5% observado.
- **Fuerzas multiplicativas (`mult_maher`):** bajan más el log-loss 1X2 y acercan
  el empate, pero empeoran totales (0.6138→0.6197 en 2024-26). Tampoco pasan.

### Sedes neutrales

`neutral_venue` no significa sede neutral. `ingest/flags.py` la define como
«la sede no es la registrada para el equipo local», con estas consecuencias:

- **Falsos positivos:** Atlético en el Calderón (32 partidos, estadio anterior
  al registrado hoy), Basel en St. Jakob-Park (36) y Ludogorets en su propio
  estadio.
- **Datos de sede dudosos:** Milan aparece en el Centro Sportivo Novarello.
- **Valores recientes dudosos:** `ingest_fixtures_for_date.py` inserta `FALSE`
  fijo, y 4 partidos de esta temporada tienen sede distinta a la registrada con
  la bandera en falso. El script en vivo no lee esta bandera.
- **Proxy de equipo:** los locales con bandera son más débiles según el propio
  modelo (33-38% predicho con ambos equipos con muestra, frente a 38-39% sin
  bandera), así que su menor localía aparente no es solo efecto de la sede.

Por eso se probó una definición más estricta: bandera activa y sede nunca usada
antes por ese local en Champions. Son 281 partidos desde 2007, e incluyen
finales, Lisboa 2020 y reubicaciones.

| Grupo | Métrica | DEV 2007-16 | 2016-21 | 2021-24 | 2024-26 |
|---|---|---:|---:|---:|---:|
| Sin bandera | n | 1,182 | 751 | 492 | 553 |
| Sin bandera | Goles reales/base, local | 1.12 | 1.10 | 1.14 | 1.24 |
| Sin bandera | Local pred. / obs. (%) | 41.9 / 51.3 | 42.3 / 44.2 | 42.5 / 50.4 | 41.7 / 52.4 |
| Bandera, sede ya usada | n | 343 | 147 | 86 | 99 |
| Bandera, sede ya usada | Goles reales/base, local | 1.00 | 1.05 | 0.90 | 1.03 |
| Bandera, sede ya usada | Local pred. / obs. (%) | 40.6 / 39.7 | 38.6 / 42.2 | 37.2 / 39.5 | 42.8 / 46.5 |
| Bandera, sede nueva | n | 107 | 75 | 47 | 52 |
| Bandera, sede nueva | Goles reales/base, local | 1.04 | 0.74 | 0.76 | 0.95 |
| Bandera, sede nueva | Local pred. / obs. (%) | 45.2 / 46.7 | 42.8 / 29.3 | 43.2 / 27.7 | 46.8 / 48.1 |

En sede nueva con ambos equipos con muestra, no aplicar el multiplicador da
mejor log-loss 1X2 en 3 de 4 ventanas, con muestras muy chicas (n=10, 22, 10 y
3). Si algún día se corrige la localía, estas sedes deben quedar sin
multiplicador y no conviene usar la bandera cruda.

### Decisión

- **Modelo:** sin cambios. Desde 2021 el modelo subestima al local en unos 10
  puntos cuando ambos equipos tienen muestra. Champions sigue siendo
  exploratoria, sin cuotas ni ROI.
- **Siguiente evidencia:** los partidos de 2026/27 desde el 4 de noviembre aún no
  se han usado y pueden servir de prueba limpia de `r3_ambos_exp`, aunque la
  muestra tardará en ser útil.

Reproducción: [experiment_champions_home_advantage.py](../scripts/experiment_champions_home_advantage.py).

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
