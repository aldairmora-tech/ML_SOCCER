"""Experimento 2026-10-28: ENSAMBLE de los 2 modelos de goles ya probados
para Goals O/U en Besta deild/Iceland (345) -- team_poisson (produccion
actual) + LightGBM-NB2 (scripts/experiment_goals_lgbm_nb.py) -- en vez de
una arquitectura nueva. Blend lineal de probabilidad: p_over_blend =
w*p_over_lgbm + (1-w)*p_over_poisson, para w en una grilla; evalua EV>0
contra las mismas cuotas reales de Goals O/U, mismas 3 ventanas disjuntas.

Motivacion: team_poisson y LightGBM-NB2 chocan con la MISMA pared en W1
(2021-23) pero con errores presumiblemente distintos (parametrico vs
boosting) -- un blend puede reducir varianza sin necesitar mas datos,
incluso si ninguno de los 2 solo tiene edge.

Uso:
    python scripts/experiment_goals_ensemble.py --league-id 345
"""

from __future__ import annotations

import argparse
from datetime import datetime

import duckdb

from models.baselines import TeamMeanPoisson, TeamMeanPoissonConfig
from models.count_lines import build_count_matrix, derive_count_lines_from_matrix
from models.count_model import CountModel, CountModelConfig
from scripts.clean_league_data import load_clean_fixtures
from scripts.experiment_goals_lgbm_nb import BASE_FEATURE_NAMES, LGBM_PRESETS, build_feature_tables_v2, build_goals_count_rows
from scripts.experiment_goals_over_under import GOAL_LINES, MIN_BOOKMAKERS, load_goals_ou_odds
from scripts.predict_per_league import load_manifest
from scripts.train_goals_single_league import to_target_rows

REPO_ROOT_DB = "data/football.duckdb"
WEIGHTS = [0.0, 0.1, 0.25, 0.35, 0.5, 0.65, 0.75, 0.9, 1.0]

WINDOWS = [
    ("2019-10-24", "2021-10-24", "W0"),
    ("2021-10-24", "2023-10-24", "W1"),
    ("2023-10-24", "2025-10-24", "W2"),
]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--league-id", type=int, required=True)
    parser.add_argument("--min-season", default=None)
    parser.add_argument("--exclude-season", action="append", default=[])
    parser.add_argument("--half-life", type=float, default=60.0)
    parser.add_argument("--lgbm-preset", choices=list(LGBM_PRESETS), default="reg")
    args = parser.parse_args()

    conn = duckdb.connect(REPO_ROOT_DB, read_only=True)
    manifest = load_manifest(args.league_id)
    df = load_clean_fixtures(conn, league_id=args.league_id, min_season=args.min_season, exclude_seasons=args.exclude_season)
    target_rows = sorted(to_target_rows(df), key=lambda r: (r.starting_at, r.fixture_id))
    print(f"Ensamble team_poisson + LightGBM-NB2(hl={args.half_life}, preset={args.lgbm_preset}) -- liga {args.league_id} ({len(target_rows)} partidos)")

    feature_tables = build_feature_tables_v2(conn, target_rows, args.league_id, args.half_life, None)
    count_rows = build_goals_count_rows(target_rows, args.league_id, feature_tables, None)
    count_rows.sort(key=lambda r: (r.starting_at, r.fixture_id))

    g_cfg = manifest["markets"]["goals"]
    assert g_cfg["model"] == "team_poisson", f"este experimento asume team_poisson, liga tiene {g_cfg['model']}"

    detailed_picks_by_weight: dict = {}
    for cutoff_str, test_end_str, label in WINDOWS:
        cutoff = datetime.strptime(cutoff_str, "%Y-%m-%d")
        test_end = datetime.strptime(test_end_str, "%Y-%m-%d")

        # --- team_poisson: online update, predice todo lo > cutoff ---
        tp_config = TeamMeanPoissonConfig(**g_cfg["config"])
        tp_model = TeamMeanPoisson(tp_config)
        poisson_lines_by_fixture = {}
        for row in target_rows:
            if cutoff < row.starting_at <= test_end:
                pred = tp_model.predict(row.home_team_id, row.away_team_id, row.league_id, row.starting_at)
                poisson_lines_by_fixture[row.fixture_id] = pred.lines
            tp_model.update(row)

        # --- LightGBM-NB2: train <= cutoff, predice bloque ---
        train = [r for r in count_rows if r.starting_at <= cutoff]
        block = [r for r in count_rows if cutoff < r.starting_at <= test_end]
        if len(block) < 20 or len(train) < 100:
            print(f"  {label}: muy pocas filas, se salta")
            continue
        model = CountModel(BASE_FEATURE_NAMES, CountModelConfig(lgbm_params=LGBM_PRESETS[args.lgbm_preset]))
        model.fit(train)
        from models.count_dispersion import estimate_alpha_method_of_moments
        train_mu = model.predict_batch([r.features for r in train])
        alpha = estimate_alpha_method_of_moments([float(r.value) for r in train], train_mu)
        block_mu = model.predict_batch([r.features for r in block])
        mu_by_key = {(r.fixture_id, r.is_home): mu for r, mu in zip(block, block_mu)}
        value_by_key = {(r.fixture_id, r.is_home): r.value for r in block}

        actual_by_fixture = {r.fixture_id: value_by_key[(r.fixture_id, True)] + value_by_key[(r.fixture_id, False)]
                              for r in block if (r.fixture_id, True) in value_by_key and (r.fixture_id, False) in value_by_key}

        common_fixtures = set(poisson_lines_by_fixture.keys()) & set(actual_by_fixture.keys())

        per_fixture_probs = {}
        for fixture_id in common_fixtures:
            mu_h, mu_a = mu_by_key.get((fixture_id, True)), mu_by_key.get((fixture_id, False))
            if mu_h is None or mu_a is None:
                continue
            lgbm_matrix = build_count_matrix(mu_h, alpha, mu_a, alpha, max_count=10)
            lgbm_lines = derive_count_lines_from_matrix(lgbm_matrix, GOAL_LINES, [])
            poisson_lines = poisson_lines_by_fixture[fixture_id]
            per_fixture_probs[fixture_id] = {
                line: (poisson_lines.total_over[line], lgbm_lines.total_over[line]) for line in GOAL_LINES
            }

        odds_by_fixture = {fid: load_goals_ou_odds(conn, fid) for fid in per_fixture_probs}

        results_by_weight = {}
        detailed_picks_by_weight.setdefault(label, {})
        for w in WEIGHTS:
            picks = []
            for fixture_id, line_probs in per_fixture_probs.items():
                actual_total = actual_by_fixture[fixture_id]
                odds_lines = odds_by_fixture[fixture_id]
                for line in GOAL_LINES:
                    o = odds_lines.get(line)
                    if o is None:
                        continue
                    p_poisson, p_lgbm = line_probs[line]
                    p_over = w * p_lgbm + (1 - w) * p_poisson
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
            detailed_picks_by_weight[label][w] = picks
            if picks:
                n = len(picks)
                roi = sum(p["profit"] for p in picks) / n * 100
                results_by_weight[w] = (n, roi)
            else:
                results_by_weight[w] = (0, None)

        print(f"  {label}:")
        for w in WEIGHTS:
            n, roi = results_by_weight[w]
            tag = "puro Poisson" if w == 0.0 else ("puro LightGBM" if w == 1.0 else "")
            roi_str = f"{roi:+.2f}%" if roi is not None else "--"
            print(f"      w_lgbm={w:.2f}  n={n:>5}  roi={roi_str:>8}  {tag}")

    import json
    from pathlib import Path
    out_path = Path(__file__).resolve().parents[1] / "picks_log" / f"ensemble_goals_{args.league_id}.json"
    with open(out_path, "w") as f:
        json.dump(detailed_picks_by_weight, f, indent=2)
    print(f"\nGuardado detalle de picks: {out_path}")


if __name__ == "__main__":
    main()
