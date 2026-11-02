# Modelo vs mercado: ¿cuánto sabe el modelo que no sepan las cuotas?

Fecha: 2026-10-30. Pregunta del usuario: ¿se pueden mejorar los modelos
de ganador, goles, corners y tarjetas de La Liga para llegar a ROI positivo?

## 1. El mercado predice mejor que el modelo, en todo

Log-loss en La Liga (predicciones re-entrenadas cada temporada,
`scripts/experiment_la_liga_annual_refit.py`, config producción), contra la
probabilidad del mercado sin margen (cuota promedio entre casas):

| Mercado | Temporadas | Modelo − mercado (log-loss, >0 = modelo peor) |
|---|---|---|
| 1X2 | 2022-23 .. 2025-26 | +0.018, +0.023, +0.046, +0.028 |
| Corners O/U | 2021-22 .. 2025-26 | +0.019, +0.003, +0.003, +0.014, +0.005 |
| Cards O/U | 2023-24 .. 2025-26 | +0.006, +0.016, +0.025 |

Por eso EV>0 contra la cuota pierde: los picks son, sobre todo, los
partidos donde el modelo se equivoca más que el mercado.

## 2. Combinar modelo y mercado

`python -m scripts.experiment_market_blend`: p ∝ mercado^a × modelo^b, con a
y b ajustados solo con temporadas anteriores (walk-forward) y evaluados en
la siguiente.

**La Liga:**
- Corners: el peso del modelo sale **negativo** (b −0.10 a −0.31): el
  modelo empeora al mercado. Sin picks útiles.
- Cards: la mezcla queda peor que el mercado solo. ROI −7.9%.
- 1X2: a ≈ 1.3–1.4 (afilar el mercado: el sesgo favorito–longshot) y b ≈
  0.1. ROI +7.36%, positivo en las 3 temporadas (+14.2 / +0.9 / +7.6%), IC95%
  [+1.0, +13.6]. Solo mercado afilado: +4.93% (−1.9% en 2024-25).

**Las 29 ligas con el mismo método** (volcados calib_all, sin re-tocar
nada):

| | Picks | ROI | IC95% |
|---|---:|---:|---|
| Mercado + modelo | 11.574 | +0.28% | [−1.7, +2.2] |
| Solo mercado afilado | 7.751 | +0.76% | [−1.1, +2.6] |
| (Referencia: EV>0 crudo) | | ≈ −11% | |

Ligas positivas en todas sus temporadas con la mezcla: 384, 564, 600, 944
(y 292/663/968 con muy pocos datos). Con 29 ligas centradas en cero, que 4
o 5 salgan "todas positivas" es lo esperable por azar. **La Liga no se
distingue del ruido.** No se aplica.

## Conclusión

- Mezclar con el mercado convierte 1X2 de −11% a ~0%: elimina las pérdidas
  del modelo, pero el modelo aporta muy poca información propia.
- Con los datos actuales (estadísticas históricas de equipos, árbitros,
  ELO, forma), el modelo no sabe nada que las cuotas promedio no tengan ya.
  Agregar más features del mismo tipo (ya se probaron 9 en La Liga) no
  cambia eso.
- Una ventaja real necesitaría (a) información que el mercado aún no
  incorporó en el momento de apostar (alineaciones confirmadas, lesiones
  de último momento, apostar antes de que la línea se mueva) o (b) mejores
  cuotas que el promedio (comparar casas y tomar la mejor).
