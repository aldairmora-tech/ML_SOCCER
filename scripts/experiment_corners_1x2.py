"""Experimento 2026-10-28: mercado Corners 1X2 (market_id=269 en `odds`)
-- quien gana el conteo de corners (Home/Draw/Away), NUNCA antes probado
en este proyecto (solo se exploro Corners Over/Under). Reusa el modelo de
corners YA EN PRODUCCION para la liga (LightGBM-NB, mismo half-life/alpha
del manifest) y deriva P(home_corners>away_corners), P(empate),
P(away>home) de la MISMA matriz conjunta NB que ya se usa para
Over/Under -- ningun modelo nuevo, solo un mercado nuevo sobre el modelo
existente.

Uso:
    python scripts/experiment_corners_1x2.py --league-id 345
"""

from __future__ import annotations

import argparse
from datetime import datetime

import duckdb

from models.count_dispersion import estimate_alpha_method_of_moments
from models.count_lines import build_count_matrix
from models.count_model import CountModel, CountModelConfig
from scripts.clean_league_data import load_clean_fixtures
from scripts.predict_per_league import load_manifest
from scripts.train_corners_single_league import CORNERS_FEATURE_NAMES, build_corners_rows
from scripts.train_goals_single_league import to_target_rows

REPO_ROOT_DB = "data/football.duckdb"
CORNERS_1X2_MARKET_ID = 269
MIN_BOOKMAKERS = 3

WINDOWS = [
    ("2019-10-24", "2021-10-24", "W0"),
    ("2021-10-24", "2023-10-24", "W1"),
    ("2023-10-24", "2025-10-24", "W2"),
]


def load_corners_1x2_odds(conn, fixture_id: int) -> dict[str, dict]:
    rows = conn.execute(
        "SELECT label, avg(value), count(DISTINCT bookmaker_id) FROM odds "
        "WHERE fixture_id = ? AND market_id = ? GROUP BY 1",
        [fixture_id, CORNERS_1X2_MARKET_ID],
    ).fetchall()
    norm = {"1": "Home", "x": "Draw", "2": "Away", "home": "Home", "draw": "Draw", "away": "Away"}
    agg: dict[str, list[tuple[float, int]]] = {}
    for label, avg_odds, n_books in rows:
        cls = norm.get(label.strip().lower())
        if cls is None:
            continue
        agg.setdefault(cls, []).append((float(avg_odds), int(n_books)))
    out = {}
    for cls, variants in agg.items():
        total_books = sum(n for _, n in variants)
        if total_books == 0:
            continue
        out[cls] = {"odds": sum(o * n for o, n in variants) / total_books, "n_bookmakers": total_books}
    return out


def pmf_matrix_probs(matrix) -> tuple[float, float, float]:
    n = len(matrix)
    p_home = sum(matrix[i][j] for i in range(n) for j in range(n) if i > j)
    p_draw = sum(matrix[i][i] for i in range(n))
    p_away = sum(matrix[i][j] for i in range(n) for j in range(n) if i < j)
    return p_home, p_draw, p_away


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--league-id", type=int, required=True)
    parser.add_argument("--min-season", default=None)
    parser.add_argument("--exclude-season", action="append", default=[])
    args = parser.parse_args()

    conn = duckdb.connect(REPO_ROOT_DB, read_only=True)
    manifest = load_manifest(args.league_id)
    c_cfg = manifest["markets"]["corners"]
    half_life = c_cfg["corners_form_half_life_days"]
    alpha_prod = c_cfg["alpha"]

    df = load_clean_fixtures(conn, league_id=args.league_id, min_season=args.min_season, exclude_seasons=args.exclude_season)
    target_rows = sorted(to_target_rows(df), key=lambda r: (r.starting_at, r.fixture_id))
    print(f"Corners 1X2 -- liga {args.league_id}, modelo=lightgbm_nb (half_life={half_life}) ({len(target_rows)} partidos)")

    rows = build_corners_rows(conn, target_rows, args.league_id, corners_form_half_life_days=half_life, include_trailing=(c_cfg.get("trailing_reaction", False)))
    rows.sort(key=lambda r: (r.starting_at, r.fixture_id))
    actual_corners = {}
    # necesitamos corners reales por fixture/team -- ya estan en CountFeatureRow.value
    value_by_key = {(r.fixture_id, r.is_home): r.value for r in rows}

    for cutoff_str, test_end_str, label in WINDOWS:
        cutoff = datetime.strptime(cutoff_str, "%Y-%m-%d")
        test_end = datetime.strptime(test_end_str, "%Y-%m-%d")
        train = [r for r in rows if r.starting_at <= cutoff]
        block = [r for r in rows if cutoff < r.starting_at <= test_end]
        if len(block) < 20 or len(train) < 100:
            print(f"  {label}: muy pocas filas, se salta")
            continue

        model = CountModel(tuple(c_cfg["feature_names"]))
        model.fit(train)
        train_mu = model.predict_batch([r.features for r in train])
        alpha = estimate_alpha_method_of_moments([float(r.value) for r in train], train_mu)
        block_mu = model.predict_batch([r.features for r in block])
        mu_by_key = {(r.fixture_id, r.is_home): mu for r, mu in zip(block, block_mu)}

        fixture_ids = {r.fixture_id for r in block}
        picks = []
        for fixture_id in fixture_ids:
            mu_h, mu_a = mu_by_key.get((fixture_id, True)), mu_by_key.get((fixture_id, False))
            val_h, val_a = value_by_key.get((fixture_id, True)), value_by_key.get((fixture_id, False))
            if mu_h is None or mu_a is None or val_h is None or val_a is None:
                continue
            matrix = build_count_matrix(mu_h, alpha, mu_a, alpha, max_count=25)
            p_home, p_draw, p_away = pmf_matrix_probs(matrix)
            odds = load_corners_1x2_odds(conn, fixture_id)
            probs = {"Home": p_home, "Draw": p_draw, "Away": p_away}
            outcome = {"Home": val_h > val_a, "Draw": val_h == val_a, "Away": val_h < val_a}
            for cls in ("Home", "Draw", "Away"):
                o = odds.get(cls)
                if o is None or o["n_bookmakers"] < MIN_BOOKMAKERS:
                    continue
                ev = probs[cls] * o["odds"] - 1.0
                if ev > 0:
                    profit = (o["odds"] - 1.0) if outcome[cls] else -1.0
                    picks.append({"clase": cls, "profit": profit})

        if not picks:
            print(f"  {label}: 0 picks EV>0  (alpha={alpha:.3f})")
            continue
        n = len(picks)
        profit = sum(p["profit"] for p in picks)
        print(f"  {label}: TOTAL n={n:>5} roi={profit/n*100:>+7.2f}%  (profit={profit:+.2f}u, alpha={alpha:.3f})")
        for cls in ("Home", "Draw", "Away"):
            sub = [p for p in picks if p["clase"] == cls]
            if sub:
                pn, pp = len(sub), sum(p["profit"] for p in sub)
                print(f"      {cls:<5} n={pn:>5} roi={pp/pn*100:>+7.2f}%")


if __name__ == "__main__":
    main()
