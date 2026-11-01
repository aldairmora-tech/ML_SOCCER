"""Experimento 2026-10-28: mercado Doble Oportunidad (Double Chance,
market_id=2 en `odds`) para GOLES -- 1X (gana o empata el local), 12
(gana cualquiera, no hay empate), X2 (gana o empata el visitante). NUNCA
antes explorado en este proyecto (solo 1X2 puro, descontinuado
globalmente desde 2026-10-26 por el mal resultado real en vivo). Doble
Oportunidad es un mercado DISTINTO con cuotas propias (no solo 1X2
reempaquetado) -- puede tener un margen de casa distinto y, por lo
tanto, EV propio, incluso si el 1X2 puro no lo tenia.

Las etiquetas de `odds.label` para este mercado vienen en 2 formatos
segun la casa de apuestas: genericas ("Home/Draw", "Draw/Away",
"Home/Away") o con nombres de equipo ("Stjarnan or Draw"). Este script
soporta ambos.

Probabilidad del modelo: reusa team_poisson (el modelo de goles ya en
produccion para esta liga) -- P(1X) = p_home + p_draw, P(12) = p_home +
p_away, P(X2) = p_draw + p_away.

Uso:
    python scripts/experiment_goals_doublechance.py --league-id 345
"""

from __future__ import annotations

import argparse
from datetime import datetime

import duckdb

from models.baselines import TeamMeanPoisson, TeamMeanPoissonConfig
from scripts.clean_league_data import load_clean_fixtures
from scripts.predict_per_league import load_manifest
from scripts.train_goals_single_league import to_target_rows

REPO_ROOT_DB = "data/football.duckdb"
DOUBLE_CHANCE_MARKET_ID = 2
MIN_BOOKMAKERS = 3

WINDOWS = [
    ("2019-10-24", "2021-10-24", "W0"),
    ("2021-10-24", "2023-10-24", "W1"),
    ("2023-10-24", "2025-10-24", "W2"),
]


def load_team_names(conn) -> dict[int, str]:
    rows = conn.execute("SELECT team_id, name FROM teams").fetchall()
    return {tid: name for tid, name in rows}


def classify_label(label: str, home_name: str, away_name: str) -> str | None:
    low = label.lower()
    if low in ("home/draw",):
        return "1X"
    if low in ("draw/away",):
        return "X2"
    if low in ("home/away",):
        return "12"
    has_draw = "draw" in low
    has_home = home_name.lower() in low
    has_away = away_name.lower() in low
    if has_draw and has_home and not has_away:
        return "1X"
    if has_draw and has_away and not has_home:
        return "X2"
    if has_home and has_away and not has_draw:
        return "12"
    return None


def load_doublechance_odds(conn, fixture_id: int, home_name: str, away_name: str) -> dict[str, dict]:
    rows = conn.execute(
        "SELECT label, avg(value), count(DISTINCT bookmaker_id) FROM odds "
        "WHERE fixture_id = ? AND market_id = ? GROUP BY 1",
        [fixture_id, DOUBLE_CHANCE_MARKET_ID],
    ).fetchall()
    # agrupar por clase (1X/12/X2) ponderando por n_bookmakers de cada variante de etiqueta
    agg: dict[str, list[tuple[float, int]]] = {}
    for label, avg_odds, n_books in rows:
        cls = classify_label(label, home_name, away_name)
        if cls is None:
            continue
        agg.setdefault(cls, []).append((float(avg_odds), int(n_books)))
    out = {}
    for cls, variants in agg.items():
        total_books = sum(n for _, n in variants)
        if total_books == 0:
            continue
        weighted_odds = sum(o * n for o, n in variants) / total_books
        out[cls] = {"odds": weighted_odds, "n_bookmakers": total_books}
    return out


def run_window(conn, league_id: int, manifest: dict, target_rows, team_names, cutoff: datetime, test_end: datetime, label: str):
    g_cfg = manifest["markets"]["goals"]
    if g_cfg["model"] != "team_poisson":
        print(f"  {label}: modelo '{g_cfg['model']}' no soportado aun por este experimento")
        return None
    tp_config = TeamMeanPoissonConfig(**g_cfg["config"])
    tp_model = TeamMeanPoisson(tp_config)
    probs_by_fixture = {}
    rows_in_block = []
    for row in target_rows:
        if cutoff < row.starting_at <= test_end:
            pred = tp_model.predict(row.home_team_id, row.away_team_id, row.league_id, row.starting_at)
            probs_by_fixture[row.fixture_id] = {
                "1X": pred.lines.p_home_win + pred.lines.p_draw,
                "12": pred.lines.p_home_win + pred.lines.p_away,
                "X2": pred.lines.p_draw + pred.lines.p_away,
            }
            rows_in_block.append(row)
        tp_model.update(row)

    picks = []
    for row in rows_in_block:
        fixture_id = row.fixture_id
        home_name = team_names.get(row.home_team_id, "")
        away_name = team_names.get(row.away_team_id, "")
        if not home_name or not away_name:
            continue
        odds = load_doublechance_odds(conn, fixture_id, home_name, away_name)
        if not odds:
            continue
        probs = probs_by_fixture[fixture_id]
        actual_home_win = row.home_goals > row.away_goals
        actual_draw = row.home_goals == row.away_goals
        actual_away_win = row.home_goals < row.away_goals
        outcome = {
            "1X": actual_home_win or actual_draw,
            "12": actual_home_win or actual_away_win,
            "X2": actual_draw or actual_away_win,
        }
        for cls in ("1X", "12", "X2"):
            o = odds.get(cls)
            if o is None or o["n_bookmakers"] < MIN_BOOKMAKERS:
                continue
            ev = probs[cls] * o["odds"] - 1.0
            if ev > 0:
                profit = (o["odds"] - 1.0) if outcome[cls] else -1.0
                picks.append({"clase": cls, "profit": profit})

    if not picks:
        print(f"  {label}: 0 picks EV>0")
        return picks
    n = len(picks)
    profit = sum(p["profit"] for p in picks)
    print(f"  {label}: TOTAL n={n:>5} roi={profit/n*100:>+7.2f}%  (profit={profit:+.2f}u)")
    for cls in ("1X", "12", "X2"):
        sub = [p for p in picks if p["clase"] == cls]
        if sub:
            pn, pp = len(sub), sum(p["profit"] for p in sub)
            print(f"      {cls:<4} n={pn:>5} roi={pp/pn*100:>+7.2f}%")
    return picks


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--league-id", type=int, required=True)
    parser.add_argument("--min-season", default=None)
    parser.add_argument("--exclude-season", action="append", default=[])
    args = parser.parse_args()

    conn = duckdb.connect(REPO_ROOT_DB, read_only=True)
    manifest = load_manifest(args.league_id)
    df = load_clean_fixtures(conn, league_id=args.league_id, min_season=args.min_season, exclude_seasons=args.exclude_season)
    target_rows = sorted(to_target_rows(df), key=lambda r: (r.starting_at, r.fixture_id))
    team_names = load_team_names(conn)
    print(f"Doble Oportunidad (1X/12/X2) -- liga {args.league_id}, modelo={manifest['markets']['goals']['model']} ({len(target_rows)} partidos)")

    for cutoff_str, test_end_str, label in WINDOWS:
        cutoff = datetime.strptime(cutoff_str, "%Y-%m-%d")
        test_end = datetime.strptime(test_end_str, "%Y-%m-%d")
        run_window(conn, args.league_id, manifest, target_rows, team_names, cutoff, test_end, f"{label} ({cutoff_str}->{test_end_str})")


if __name__ == "__main__":
    main()
