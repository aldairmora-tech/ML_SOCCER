# Model Card -- Tarjetas (Binomial Negativa / LightGBM-Poisson + árbitro shrinkeado)

## Datos usados

- **Ligas**: entrenamiento sobre un pool de 32 ligas (`reports/50`) -- 29 domésticas + Champions/Europa/Conference, excluye las ligas 983 y 1328; serving limitado a v1 hasta este plan, ahora también a las 24 ligas de expansión (ver más abajo). IDs completos en `artifacts/manifest.json::cards_train_league_ids`.
- **Partidos**: 222,314 filas de ajuste de PRODUCCIÓN sobre el pool32 completo (`artifacts/manifest.json::n_cards_rows`). La medición walk-forward de v1 (tabla de abajo) usa 46,850 filas de conteo evaluables (`reports/21`, actualizado 2026-09-10 tras el cierre de la anomalía de mercado -- ver más abajo; antes del fix eran 22,487) -- son poblaciones distintas (ajuste de producción vs. medición out-of-sample).
- **Target**: `features/cards_target.py` -- fuente PRIMARIA `events` (no el agregado) cuando es confiable (medido, no asumido: solo 38.0% de los casos "events > agregado" involucran una segunda amarilla, el resto es el agregado omitiendo tarjetas reales -- `reports/12` Paso 8). Convención `SECOND_YELLOW_AS_TWO_CARDS`.
- **`target_uncertain`**: **6.38%** en v1 (bajó de 13.23% tras el cierre de la anomalía de mercado, 2026-09-10 -- ver más abajo; más bajo que el ~20% global documentado en Fase 3) -- ambas fuentes (events, agregado) existen y discrepan. Ruido de etiqueta irreducible, no limpieza pendiente: la revisión manual no encontró que una fuente sea sistemáticamente más confiable.
- **Hallazgo menor sin corregir**: 39 fixtures (0.049% del target aprobado, N=80,364) podrían compartir un falso-positivo trivial de `events_reliable_for_fixture` en partidos 0-0 sin ningún evento cargado (ver `reports/19`) -- impacto despreciable, documentado para decisión explícita del usuario, no corregido sin permiso sobre un target ya aprobado.
- **Ligas de expansión** (`reports/66_expansion_decision.json`): las 24 ligas candidatas tienen tarjetas activado en serving -- usan el mismo booster pool32 de arriba (ya entrenado desde `reports/50`, nada nuevo que reentrenar). La auditoría de `reports/66` solo confirmó que es seguro SERVIR estas 24 ligas con ese booster; es evidencia MÁS DÉBIL que la de goles/corners (walk-forward real, 8 ventanas): compara contra un baseline sin fuga (`league_mean` walk-forward) pero el booster pudo haber visto estos mismos partidos en entrenamiento de producción. Ver nota metodológica y tabla completa en `reports/66_expansion_leagues_audit.md`.

## Features

| feature | fuente | ventana temporal |
|---|---|---|
| Forma de tarjetas propia/rival (for/against, rolling 5) | `build_form_features` sobre `build_cards_stat_rows` (agregado `explicit`, NO `events` -- distinto del target) | `half_life`, `season_reset_retain_fraction=0.9` |
| Forma de faltas propia | idem, sobre `build_fouls_stat_rows` | igual |
| `cards_per_foul` (Estilo) | `features/build_style_features.py` | derivado de Forma |
| **Árbitro** (corazón de este mercado) | `features/build_referee_features.py` -- tasa de tarjetas SHRINKEADA hacia la media de liga (nunca `referee_id` crudo como feature -- evita que el modelo memorice arbitro por id sin shrinkage) + `referee_effective_sample` como señal de confianza | decaimiento `half_life=730d`, shrinkage `min_sample=15` (N efectivo, no conteo bruto) |
| Elo propio/rival, Contexto | igual que goles/córners | -- |

Modelo: LightGBM Poisson + NB2 por liga, igual arquitectura que córners.

## Supuestos

- Sobredispersión verificada: ratio var/media = 1.43 (totales), 1.17 (por equipo) -- confirma NB.
- Monotonía por construcción, misma matriz conjunta que córners.
- **Shrinkage del árbitro** (`shrinkage_blend`, peso = N_efectivo / (N_efectivo + min_sample)): un árbitro con 4 partidos no puede mover la predicción como uno con 120 -- verificado, no solo diseñado así.

## Métricas (walk-forward, dual full/clean, `reports/21`, actualizado 2026-09-10) -- solo v1

La tabla siguiente mide las 7 ligas v1 con walk-forward real. Las 24
ligas de expansión con tarjetas activado comparten el mismo booster
pool32 pero su evidencia de serving es más débil (evaluación directa del
booster de producción, no walk-forward) -- ver
`reports/66_expansion_leagues_audit.md`, no mezclada aquí.

| método | lectura | log_loss (pooled totales) | ECE |
|---|---|---|---|
| `league_mean` | full | 0.5488 | 0.0668 |
| `league_mean` | clean | 0.5434 | 0.0543 |
| `lightgbm_nb` (con árbitro) | full | 0.5127 | 0.0195 |
| `lightgbm_nb` (con árbitro) | clean | 0.5080 | 0.0182 |

Mismo conjunto que el mercado (n=5,130, dual full/clean):

| método | lectura | log_loss | ECE |
|---|---|---|---|
| `league_mean` | full | 0.5504 | 0.0837 |
| `lightgbm_nb` (con árbitro) | full | 0.5233 | 0.0130 |
| `market` | full | 0.5881 | 0.0223 |

## ✅ Anomalía de mercado CERRADA (2026-09-10) -- era un bug, no una tendencia real

Investigación completa en `reports/19`. Resumen: la comparación anterior (n=1,525, modelo/baseline ganándole al mercado por 0.05-0.14 nats) era un artefacto de dos bugs en la construcción del target, no señal real ni fuga clásica:

1. **Duplicación de eventos sin nombre resuelto** (`_deduplicate_card_events`, corregido) -- una tarjeta llegaba dos veces en `events`, una con `player_name=None` y otra ya con el nombre, y no se colapsaban.
2. **Causa dominante -- sesgo de selección**: desde 2024 el agregado independiente (`fixture_statistics`, Redcards) dejó de reportarse `explicit` para la mayoría de los partidos (87-98% → ~17% de cobertura, 2020-2023 vs. 2025-2026). La compuerta de recuperación de partidos "solo `events`" (`MIN_OVERLAP_SAMPLE`/`AGREEMENT_THRESHOLD`, diseñada para huecos raros) empezó a descartar la MAYORÍA de los partidos recientes en vez de una minoría, dejando una submuestra final sesgada hacia partidos con roja real (media 5.7-6.9 tarjetas/partido) en vez de la población real (media ~3.8-4.1, estable). Corregido con un bypass de esa compuerta cuando la cobertura del agregado colapsa (`features/cards_target.py::build_cards_target`).

**Resultado tras el fix**: partidos evaluables 22,487 → 46,850, `target_uncertain` 13.23% → 6.38%, overlap con mercado 1,525 → 5,130. La brecha de calibración (actual vs. probabilidad del mercado) pasa de +4.9pp/+7.6pp/+19.9pp/+27.9pp (2023-2026) a ~0 y sin tendencia; ECE del mercado 0.1347→0.0223. El modelo sigue ganando al mercado en log-loss puro (0.523 vs. 0.588) -- un gap mucho más chico y plausible (patrón "aporta, no reemplaza" como en goles/córners), no investigado más a fondo por ahora.

**Ya se puede usar "el modelo le gana al mercado en log-loss" como lectura válida** (n=5,130, no data-limited) -- pero sigue sin ser evidencia de rentabilidad futura (ninguna comparación de backtest lo es, ver limitaciones de goles/córners).

## Limitaciones conocidas

- **Ruido de etiqueta ~6-20%** (`target_uncertain`, bajó de ~13% a 6.38% en v1 tras el fix de 2026-09): primera hipótesis ante cualquier métrica de tarjetas que salga mal -- verificar con dual reporting antes de sospechar del modelo.
- **Toda "confirmación independiente" con un filtro compartido no verificado explícitamente es sospechosa** -- lección del cierre de la anomalía de mercado (arriba): dos fuentes que aplican el mismo filtro silencioso (`value_source='explicit'`) no son independientes aunque se calculen con código distinto.
- **Tarjetas por equipo sin benchmark de mercado**: `market_id=281` ("Team Cards") existe pero su columna `total` es texto libre en 8+ idiomas (Over/Under, Plus/Moins de, Mehr/Weniger als, Più/Meno di, Más/Menos de, Nad/Pod, y filas ambiguas sin dirección) -- verificado contra la base real, parsearlo de forma segura arriesga clasificar Over como Under. El modelo y el baseline sí predicen por equipo, sin comparación de mercado para esa vista.
- **Booking points no disponible**: el modelo predice el TOTAL de tarjetas, nunca separó amarillas (10 pts) de rojas (25 pts), y no hay mercado real de booking points en la base contra el cual validar un derivado.
- **CLV no medible** (misma limitación que goles/córners).
