# Auditoría de lo que producción apuesta

Fecha: 2026-10-30. Estado: **cortes de nivel 1 aplicados.**

## Método

`python -m scripts.audit_production_picks`: reproduce la selección de
producción llamando a `generate_picks_per_league.build_candidates` (todos
los overrides, `DISABLE_1X2`, Cards solo Under, `corners_lines_allowed`)
partido por partido, con probabilidades sin leakage de los backtests con
re-entreno anual (2021-22 .. 2025-26) y **cuota de 1xbet** (lo que
producción usa desde hoy), ≥3 casas cotizando. 28 ligas (600 Süper Lig no
está en `LEAGUE_REGISTRY` de esta copia, producción no la sirve).

## Antes de los cortes

| Grupo | Picks | ROI |
|---|---:|---:|
| Validadas (Perú U8.5, Noruega U7.5) | 518 | +23.3% |
| Positivas | 22.470 | +3.7% |
| Negativas | 23.972 | −3.4% |
| Pierden claro | 5.915 | −13.9% |
| **Total** | 52.875 | **−1.31%** |

Prueba fuera de muestra de "cortar lo negativo": decidiendo solo con
2021-24, en 2024-26 el resultado pasa de −1.36% a +0.42% (lo cortado siguió
en −2.0%). Ayuda, pero no es concluyente, y cortó dos unidades que después
se recuperaron (Premier Corners Under, Liga MX Corners Under).

## Cortes aplicados (nivel 1: evidencia fuerte)

| Unidad | Picks | ROI | Por qué |
|---|---:|---:|---|
| Argentina 636 Corners Over | 3.274 | −16.9% | Negativo en las 5 temporadas, IC95% [−24.4, −8.3] |
| Premier 8 Corners Over | 2.638 | −10.2% | IC95% [−19.0, −1.8]; −28.5% y −12.0% en las 2 últimas |
| La Liga 564 Corners Under | 5.174 | −5.0% | Negativo en las 5 temporadas con 7 half-lives (Ronda 4) |

Overrides: 636 y 564 → `exclude_markets` incluye "Corners Over/Under";
8 → nueva entrada `exclude_corners_sides: {"over"}`. Tests:
`tests/test_generate_picks_audit_cuts.py`.

**Después:** 41.789 picks, ROI **+0.93%** (IC95% [−1.0, +2.9]).

## No cortado (nivel 2, a vigilar)

Negativas con evidencia moderada: Dinamarca 271 Corners Under (−3.5%), La
Liga 2 567 Corners Under (−2.4%), Suecia 573 Corners Over (−5.8%), Arabia
944 Corners Over/Under (−2.6/−2.8%), Japón 968 Corners Under (−1.8%), Corea
1034 Corners Under (−2.5%), Bundesliga 82 Cards Under (−8.7%), Bélgica 208
Cards Under (−17.7%, n=95), La Liga 564 Cards Under (−0.4%), Eredivisie 72
Cards Under (−0.1%). Re-evaluar con más temporadas o con el ROI en vivo.

## Lo que más gana

Noruega U7.5 +28.6%, Serie B Brasil Cards Under +19.9%, Perú U8.5 +18.8%,
Championship Cards Under +11.4% (IC [+3.8, +18.8]), Uruguay U7.5 +11.2%,
Serie A U10.5 +5.3%, Liga MX / BetPlay / Premier Corners Under ≈ +3.7–3.9%.
