# Diagnóstico de factores en patas de voleta

## Actualizacion (2026-11-06) — Elegir patas con ayuda del mercado

**Veredicto: RECHAZADO como mejora de ROI.** 0 de 9 celdas con muestra aprobadas (18 en total), ninguna pasa Benjamini-Hochberg. El modelo no cambia.

### Tabla de la prueba
| Regla y familia | Delta ROI (IC95) | 2023-24 / 2024-25 / 2025-26 | Patas regla / actual | Acierto regla / actual |
|---|---|---|---|---|
| Coincidencia, goles_under | +0.004 [-0.018, +0.028] | +0.001 / +0.001 / +0.007 | 4981 / 7919 | 69.7% / 63.0% |
| Coincidencia, goles_over | +0.007 [-0.024, +0.037] | +0.017 / +0.003 / -0.001 | 3377 / 4635 | 69.8% / 65.8% |
| Coincidencia, corners_over | +0.011 [-0.020, +0.041] | +0.007 / +0.025 / +0.001 | 3384 / 4207 | 67.2% / 59.8% |
| Coincidencia, corners_under | -0.001 [-0.022, +0.021] | +0.005 / -0.008 / +0.001 | 6672 / 7941 | 70.8% / 64.0% |
| Coincidencia, tarjetas_under (sin muestra) | -0.051 [-0.108, +0.009] | -0.057 / +0.124 / +0.134 | 609 / 2263 | 71.3% / 62.9% |
| Mezcla, goles_under | +0.011 [-0.019, +0.041] | -0.006 / +0.040 / +0.007 | 2680 / 7919 | 64.2% / 63.0% |

### Como leer el resultado
Exigir que el mercado tambien de 62% o mas sube el acierto entre 4 y 7.4 puntos y deja el ROI casi igual: menos fallos, misma ganancia. En tarjetas Under baja el ROI en 8 ligas de 11 y deja pocas patas. Sigue sin haber ROI positivo general fuera de tarjetas Under. La probabilidad del modelo sigue alta con la regla (76.1% contra 69.7% real en goles_under).

### Decision
Nada cambia sin aprobacion del usuario. No se midieron combinadas completas ni mejor casa. Registro de cuota jugada y cierre agregado para medir con partidos nuevos.

Reproduccion: `scripts/experiment_seleccion_mercado.py`.


## Actualizacion (2026-11-06) — Contexto que hace fallar a una pata

**Veredicto: RECHAZADO como regla de veto por ROI.** 0 de 53 celdas con muestra aprobadas y ninguna pasa Benjamini-Hochberg. No cambia el modelo ni las voletas.

### Que se midio
46,789 patas de 27 ligas, modelo de produccion reentrenado cada mes, filtro de voletas (p 0.62-0.85, cuota >= 1/p). 16 factores x 6 familias. Delta de ROI con factor menos sin factor dentro de cada liga, ponderado. Criterio en el docstring del script, fijado antes de correr.

### Lo mas cercano a pasar (no aprobado)
| Factor y familia | Delta ROI prueba (IC95) | 2023-24 / 2024-25 / 2025-26 | Ligas | Acierto con / sin |
|---|---|---|---|---|
| final3, corners_over | -0.102 [-0.183, -0.025] | -0.097 / -0.064 / -0.125 | 6/7 | 53.6% / 60.5% |
| final3, corners_under | +0.061 [+0.009, +0.112] | +0.041 / +0.086 / +0.060 | 17/24 | 67.6% / 63.4% |
| necesidad, corners_over | -0.081 [-0.143, -0.017] | -0.020 / -0.166 / -0.040 | 16/20 | 55.7% / 60.9% |
| racha_mala, goles_over | -0.053 [-0.101, -0.008] | -0.042 / -0.040 / -0.072 | 15/19 | 62.8% / 66.8% |

### Sin efecto o sin muestra
- XI (rotacion, ausentes), racha_buena, descanso_corto, desbalance_tabla: sin senal.
- dt_debut y dt_reciente: no hay perjuicio medible. Debut en goles_under: n=133, ROI +3.1% vs -5.4%, IC incluye cero. Solo hay tecnico en cerca de un tercio de los partidos.
- sin_meta_ambos: sin muestra (71 patas de goles_under en prueba).

### Descriptivo, despues de ver resultados, no es prueba limpia
- Tras el filtro, el modelo sobreestima la pata: 27/27 ligas en goles y corners, 6 a 9 puntos de mediana entre ligas. El mercado queda cerca de cero, salvo tarjetas Under (+7.6) y corners Under (+3.1).
- Cuota 15% o mas sobre la minima en goles_under: acierto 7 a 11 puntos menor en las 4 ventanas, 19/20 ligas, sin peor ROI.
- Tarjetas Under es la unica familia con ROI positivo en la mayoria de ligas (8/9, 8/14, 7/11). Puede venir de eventos que subcuentan tarjetas.

### Como leer el resultado
Muchos fallos no dependen de un contexto puntual: la probabilidad seleccionada esta inflada. Evitar una pata puede subir el acierto sin subir el ROI, porque la cuota ya cobra el riesgo. Doble oportunidad, noticias y copas nacionales no se midieron. Se combinan deltas dentro de liga, no ligas entre si; con poca muestra por liga no se decidio liga por liga.

### Decision
Nada cambia sin aprobacion del usuario. Signos a vigilar con datos nuevos: corners en las ultimas 3 rondas y racha_mala en goles_over.

Reproduccion: `scripts/experiment_factores_voleta.py`.
