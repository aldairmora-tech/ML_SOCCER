# ML_SOCCER — Football prediction on SportMonks

**Language / Idioma:** English · [Español](README.es.md)

A football prediction system built on the **SportMonks Football API v3**. Every day it downloads the fixture
calendar, results and odds, runs **one model per league** (29 leagues plus Champions League, Europa League and
Conference League), and delivers HTML reports with probabilities for **1X2, both teams to score, goals, corners and
cards**, plus **picks with EV > 0** against market odds. It then settles those picks and the parlays ("voletas")
against real results to measure forward ROI.

> **Warning:** the picks mean "the model thinks it has an edge here", not "this is profitable". The market beats the
> model on log-loss in every league, and the same EV > 0 rule produced negative ROI in the original pipeline's
> backtest. That is why everything is logged and settled: to measure, not to assume.

---

## How it works, end to end

```
SportMonks API ──► ingest/ ──► data/football.duckdb ──► features/ ──► models/ ──► artifacts/ (trained models)
                                                                                     │
                       live odds (ingest_live_odds) ──────────────────────────────┐  ▼
                                                              scripts/generate_full_predictions
                                                              scripts/generate_picks_per_league
                                                                                     │
                                                                                     ▼
                                                 picks_log/ENTREGABLE_<date>.html  +  picks_<date>.json
                                                                                     │
                                         real results (API) ──► settle_picks / settle_voletas
                                                                                     ▼
                                                                  picks_log/RESUMEN_<date>.html (ROI)
```

### 1. Ingestion (`ingest/`)

An HTTP client for SportMonks with everything needed to avoid burning the plan's request quota:

- `http_client.py`: `httpx` with retries (`tenacity`) for 429/5xx.
- `rate_limiter.py`, `budget.py`: request rate limit and call budget.
- `cache.py`: on-disk cache of raw responses (`data/raw/`).
- `checkpoint.py`: resumes bulk downloads.
- `normalize.py`, `includes.py`, `db.py`: flatten the JSON and load it into **DuckDB** (`data/football.duckdb`, tables
  `fixtures`, `teams`, `leagues`, `seasons`, `events`, `lineups`, `statistics`, `odds`, …).

Configuration comes from `.env` (see `.env.example`): `SPORTMONKS_API_TOKEN`, base URL, cache folder and request log.
Telegram also uses `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`.

### 2. Features (`features/`)

All features are computed in **strict chronological order** with a "query BEFORE add" pattern
(`features/temporal_window.py`): a match's features only see earlier matches. Dedicated tests guard against
information leakage (`tests/test_no_leakage.py`, `tests/test_full_pipeline_no_leakage.py`).

| File | What it provides |
|---|---|
| `build_elo_features.py`, `elo.py` | Elo rating per team |
| `build_form_features.py` | Recent form, home/away performance |
| `build_context_features.py` | Rest days, fixture congestion, league table |
| `build_h2h_features.py` | Head-to-head |
| `build_referee_features.py`, `referee.py` | Referee tendencies (shrunk), key for cards |
| `build_style_features.py`, `team_match_stats.py` | Style: shots, possession, corners per team |
| `build_lineup_features.py`, `build_lineup_turnover_features.py` | Lineups and rotation |
| `build_market_features.py`, `odds_devig.py` | De-vigged market odds |
| `goals_target.py`, `corners_target.py`, `cards_target.py` | 90-minute targets (no extra time) |

### 3. Models (`models/`)

| Market | Model |
|---|---|
| **Goals / 1X2 / BTTS** | `dixon_coles.py`: Dixon-Coles bivariate Poisson with time decay `exp(-xi·days)`, per-team attack/defence, home advantage and a `rho` correction for low scores. Optionally `residual_boost.py`: a LightGBM (Poisson) that multiplicatively corrects the lambdas using Elo, context, referee and H2H. |
| **Corners and cards** | `count_model.py`: LightGBM (Poisson) for the per-team mean, plus **negative binomial** dispersion per league (`count_dispersion.py`). `count_lines.py` turns that into Over/Under probabilities for every line. |
| Utilities | `calibration.py`, `metrics.py` (log-loss, ECE, …), `baselines.py`, `walk_forward.py` / `walk_forward_windows.py` (forward evaluation, never KFold), `score_lines.py`. |

Model cards live in `models/model_card_*.md`.

**One model per league.** Each league is trained, calibrated and decided on separately
(`scripts/train_<league>_production.py`). Artifacts land in `artifacts/<league>_<id>_*` (`dixon_coles.json`,
`corners_model.txt`, `cards_model.txt`, `*_meta.json` and a `manifest.json`). The registry of served leagues is
`LEAGUE_REGISTRY` in `scripts/predict_per_league.py`.

Trained leagues (29): Premier League, Championship, La Liga, La Liga 2, Serie A, Bundesliga, Ligue 1, Eredivisie,
Belgian Pro League, Liga Portugal, Süper Lig, Denmark, Eliteserien, Allsvenskan, Veikkausliiga, Besta deild,
Argentina, Brazil, Brazil Serie B, Chile, Uruguay, Peru, BetPlay (Colombia), Liga MX, MLS, J1 League, K League 1,
Chinese Super League and Saudi Pro League.

**Predicting a new match.** `predict_per_league.py` appends a "virtual" row at the end of the match chronology for the
fixture to be played. Because features only read the past, that row gets exactly the features it would have live,
without rewriting any builder.

**UEFA competitions** (Champions League 2, Europa League 5, Conference League 2286):
`scripts/predict_european_competition.py` and `scripts/uefa_goals_model.py`. They are **exploratory and unvalidated**,
and they only output probabilities: the API plan has no odds for them, so they produce no picks.

### 4. Pick selection

`scripts/generate_picks_per_league.py` compares model probabilities against the ingested real odds
(`scripts/ingest_live_odds.py`) and keeps candidates with `EV = p_model · odds − 1 > 0`. Per-league exceptions
(markets or sides that were negative across 3 windows) live in `LEAGUE_SELECTION_OVERRIDES`; for example, Championship
serves neither corners nor the away side in 1X2.

### 5. Voletas (parlays)

Parlays of 2–3 matches with total odds of ~1.80 to 3.00:

- `build_voletas.py`: the **control group**, built from model + market only (`voletas_candidatos_<date>.json`).
- `dossier_voletas.py`, `fetch_team_news.py`, `news_sources.py`: per-league dossier with table, form, referee,
  absences, lineup and local press, so the qualitative layer (news) can veto or adjust legs.
- `registrar_voleta.py`: records the odds actually played.
- `settle_voletas.py`: settles and compares the final version against the control, to see whether the news adds
  anything.

### 6. Settlement and tracking

- `settle_picks.py`: settles `picks_<date>.json` against the real result from the API (90 minutes, sum of
  `1ST_HALF` + `2ND_HALF`, never `CURRENT`). Matches postponed beyond a threshold are voided.
- `build_resumen_dia.py`: `RESUMEN_<date>.html` with picks, voletas, model vs. results and running totals.
- `auditar_salud.py`: audit of data, settlement, picks and models (`SALUD_<date>.md`). It was born from real bugs that
  raised no error: goals inflated by an API format change, shot coverage dropping to 0%, a 0-0 postponed match settled
  as a loss.
- `telegram_notify.py`, `send_presentable_telegram.py`: optional Telegram notifications.

---

## Repository layout

```
ingest/       API client, cache, rate limiting and DuckDB loading
features/     Feature and target construction (no temporal leakage)
models/       Dixon-Coles, residual boosting, count models, metrics, walk-forward
backtest/     Evaluation sets and dual reporting
scripts/      Daily pipeline, per-league training, experiments, settlement, reports
artifacts/    Trained per-league models (versioned)
picks_log/    Daily outputs (git-ignored) and DIAGNOSTICO_<LEAGUE>_<id>.md (versioned)
tests/        pytest suite
data/         football.duckdb, raw/ and processed/ (not versioned)
.claude/skills/  Documented workflows for Claude Code
```

`scripts/experiment_*.py`, `scan_*.py` and `sweep_*.py` are experiments. Their verdict is recorded in each league's
`picks_log/DIAGNOSTICO_<LEAGUE>_<id>.md`.

---

## Getting started

Requires Python ≥ 3.11. The project uses [uv](https://docs.astral.sh/uv/):

```bash
uv sync                       # creates .venv with dependencies and the dev group
cp .env.example .env          # then set your SPORTMONKS_API_TOKEN
```

The `data/football.duckdb` database (~4 GB) is not in git. See `ALDAIR_README.md` and `ALDAIR_QUICKSTART.txt` for
copying it along with the rest of the package (`setup_another_project.py`).

> The commands below use `python`; on Windows the environment interpreter is `.venv/Scripts/python.exe`. Set
> `PYTHONIOENCODING=utf-8` to avoid failures with accented team names.

### Daily run (date = Lima day)

```bash
python -m scripts.sync_fixture_results
python -m scripts.ingest_fixtures_for_date --date 2026-12-01
python -m scripts.sync_fixture_results          # yes, again: the previous step leaves goals as NULL
python -m scripts.ingest_live_odds --date 2026-12-01
python -m scripts.generate_full_predictions --date 2026-12-01
python -m scripts.generate_picks_per_league --date 2026-12-01   # sends Telegram if a token is set
python -m scripts.predict_european_competition --league-id 2 --date 2026-12-01   # also 5 and 2286
python -m scripts.build_matchday_report --date 2026-12-01
python -m scripts.build_uefa_report --league-id 2 --date 2026-12-01
```

Takes about an hour. Output: `picks_log/ENTREGABLE_<date>.html` and `ENTREGABLE_UEFA_<id>_<date>.html`.

### Settle the day

```bash
python -m scripts.settle_picks --date 2026-12-01
python -m scripts.settle_voletas --date 2026-12-01
python -m scripts.build_resumen_dia --date 2026-12-01
```

### Retrain a league

```bash
python -m scripts.train_la_liga_production       # one per league: scripts/train_<league>_production.py
```

### Tests and audit

```bash
uv run pytest
python -m scripts.auditar_salud --api --tests
```

---

## Golden rule: nothing is accepted without validation

Any change to a model, feature, threshold or market follows the same method:

1. Fix the criterion **before** looking at results.
2. Pick the variant on a DEV window.
3. Test it on **at least 3 disjoint windows**, without peeking at the future, with a per-match paired bootstrap.
4. One league at a time: what works in one is not evidence for another.
5. Record the verdict (`VALIDADO`, `NO VALIDADO, CON SEÑAL` or `RECHAZADO`) in the league's `DIAGNOSTICO`.

Rejection is the normal outcome: for instance, double chance and Asian handicap passed in 0 of 29 leagues.

## Claude Code skills

`.claude/skills/` holds the operational workflows, invoked as `/name`:

| Skill | Purpose |
|---|---|
| `/predicciones-dia` | Runs the daily pipeline and checks the deliverable |
| `/voletas` | Builds parlays from model + local news |
| `/liquidar-dia` | Settles picks and voletas and generates the summary |
| `/salud-proyecto` | Audits data, settlement and models |
| `/validar-hipotesis` | Tests an idea under the golden rule |

> Script names, report files and verdict labels are in Spanish (the project's working language); the README
> translates what they mean.
