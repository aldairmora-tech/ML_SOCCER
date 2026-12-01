# ML_SOCCER — Predicción de fútbol sobre SportMonks

**Idioma / Language:** [English](README.md) · Español

Sistema de predicción de partidos de fútbol construido sobre la **SportMonks Football API v3**. Cada día descarga el
calendario, los resultados y las cuotas, corre **un modelo por liga** (29 ligas más Champions, Europa League y
Conference League), y entrega en HTML las probabilidades de **1X2, ambos marcan, goles, corners y tarjetas**, más los
**picks con EV > 0** contra la cuota del mercado. Después liquida esos picks y las combinadas ("voletas") contra el
resultado real para medir el ROI hacia adelante.

> **Advertencia:** los picks son "el modelo cree tener ventaja aquí", no "esto es rentable". El mercado le gana al
> modelo en log-loss en todas las ligas, y la misma regla EV > 0 dio ROI negativo en el backtest del pipeline original.
> Por eso todo se registra y se liquida: para medir, no para suponer.

---

## Cómo funciona, de punta a punta

```
SportMonks API ──► ingest/ ──► data/football.duckdb ──► features/ ──► models/ ──► artifacts/ (modelos entrenados)
                                                                                     │
                       cuotas en vivo (ingest_live_odds) ─────────────────────────┐  ▼
                                                              scripts/generate_full_predictions
                                                              scripts/generate_picks_per_league
                                                                                     │
                                                                                     ▼
                                                 picks_log/ENTREGABLE_<fecha>.html  +  picks_<fecha>.json
                                                                                     │
                                         resultados reales (API) ──► settle_picks / settle_voletas
                                                                                     ▼
                                                                  picks_log/RESUMEN_<fecha>.html (ROI)
```

### 1. Ingesta (`ingest/`)

Cliente HTTP para SportMonks con todo lo necesario para no quemar la cuota del plan:

- `http_client.py`: `httpx` con reintentos (`tenacity`) para 429/5xx.
- `rate_limiter.py`, `budget.py`: límite de peticiones y presupuesto de llamadas.
- `cache.py`: caché en disco de las respuestas crudas (`data/raw/`).
- `checkpoint.py`: permite reanudar descargas masivas.
- `normalize.py`, `includes.py`, `db.py`: aplanan el JSON y lo cargan en **DuckDB** (`data/football.duckdb`, tablas
  `fixtures`, `teams`, `leagues`, `seasons`, `events`, `lineups`, `statistics`, `odds`, …).

La configuración viene de `.env` (ver `.env.example`): `SPORTMONKS_API_TOKEN`, URL base, carpeta de caché y log de
peticiones. Telegram usa además `TELEGRAM_BOT_TOKEN` y `TELEGRAM_CHAT_ID`.

### 2. Features (`features/`)

Todas se calculan en **orden cronológico estricto** con el patrón "consultar ANTES de agregar"
(`features/temporal_window.py`): la feature de un partido solo ve partidos anteriores. Hay pruebas específicas contra
fugas de información (`tests/test_no_leakage.py`, `tests/test_full_pipeline_no_leakage.py`).

| Archivo | Qué aporta |
|---|---|
| `build_elo_features.py`, `elo.py` | Rating Elo de cada equipo |
| `build_form_features.py` | Forma reciente, rendimiento local/visitante |
| `build_context_features.py` | Descanso, congestión de calendario, tabla |
| `build_h2h_features.py` | Cara a cara |
| `build_referee_features.py`, `referee.py` | Tendencia del árbitro (con encogimiento), clave en tarjetas |
| `build_style_features.py`, `team_match_stats.py` | Estilo: tiros, posesión, corners por equipo |
| `build_lineup_features.py`, `build_lineup_turnover_features.py` | Alineaciones y rotación |
| `build_market_features.py`, `odds_devig.py` | Cuotas del mercado sin margen (des-vigorizadas) |
| `goals_target.py`, `corners_target.py`, `cards_target.py` | Objetivos a 90' (sin prórroga) |

### 3. Modelos (`models/`)

| Mercado | Modelo |
|---|---|
| **Goles / 1X2 / ambos marcan** | `dixon_coles.py`: Poisson bivariado de Dixon-Coles con decaimiento temporal `exp(-xi·días)`, ataque/defensa por equipo, ventaja de localía y corrección `rho` para marcadores bajos. Opcionalmente `residual_boost.py`: un LightGBM (Poisson) que corrige multiplicativamente las lambdas con Elo, contexto, árbitro y H2H. |
| **Corners y tarjetas** | `count_model.py`: LightGBM (Poisson) para la media por equipo + dispersión **binomial negativa** por liga (`count_dispersion.py`). `count_lines.py` convierte eso en probabilidades Over/Under para cada línea. |
| Utilidades | `calibration.py`, `metrics.py` (log-loss, ECE, …), `baselines.py`, `walk_forward.py` / `walk_forward_windows.py` (evaluación hacia adelante, nunca KFold), `score_lines.py`. |

Las fichas de cada modelo están en `models/model_card_*.md`.

**Un modelo por liga.** Cada liga se entrena, calibra y decide por separado
(`scripts/train_<liga>_production.py`). Los artefactos quedan en `artifacts/<liga>_<id>_*` (`dixon_coles.json`,
`corners_model.txt`, `cards_model.txt`, `*_meta.json` y un `manifest.json`). El registro de ligas servidas está en
`LEAGUE_REGISTRY` de `scripts/predict_per_league.py`.

Ligas entrenadas (29): Premier League, Championship, La Liga, La Liga 2, Serie A, Bundesliga, Ligue 1, Eredivisie,
Pro League (Bélgica), Liga Portugal, Süper Lig, Dinamarca, Eliteserien, Allsvenskan, Veikkausliiga, Besta deild,
Argentina, Brasil, Serie B Brasil, Chile, Uruguay, Perú, BetPlay (Colombia), Liga MX, MLS, J1 League, K League 1,
Superliga China y Arabia Saudí.

**Predicción de un partido nuevo.** `predict_per_league.py` añade una fila "virtual" al final de la cronología con el
partido por jugar; como las features solo leen el pasado, esa fila recibe exactamente las features que tendría en vivo
sin reescribir ningún builder.

**Competiciones UEFA** (Champions 2, Europa League 5, Conference 2286): `scripts/predict_european_competition.py` y
`scripts/uefa_goals_model.py`. Son **exploratorias y sin validar**, y solo dan probabilidades: el plan de la API no trae
cuotas para ellas, así que no generan picks.

### 4. Selección de picks

`scripts/generate_picks_per_league.py` compara la probabilidad del modelo con las cuotas reales ingeridas
(`scripts/ingest_live_odds.py`) y guarda los candidatos con `EV = p_modelo · cuota − 1 > 0`. Las excepciones por liga
(mercados o lados que dieron negativo en 3 ventanas) están en `LEAGUE_SELECTION_OVERRIDES`; por ejemplo, Championship
no sirve corners ni el lado visitante en 1X2.

### 5. Voletas (combinadas)

Combinadas de 2–3 partidos con cuota total de ~1.80 a 3.00:

- `build_voletas.py`: **grupo de control**, armado solo con modelo + mercado (`voletas_candidatos_<fecha>.json`).
- `dossier_voletas.py`, `fetch_team_news.py`, `news_sources.py`: dossier por liga con tabla, forma, árbitro, bajas, XI y
  prensa local, para que la capa cualitativa (noticias) vete o ajuste patas.
- `registrar_voleta.py`: registra la cuota que realmente se jugó.
- `settle_voletas.py`: liquida y compara la versión final contra el control, para saber si las noticias aportan algo.

### 6. Liquidación y seguimiento

- `settle_picks.py`: liquida `picks_<fecha>.json` contra el resultado real de la API (90', suma `1ST_HALF` + `2ND_HALF`,
  nunca `CURRENT`). Partidos aplazados más de un umbral se anulan.
- `build_resumen_dia.py`: `RESUMEN_<fecha>.html` con picks, voletas, modelo contra resultados y acumulados.
- `auditar_salud.py`: auditoría de datos, liquidación, picks y modelos (`SALUD_<fecha>.md`). Nació de bugs reales que no
  daban error: goles inflados por un cambio de formato de la API, cobertura de tiros en 0 %, un POST 0-0 liquidado como
  derrota.
- `telegram_notify.py`, `send_presentable_telegram.py`: avisos opcionales por Telegram.

---

## Estructura del repositorio

```
ingest/       Cliente de la API, caché, rate limit y carga a DuckDB
features/     Construcción de features y objetivos (sin fugas temporales)
models/       Dixon-Coles, boosting residual, modelos de conteo, métricas, walk-forward
backtest/     Conjuntos de evaluación y reporte dual
scripts/      Pipeline diario, entrenamiento por liga, experimentos, liquidación, reportes
artifacts/    Modelos entrenados por liga (versionados)
picks_log/    Salidas diarias (ignoradas por git) y DIAGNOSTICO_<LIGA>_<id>.md (versionados)
tests/        Pruebas con pytest
data/         football.duckdb, raw/ y processed/ (no versionados)
.claude/skills/  Flujos de trabajo documentados para Claude Code
```

Los `scripts/experiment_*.py`, `scan_*.py` y `sweep_*.py` son experimentos. Su veredicto queda en el
`picks_log/DIAGNOSTICO_<LIGA>_<id>.md` de cada liga.

---

## Puesta en marcha

Requiere Python ≥ 3.11. El proyecto usa [uv](https://docs.astral.sh/uv/):

```bash
uv sync                       # crea .venv con dependencias y el grupo dev
cp .env.example .env          # y pon tu SPORTMONKS_API_TOKEN
```

La base `data/football.duckdb` (~4 GB) no está en git. Ver `ALDAIR_README.md` y `ALDAIR_QUICKSTART.txt` para
copiarla junto con el resto del paquete (`setup_another_project.py`).

> Los comandos de abajo usan `python`; en Windows el intérprete del entorno es `.venv/Scripts/python.exe`. Usa
> `PYTHONIOENCODING=utf-8` para evitar fallos con nombres de equipos con tildes.

### Corrida diaria (fecha = día de Lima)

```bash
python -m scripts.sync_fixture_results
python -m scripts.ingest_fixtures_for_date --date 2026-12-01
python -m scripts.sync_fixture_results          # sí, otra vez: el paso anterior deja los goles en NULL
python -m scripts.ingest_live_odds --date 2026-12-01
python -m scripts.generate_full_predictions --date 2026-12-01
python -m scripts.generate_picks_per_league --date 2026-12-01   # envía Telegram si hay token
python -m scripts.predict_european_competition --league-id 2 --date 2026-12-01   # también 5 y 2286
python -m scripts.build_matchday_report --date 2026-12-01
python -m scripts.build_uefa_report --league-id 2 --date 2026-12-01
```

Tarda alrededor de una hora. Resultado: `picks_log/ENTREGABLE_<fecha>.html` y `ENTREGABLE_UEFA_<id>_<fecha>.html`.

### Liquidar el día

```bash
python -m scripts.settle_picks --date 2026-12-01
python -m scripts.settle_voletas --date 2026-12-01
python -m scripts.build_resumen_dia --date 2026-12-01
```

### Reentrenar una liga

```bash
python -m scripts.train_la_liga_production       # una por liga: scripts/train_<liga>_production.py
```

### Pruebas y auditoría

```bash
uv run pytest
python -m scripts.auditar_salud --api --tests
```

---

## Regla de oro: nada se acepta sin validarlo

Cualquier cambio de modelo, feature, umbral o mercado sigue el mismo método:

1. Fijar el criterio **antes** de mirar los resultados.
2. Elegir la variante en una ventana DEV.
3. Probarla en **al menos 3 ventanas disjuntas**, sin mirar el futuro, con bootstrap pareado por partido.
4. Una liga cada vez: lo que funciona en una no es evidencia para otra.
5. Dejar el veredicto (`VALIDADO`, `NO VALIDADO, CON SEÑAL` o `RECHAZADO`) en el `DIAGNOSTICO` de la liga.

El rechazo es el resultado normal: por ejemplo, doble oportunidad y hándicap asiático pasaron en 0 de 29 ligas.

## Skills de Claude Code

En `.claude/skills/` están los flujos operativos, invocables como `/nombre`:

| Skill | Para qué |
|---|---|
| `/predicciones-dia` | Corre el pipeline diario y comprueba el entregable |
| `/voletas` | Arma combinadas con modelo + noticias locales |
| `/liquidar-dia` | Liquida picks y voletas y genera el resumen |
| `/salud-proyecto` | Audita datos, liquidación y modelos |
| `/validar-hipotesis` | Prueba una idea con la regla de oro |
