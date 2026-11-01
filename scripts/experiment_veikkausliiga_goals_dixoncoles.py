"""Experimento 2026-10-27: Veikkausliiga/292 usa `team_poisson` en
produccion (goles de local/visitante independientes). El barrido de
half-life para Goals Over/Under (scripts/experiment_goals_ou_halflife_sweep.py)
fue negativo en las 8 half-lives y las 3 ventanas sin excepcion -- indicio
de que el problema es estructural (team_poisson no modela la correlacion
de marcadores bajos), no un parametro mal puesto. Esto prueba Dixon-Coles
(con correccion rho/tau para marcadores bajos) para esta liga, SOLO para
este experimento -- no toca la produccion de 1X2 de esta liga, que ya
esta apagada globalmente.

Uso:
    python scripts/experiment_veikkausliiga_goals_dixoncoles.py
"""

from datetime import datetime

import duckdb

from models.dixon_coles import DixonColesConfig, DixonColesModel, fit_dixon_coles
from scripts.clean_league_data import load_clean_fixtures
from scripts.experiment_goals_over_under import GOAL_LINES, MIN_BOOKMAKERS, WINDOWS, load_goals_ou_odds
from scripts.predict_per_league import load_manifest
from scripts.train_goals_single_league import to_target_rows

LEAGUE_ID = 292
DC_CONFIGS = {
    "default (xi=0.002, ha=0.27)": DixonColesConfig(),
    "xi=0.0006, ha=0.20": DixonColesConfig(xi=0.0006, home_advantage=0.20),
    "xi=0.001, ha=0.20": DixonColesConfig(xi=0.001, home_advantage=0.20),
    "xi=0.0003, ha=0.17 (como Argentina)": DixonColesConfig(xi=0.0003, home_advantage=0.17),
}


def run_window(conn, dc_config, manifest, cutoff, test_end, label):
    dw = manifest["data_window"]
    df = load_clean_fixtures(conn, league_id=LEAGUE_ID, min_season=dw["min_season"], exclude_seasons=dw["excluded_seasons"])
    target_rows = sorted(to_target_rows(df), key=lambda r: (r.starting_at, r.fixture_id))
    train_rows = [r for r in target_rows if r.starting_at <= cutoff]
    test_rows = [r for r in target_rows if r.starting_at > cutoff and r.starting_at <= test_end]
    if len(test_rows) < 10 or len(train_rows) < 50:
        print(f"  {label}: muy pocos partidos, se salta")
        return

    dc_params = fit_dixon_coles(train_rows, LEAGUE_ID, dc_config)
    dc_model = DixonColesModel(dc_config)
    dc_model._params = {LEAGUE_ID: dc_params}

    actual_by_fixture = {r.fixture_id: r.home_goals + r.away_goals for r in test_rows}
    picks = []
    for row in test_rows:
        pred = dc_model.predict(row.home_team_id, row.away_team_id, LEAGUE_ID)
        lines = pred.lines
        odds_lines = load_goals_ou_odds(conn, row.fixture_id)
        actual_total = actual_by_fixture[row.fixture_id]
        for line in GOAL_LINES:
            o = odds_lines.get(line)
            if o is None:
                continue
            p_over = lines.total_over[line]
            over_o, under_o = o.get("over"), o.get("under")
            if over_o and over_o["n_bookmakers"] >= MIN_BOOKMAKERS:
                ev = p_over * over_o["odds"] - 1.0
                if ev > 0:
                    gano = actual_total > line
                    picks.append({"linea": line, "lado": "Over", "profit": (over_o["odds"] - 1.0) if gano else -1.0})
            if under_o and under_o["n_bookmakers"] >= MIN_BOOKMAKERS:
                ev = (1.0 - p_over) * under_o["odds"] - 1.0
                if ev > 0:
                    gano = actual_total < line
                    picks.append({"linea": line, "lado": "Under", "profit": (under_o["odds"] - 1.0) if gano else -1.0})

    if not picks:
        print(f"  {label}: 0 picks EV>0")
        return
    n = len(picks)
    profit = sum(p["profit"] for p in picks)
    print(f"  {label}: TOTAL n={n:>5} roi={profit/n*100:>+7.2f}%")
    for lado in ("Over", "Under"):
        sub = [p for p in picks if p["lado"] == lado]
        if sub:
            pn, pp = len(sub), sum(p["profit"] for p in sub)
            print(f"      {lado:<6} n={pn:>5} roi={pp/pn*100:>+7.2f}%")


def main():
    conn = duckdb.connect("data/football.duckdb", read_only=True)
    manifest = load_manifest(LEAGUE_ID)
    for name, dc_config in DC_CONFIGS.items():
        print(f"\n{'='*78}\nDixon-Coles {name}\n{'='*78}")
        for cutoff_str, test_end_str, label in WINDOWS:
            cutoff = datetime.strptime(cutoff_str, "%Y-%m-%d")
            test_end = datetime.strptime(test_end_str, "%Y-%m-%d")
            run_window(conn, dc_config, manifest, cutoff, test_end, f"{label} ({cutoff_str}->{test_end_str})")


if __name__ == "__main__":
    main()
