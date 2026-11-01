"""Experimento 2026-10-27: mercado Goals Over/Under (market_id=80 en
`odds`, "Goals Over/Under"), NUNCA explorado en este proyecto -- el
pipeline de picks (scripts/generate_picks_per_league.py) solo usa el
modelo de goles para 1X2 (p_home_win/p_draw/p_away_win), descartando
`lines.total_over` que el mismo modelo YA calcula (ver
models/score_lines.py, lineas estandar 0.5/1.5/2.5/3.5/4.5/5.5) y que
scripts/backtest_historical_roi_v1.py tambien descarta silenciosamente
(linea ~428, solo copia p_home_win/p_draw/p_away_win a pred_block).
market_id=80 es ademas el mercado con MAS volumen de cuotas de toda la
base (19.5M filas), mucho mas liquido que Corners o Cards.

Reusa la misma logica walk-forward sin leakage que el harness principal
(TeamMeanPoisson o Dixon-Coles segun el manifest de la liga) pero
evaluando EV>0 contra las cuotas reales de Goals O/U, en las mismas 3
ventanas disjuntas usadas en todo el proyecto.

Uso:
    python scripts/experiment_goals_over_under.py --league-id 292
"""

from __future__ import annotations

import argparse
from datetime import datetime

import duckdb

from models.baselines import TeamMeanPoisson, TeamMeanPoissonConfig
from models.dixon_coles import DixonColesConfig, DixonColesModel, fit_dixon_coles
from scripts.clean_league_data import load_clean_fixtures
from scripts.predict_per_league import load_manifest
from scripts.train_goals_single_league import to_target_rows

REPO_ROOT_DB = "data/football.duckdb"
GOALS_OU_MARKET_ID = 80
GOAL_LINES = [0.5, 1.5, 2.5, 3.5, 4.5, 5.5]
MIN_BOOKMAKERS = 3

WINDOWS = [
    ("2019-10-24", "2021-10-24", "W0"),
    ("2021-10-24", "2023-10-24", "W1"),
    ("2023-10-24", "2025-10-24", "W2"),
]


def load_goals_ou_odds(conn, fixture_id: int) -> dict:
    line_strs = {f"{line:g}": line for line in GOAL_LINES}
    rows = conn.execute(
        "SELECT total, label, avg(value), count(DISTINCT bookmaker_id) FROM odds "
        "WHERE fixture_id = ? AND market_id = ? AND label IN ('Over','Under') GROUP BY 1, 2",
        [fixture_id, GOALS_OU_MARKET_ID],
    ).fetchall()
    out: dict[float, dict] = {}
    for total_str, label, avg_odds, n_books in rows:
        line = line_strs.get(total_str)
        if line is None:
            continue
        out.setdefault(line, {})[label.lower()] = {"odds": float(avg_odds), "n_bookmakers": int(n_books)}
    return out


def run_window(conn, league_id: int, manifest: dict, cutoff: datetime, test_end: datetime, label: str, half_life_override: float | None = None) -> None:
    dw = manifest["data_window"]
    df = load_clean_fixtures(conn, league_id=league_id, min_season=dw["min_season"], exclude_seasons=dw["excluded_seasons"])
    target_rows = sorted(to_target_rows(df), key=lambda r: (r.starting_at, r.fixture_id))
    train_rows = [r for r in target_rows if r.starting_at <= cutoff]
    test_rows = [r for r in target_rows if r.starting_at > cutoff and r.starting_at <= test_end]
    if len(test_rows) < 10 or len(train_rows) < 50:
        print(f"  {label}: muy pocos partidos (train={len(train_rows)} test={len(test_rows)}), se salta")
        return

    g_cfg = manifest["markets"]["goals"]
    goals_pred_by_fixture: dict[int, object] = {}
    if g_cfg["model"] == "team_poisson":
        tp_cfg_dict = dict(g_cfg["config"])
        if half_life_override is not None:
            tp_cfg_dict["half_life_days"] = half_life_override
        tp_config = TeamMeanPoissonConfig(**tp_cfg_dict)
        tp_model = TeamMeanPoisson(tp_config)
        for row in target_rows:
            if row.starting_at > cutoff:
                pred = tp_model.predict(row.home_team_id, row.away_team_id, row.league_id, row.starting_at)
                goals_pred_by_fixture[row.fixture_id] = pred.lines
            tp_model.update(row)
    elif g_cfg["model"] == "dixon_coles":
        dc_config = DixonColesConfig(**g_cfg["config"])
        dc_params = fit_dixon_coles(train_rows, league_id, dc_config)
        dc_model = DixonColesModel(dc_config)
        dc_model._params = {league_id: dc_params}
        for row in test_rows:
            pred = dc_model.predict(row.home_team_id, row.away_team_id, league_id)
            goals_pred_by_fixture[row.fixture_id] = pred.lines
    else:
        print(f"  {label}: modelo de goles '{g_cfg['model']}' no soportado por este experimento, se salta")
        return

    actual_by_fixture = {r.fixture_id: r.home_goals + r.away_goals for r in test_rows}

    picks = []
    for fixture_id, lines in goals_pred_by_fixture.items():
        if fixture_id not in actual_by_fixture:
            continue
        odds_lines = load_goals_ou_odds(conn, fixture_id)
        actual_total = actual_by_fixture[fixture_id]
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
                    profit = (over_o["odds"] - 1.0) if gano else -1.0
                    picks.append({"linea": line, "lado": "Over", "profit": profit})
            if under_o and under_o["n_bookmakers"] >= MIN_BOOKMAKERS:
                ev = (1.0 - p_over) * under_o["odds"] - 1.0
                if ev > 0:
                    gano = actual_total < line
                    profit = (under_o["odds"] - 1.0) if gano else -1.0
                    picks.append({"linea": line, "lado": "Under", "profit": profit})

    if not picks:
        print(f"  {label}: 0 picks EV>0")
        return picks
    n = len(picks)
    profit = sum(p["profit"] for p in picks)
    print(f"  {label}: TOTAL n={n:>5} roi={profit/n*100:>+7.2f}%  (profit={profit:+.2f}u)")
    for lado in ("Over", "Under"):
        sub = [p for p in picks if p["lado"] == lado]
        if sub:
            pn, pp = len(sub), sum(p["profit"] for p in sub)
            print(f"      {lado:<6} n={pn:>5} roi={pp/pn*100:>+7.2f}%")
        for line in GOAL_LINES:
            subl = [p for p in sub if p["linea"] == line]
            if len(subl) >= 20:
                ln, lp = len(subl), sum(p["profit"] for p in subl)
                print(f"         linea {line}: n={ln:>4} roi={lp/ln*100:>+7.2f}%")
    return picks


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--league-id", type=int, required=True)
    parser.add_argument("--half-life", type=float, default=None, help="Sobreescribe half_life_days del modelo team_poisson (ignorado para dixon_coles)")
    args = parser.parse_args()

    conn = duckdb.connect(REPO_ROOT_DB, read_only=True)
    manifest = load_manifest(args.league_id)
    hl_note = f" (half_life override={args.half_life})" if args.half_life is not None else ""
    print(f"Goals Over/Under -- liga {args.league_id}, modelo={manifest['markets']['goals']['model']}{hl_note}")
    for cutoff_str, test_end_str, label in WINDOWS:
        cutoff = datetime.strptime(cutoff_str, "%Y-%m-%d")
        test_end = datetime.strptime(test_end_str, "%Y-%m-%d")
        run_window(conn, args.league_id, manifest, cutoff, test_end, f"{label} ({cutoff_str}->{test_end_str})", half_life_override=args.half_life)


if __name__ == "__main__":
    main()
