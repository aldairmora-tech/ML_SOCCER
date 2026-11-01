"""Escaneo del mercado BTTS (market_id=14, "Both Teams To Score"), nunca
usado en produccion, en las 27 ligas que NO son Veikkausliiga/292 (esa ya
se exploro en experiment_veikkausliiga_btts_teamgoals.py, resultado
mixto 1-de-3). MISMA regla de independencia que
scan_goals_ou_all_leagues.py: cada liga usa su PROPIO modelo/manifest,
sus propios picks se guardan en su propio archivo, se reporta y decide
una por una, NUNCA se agrega nada entre ligas.

Uso:
    python scripts/scan_btts_all_leagues.py
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import duckdb

from models.baselines import TeamMeanPoisson, TeamMeanPoissonConfig
from models.dixon_coles import DixonColesConfig, DixonColesModel, fit_dixon_coles
from scripts.clean_league_data import load_clean_fixtures
from scripts.predict_per_league import LEAGUE_REGISTRY, load_manifest
from scripts.train_goals_single_league import to_target_rows

DB_PATH = "data/football.duckdb"
BTTS_MARKET_ID = 14
MIN_BOOKMAKERS = 3

WINDOWS = [
    ("2019-10-24", "2021-10-24", "W0"),
    ("2021-10-24", "2023-10-24", "W1"),
    ("2023-10-24", "2025-10-24", "W2"),
]

LEAGUE_IDS = sorted(lid for lid in LEAGUE_REGISTRY if lid != 292)


def load_btts_odds(conn, fixture_id: int) -> dict:
    rows = conn.execute(
        "SELECT label, avg(value), count(DISTINCT bookmaker_id) FROM odds "
        "WHERE fixture_id = ? AND market_id = ? AND label IN ('Yes','No') GROUP BY 1",
        [fixture_id, BTTS_MARKET_ID],
    ).fetchall()
    return {label: {"odds": float(avg_odds), "n_bookmakers": int(n)} for label, avg_odds, n in rows}


def run_window_for_league(conn, league_id: int, manifest: dict, cutoff: datetime, test_end: datetime) -> list[dict]:
    """Corre UNA liga, UNA ventana, con el modelo/config propios de esa liga unicamente."""
    dw = manifest["data_window"]
    df = load_clean_fixtures(conn, league_id=league_id, min_season=dw["min_season"], exclude_seasons=dw["excluded_seasons"])
    target_rows = sorted(to_target_rows(df), key=lambda r: (r.starting_at, r.fixture_id))
    train_rows = [r for r in target_rows if r.starting_at <= cutoff]
    test_rows = [r for r in target_rows if r.starting_at > cutoff and r.starting_at <= test_end]
    if len(test_rows) < 10 or len(train_rows) < 50:
        return []

    g_cfg = manifest["markets"]["goals"]
    pred_by_fixture: dict[int, object] = {}
    if g_cfg["model"] == "team_poisson":
        tp_config = TeamMeanPoissonConfig(**g_cfg["config"])
        tp_model = TeamMeanPoisson(tp_config)
        for row in target_rows:
            if row.starting_at > cutoff:
                pred = tp_model.predict(row.home_team_id, row.away_team_id, row.league_id, row.starting_at)
                pred_by_fixture[row.fixture_id] = pred.lines
            tp_model.update(row)
    elif g_cfg["model"] == "dixon_coles":
        dc_config = DixonColesConfig(**g_cfg["config"])
        dc_params = fit_dixon_coles(train_rows, league_id, dc_config)
        dc_model = DixonColesModel(dc_config)
        dc_model._params = {league_id: dc_params}
        for row in test_rows:
            pred = dc_model.predict(row.home_team_id, row.away_team_id, league_id)
            pred_by_fixture[row.fixture_id] = pred.lines
    else:
        return []

    actual_by_fixture = {r.fixture_id: (r.home_goals, r.away_goals) for r in test_rows}
    picks = []
    for fixture_id, lines in pred_by_fixture.items():
        if fixture_id not in actual_by_fixture:
            continue
        hg, ag = actual_by_fixture[fixture_id]
        odds = load_btts_odds(conn, fixture_id)
        yes_o, no_o = odds.get("Yes"), odds.get("No")
        if yes_o and yes_o["n_bookmakers"] >= MIN_BOOKMAKERS:
            ev = lines.p_btts * yes_o["odds"] - 1.0
            if ev > 0:
                gano = hg >= 1 and ag >= 1
                picks.append({"lado": "Yes", "profit": (yes_o["odds"] - 1.0) if gano else -1.0})
        if no_o and no_o["n_bookmakers"] >= MIN_BOOKMAKERS:
            ev = lines.p_btts_no * no_o["odds"] - 1.0
            if ev > 0:
                gano = not (hg >= 1 and ag >= 1)
                picks.append({"lado": "No", "profit": (no_o["odds"] - 1.0) if gano else -1.0})
    return picks


def summarize(picks: list[dict]) -> tuple[int, float | None]:
    if not picks:
        return 0, None
    n = len(picks)
    return n, sum(p["profit"] for p in picks) / n * 100


def main() -> None:
    conn = duckdb.connect(DB_PATH, read_only=True)

    for league_id in LEAGUE_IDS:
        try:
            manifest = load_manifest(league_id)
        except Exception as exc:
            print(f"\n=== liga {league_id}: no se pudo cargar manifest ({exc}), se salta ===")
            continue

        print(f"\n=== liga {league_id} (modelo propio: {manifest['markets']['goals']['model']}) ===")
        for cutoff_str, test_end_str, label in WINDOWS:
            cutoff = datetime.strptime(cutoff_str, "%Y-%m-%d")
            test_end = datetime.strptime(test_end_str, "%Y-%m-%d")
            picks = run_window_for_league(conn, league_id, manifest, cutoff, test_end)

            yes = [p for p in picks if p["lado"] == "Yes"]
            no = [p for p in picks if p["lado"] == "No"]
            ny, ry = summarize(yes)
            nn, rn = summarize(no)
            ry_s = f"{ry:+.2f}%" if ry is not None else "  -  "
            rn_s = f"{rn:+.2f}%" if rn is not None else "  -  "
            print(f"  {label} ({cutoff_str}->{test_end_str}): Yes n={ny:>4} roi={ry_s:>8}   No n={nn:>4} roi={rn_s:>8}")

            Path("picks_log").joinpath(f"backtest_historico_btts_{league_id}_{label}.json").write_text(
                json.dumps({"league_id": league_id, "picks": picks}, default=str), encoding="utf-8",
            )


if __name__ == "__main__":
    main()
