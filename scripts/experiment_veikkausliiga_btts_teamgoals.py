"""Experimento 2026-10-27: Veikkausliiga/292, 3 mercados que el modelo de
goles YA calcula (models/score_lines.py: GoalLines.p_btts, .home_over,
.away_over) pero que NUNCA se usaron en todo el proyecto -- ni en
produccion ni en ningun backtest:
  - BTTS (market_id=14, "Both Teams To Score", Si/No)
  - Goles del equipo local Over/Under (market_id=20)
  - Goles del equipo visitante Over/Under (market_id=21)
Los 3 tienen buena cobertura de cuotas para esta liga (1617/1470/1470
fixtures). Usa el modelo team_poisson de produccion (half_life=180) en
las 3 ventanas disjuntas de siempre.

Uso:
    python scripts/experiment_veikkausliiga_btts_teamgoals.py
"""

from datetime import datetime

import duckdb

from models.baselines import TeamMeanPoisson, TeamMeanPoissonConfig
from scripts.clean_league_data import load_clean_fixtures
from scripts.experiment_goals_over_under import MIN_BOOKMAKERS, WINDOWS
from scripts.predict_per_league import load_manifest
from scripts.train_goals_single_league import to_target_rows

LEAGUE_ID = 292
HOME_AWAY_LINES = [0.5, 1.5, 2.5, 3.5]


def load_btts_odds(conn, fixture_id: int) -> dict:
    rows = conn.execute(
        "SELECT label, avg(value), count(DISTINCT bookmaker_id) FROM odds "
        "WHERE fixture_id = ? AND market_id = 14 AND label IN ('Yes','No') GROUP BY 1",
        [fixture_id],
    ).fetchall()
    return {label: {"odds": float(avg_odds), "n_bookmakers": int(n)} for label, avg_odds, n in rows}


def load_team_goals_odds(conn, fixture_id: int, market_id: int, lines: list[float]) -> dict:
    line_strs = {f"{line:g}": line for line in lines}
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


def run_window(conn, manifest, cutoff, test_end, label):
    dw = manifest["data_window"]
    df = load_clean_fixtures(conn, league_id=LEAGUE_ID, min_season=dw["min_season"], exclude_seasons=dw["excluded_seasons"])
    target_rows = sorted(to_target_rows(df), key=lambda r: (r.starting_at, r.fixture_id))
    train_rows = [r for r in target_rows if r.starting_at <= cutoff]
    test_rows = [r for r in target_rows if r.starting_at > cutoff and r.starting_at <= test_end]
    if len(test_rows) < 10 or len(train_rows) < 50:
        print(f"  {label}: muy pocos partidos, se salta")
        return

    g_cfg = manifest["markets"]["goals"]
    tp_config = TeamMeanPoissonConfig(**g_cfg["config"])
    tp_model = TeamMeanPoisson(tp_config)
    pred_by_fixture = {}
    for row in target_rows:
        if row.starting_at > cutoff:
            pred = tp_model.predict(row.home_team_id, row.away_team_id, row.league_id, row.starting_at)
            pred_by_fixture[row.fixture_id] = pred.lines
        tp_model.update(row)

    actual_by_fixture = {r.fixture_id: (r.home_goals, r.away_goals) for r in test_rows}

    btts_picks, home_picks, away_picks = [], [], []
    for row in test_rows:
        lines = pred_by_fixture.get(row.fixture_id)
        if lines is None:
            continue
        hg, ag = actual_by_fixture[row.fixture_id]

        btts_odds = load_btts_odds(conn, row.fixture_id)
        yes_o, no_o = btts_odds.get("Yes"), btts_odds.get("No")
        if yes_o and yes_o["n_bookmakers"] >= MIN_BOOKMAKERS:
            ev = lines.p_btts * yes_o["odds"] - 1.0
            if ev > 0:
                gano = hg >= 1 and ag >= 1
                btts_picks.append({"lado": "Yes", "profit": (yes_o["odds"] - 1.0) if gano else -1.0})
        if no_o and no_o["n_bookmakers"] >= MIN_BOOKMAKERS:
            ev = lines.p_btts_no * no_o["odds"] - 1.0
            if ev > 0:
                gano = not (hg >= 1 and ag >= 1)
                btts_picks.append({"lado": "No", "profit": (no_o["odds"] - 1.0) if gano else -1.0})

        home_odds = load_team_goals_odds(conn, row.fixture_id, 20, HOME_AWAY_LINES)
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

        away_odds = load_team_goals_odds(conn, row.fixture_id, 21, HOME_AWAY_LINES)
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

    print(f"  {label}:")
    for name, picks in (("BTTS", btts_picks), ("Home Goals O/U", home_picks), ("Away Goals O/U", away_picks)):
        if not picks:
            print(f"      {name:<16} 0 picks EV>0")
            continue
        n = len(picks)
        profit = sum(p["profit"] for p in picks)
        print(f"      {name:<16} n={n:>5} roi={profit/n*100:>+7.2f}%")
        for lado in set(p["lado"] for p in picks):
            sub = [p for p in picks if p["lado"] == lado]
            pn, pp = len(sub), sum(p["profit"] for p in sub)
            print(f"         {lado:<6} n={pn:>5} roi={pp/pn*100:>+7.2f}%")


def main():
    conn = duckdb.connect("data/football.duckdb", read_only=True)
    manifest = load_manifest(LEAGUE_ID)
    for cutoff_str, test_end_str, label in WINDOWS:
        cutoff = datetime.strptime(cutoff_str, "%Y-%m-%d")
        test_end = datetime.strptime(test_end_str, "%Y-%m-%d")
        run_window(conn, manifest, cutoff, test_end, f"{label} ({cutoff_str}->{test_end_str})")


if __name__ == "__main__":
    main()
