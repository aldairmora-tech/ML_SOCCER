"""Escaneo de Goles de equipo local/visitante O/U (market_id=20/21),
nunca usado en produccion, en las 27 ligas que no son Veikkausliiga/292.
MISMA regla de independencia que los escaneos anteriores: cada liga con
su propio modelo/manifest, su propio archivo de picks, su propio
reporte -- nunca se agrega nada entre ligas.

Uso:
    python scripts/scan_team_goals_all_leagues.py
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
HOME_MARKET_ID = 20
AWAY_MARKET_ID = 21
HOME_AWAY_LINES = [0.5, 1.5, 2.5, 3.5]
MIN_BOOKMAKERS = 3

WINDOWS = [
    ("2019-10-24", "2021-10-24", "W0"),
    ("2021-10-24", "2023-10-24", "W1"),
    ("2023-10-24", "2025-10-24", "W2"),
]

LEAGUE_IDS = sorted(lid for lid in LEAGUE_REGISTRY if lid != 292)


def load_team_goals_odds(conn, fixture_id: int, market_id: int) -> dict:
    line_strs = {f"{line:g}": line for line in HOME_AWAY_LINES}
    rows = conn.execute(
        "SELECT total, label, avg(value), count(DISTINCT bookmaker_id) FROM odds "
        "WHERE fixture_id = ? AND market_id = ? AND label IN ('Over','Under') GROUP BY 1, 2",
        [fixture_id, market_id],
    ).fetchall()
    out: dict[float, dict] = {}
    for total_str, label, avg_odds, n_books in rows:
        line = line_strs.get(total_str)
        if line is None:
            continue
        out.setdefault(line, {})[label.lower()] = {"odds": float(avg_odds), "n_bookmakers": int(n_books)}
    return out


def run_window_for_league(conn, league_id: int, manifest: dict, cutoff: datetime, test_end: datetime) -> tuple[list[dict], list[dict]]:
    dw = manifest["data_window"]
    df = load_clean_fixtures(conn, league_id=league_id, min_season=dw["min_season"], exclude_seasons=dw["excluded_seasons"])
    target_rows = sorted(to_target_rows(df), key=lambda r: (r.starting_at, r.fixture_id))
    train_rows = [r for r in target_rows if r.starting_at <= cutoff]
    test_rows = [r for r in target_rows if r.starting_at > cutoff and r.starting_at <= test_end]
    if len(test_rows) < 10 or len(train_rows) < 50:
        return [], []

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
        return [], []

    actual_by_fixture = {r.fixture_id: (r.home_goals, r.away_goals) for r in test_rows}
    home_picks, away_picks = [], []
    for fixture_id, lines in pred_by_fixture.items():
        if fixture_id not in actual_by_fixture:
            continue
        hg, ag = actual_by_fixture[fixture_id]

        home_odds = load_team_goals_odds(conn, fixture_id, HOME_MARKET_ID)
        for line in HOME_AWAY_LINES:
            o = home_odds.get(line)
            if not o:
                continue
            p_over = lines.home_over[line]
            over_o, under_o = o.get("over"), o.get("under")
            if over_o and over_o["n_bookmakers"] >= MIN_BOOKMAKERS:
                ev = p_over * over_o["odds"] - 1.0
                if ev > 0:
                    gano = hg > line
                    home_picks.append({"linea": line, "lado": "Over", "profit": (over_o["odds"] - 1.0) if gano else -1.0})
            if under_o and under_o["n_bookmakers"] >= MIN_BOOKMAKERS:
                ev = (1.0 - p_over) * under_o["odds"] - 1.0
                if ev > 0:
                    gano = hg < line
                    home_picks.append({"linea": line, "lado": "Under", "profit": (under_o["odds"] - 1.0) if gano else -1.0})

        away_odds = load_team_goals_odds(conn, fixture_id, AWAY_MARKET_ID)
        for line in HOME_AWAY_LINES:
            o = away_odds.get(line)
            if not o:
                continue
            p_over = lines.away_over[line]
            over_o, under_o = o.get("over"), o.get("under")
            if over_o and over_o["n_bookmakers"] >= MIN_BOOKMAKERS:
                ev = p_over * over_o["odds"] - 1.0
                if ev > 0:
                    gano = ag > line
                    away_picks.append({"linea": line, "lado": "Over", "profit": (over_o["odds"] - 1.0) if gano else -1.0})
            if under_o and under_o["n_bookmakers"] >= MIN_BOOKMAKERS:
                ev = (1.0 - p_over) * under_o["odds"] - 1.0
                if ev > 0:
                    gano = ag < line
                    away_picks.append({"linea": line, "lado": "Under", "profit": (under_o["odds"] - 1.0) if gano else -1.0})

    return home_picks, away_picks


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
            home_picks, away_picks = run_window_for_league(conn, league_id, manifest, cutoff, test_end)

            nh, rh = summarize(home_picks)
            na, ra = summarize(away_picks)
            rh_s = f"{rh:+.2f}%" if rh is not None else "  -  "
            ra_s = f"{ra:+.2f}%" if ra is not None else "  -  "
            print(f"  {label} ({cutoff_str}->{test_end_str}): Home n={nh:>4} roi={rh_s:>8}   Away n={na:>4} roi={ra_s:>8}")

            Path("picks_log").joinpath(f"backtest_historico_teamgoalshome_{league_id}_{label}.json").write_text(
                json.dumps({"league_id": league_id, "picks": home_picks}, default=str), encoding="utf-8",
            )
            Path("picks_log").joinpath(f"backtest_historico_teamgoalsaway_{league_id}_{label}.json").write_text(
                json.dumps({"league_id": league_id, "picks": away_picks}, default=str), encoding="utf-8",
            )


if __name__ == "__main__":
    main()
