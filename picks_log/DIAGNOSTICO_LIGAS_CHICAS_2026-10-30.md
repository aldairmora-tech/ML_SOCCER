# Ligas chicas — búsqueda de ventaja con re-entreno anual

Fecha: 2026-10-30. Estado: **0 reglas nuevas; las 6 reglas de Corners en
producción se mantienen. Sin cambios en producción.**

Contexto: la suscripción de SportMonks solo cubre las 34 competiciones que
ya están en la base (las 29 ligas del registro + 5 copas), así que se
trabajó sobre las ligas chicas que ya tenemos.

## 1. Modelo vs mercado (13 ligas chicas)

`python -m scripts.rank_leagues_model_vs_market --league-ids ...` (volcados
calib_all, temporadas anuales, mezcla p ∝ mercado^a·modelo^b walk-forward).

- 1X2: el modelo predice bastante peor que el mercado en todas (log-loss
  +0.01 a +0.10). Nada robusto.
- Corners: a diferencia de La Liga (peso del modelo negativo), en varias
  ligas chicas el peso es positivo (Uruguay +0.29, BetPlay +0.27, Arabia
  +0.23, Suecia +0.22, Japón +0.20). El modelo aporta algo, pero promediado
  sobre todas las líneas el ROI de la mezcla sigue negativo.
- Cards: ninguna liga chica tiene ≥3 temporadas con cuotas.

## 2. Re-validación de las 6 reglas de Corners en producción

Re-entreno anual (2021-22 .. 2025-26, con partidos jugados de temporadas en
curso; las ligas de año calendario nunca habían visto 2026):
`python -m scripts.experiment_la_liga_annual_refit --league-id <id> --run --configs prod`.

| Regla | n | ROI | Temporadas + | 2025-26 |
|---|---:|---:|---|---:|
| Perú 764 Under 8.5 | 242 | +11.2% | 5/5 | +8.7% |
| Noruega 444 Under 7.5 | 190 | +23.4% | 4/5 | −4.0% (21) |
| Serie B Brasil 651 Under 12.5 | 269 | +4.6% | 4/5 | −19.9% |
| Uruguay 770 Under 7.5/8.5 | 647 | +6.4% | 3/5 | +10.1% |
| Serie A 384 Under 10.5 | 541 | +2.1% | 3/5 | −10.3% |
| China 989 Under 10.5 | 606 | 0.0% | 3/4 | −1.1% |
| **Las 6 juntas** | 2495 | **+5.48%**, IC95% [+0.5, +10.6] | **5/5** | **+0.6%** |

Las reglas se eligieron con datos 2019-2025; solo 2025-26 es realmente fuera
de muestra, y ahí el conjunto queda en +0.6%. Perú y Noruega son el núcleo.
China ya no aporta y Serie A empeora: son las primeras a quitar si en vivo
siguen planas. China tiene solo 24 partidos de 2026 cargados (revisar la
ingesta).

## 3. Búsqueda de reglas nuevas (9 ligas chicas sin regla de línea)

`python -m scripts.scan_annual_refit_lines --league-ids 663,672,345,292,573,271,1034,968,944`:
cada línea × lado de Corners y Cards; candidato = positivo en todas las
temporadas con n≥20 (al menos 4) e IC95% > 0.

92 combinaciones evaluables, **ninguna** positiva en todas las temporadas.
Las más cercanas (fallan una temporada, IC cruza cero): BetPlay U11.5
+3.6%, Islandia O11.5 +6.6%, Finlandia U9.5 +6.6%, Japón U10.5 +2.3%.
Ejemplo de por qué hacen falta 5 temporadas: Dinamarca U8.5 fue positiva 4
años seguidos (+6.8/+3.6/+0.6/+8.9%) y cayó −26.4% en 2025-26.

## Conclusión

Con los datos actuales, las ventajas del proyecto son las 6 reglas de Corners
Under por línea ya en producción. No apareció ninguna nueva. Lo que puede
mover la aguja ahora no es más modelado sino (a) seguir el ROI en vivo de
esas 6 reglas y (b) mejores cuotas (comparar casas) en vez del promedio.
