"""Experimento 2026-10-28: ensamble de 3 vias para Goals O/U en Besta
deild/Iceland (345) -- team_poisson + Dixon-Coles (config generica v1,
xi=0.0005/home_advantage=0.27, nunca antes probada para esta liga
pequenia -- ver pedido explicito del usuario) + LightGBM-NB2. Blend
lineal de probabilidad con pesos (w_poisson, w_dc, w_lgbm) que suman 1,
grilla de paso 0.2 (21 combinaciones), mismas 3 ventanas disjuntas,
mismas cuotas reales de Goals O/U.

Uso:
    python scripts/experiment_goals_3way_ensemble.py --league-id 345
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from itertools import product
from pathlib import Path

import duckdb

from models.baselines import TeamMeanPoisson, TeamMeanPoissonConfig
from models.count_dispersion import estimate_alpha_method_of_moments
from models.count_lines import build_count_matrix, derive_count_lines_from_matrix
from models.count_model import CountModel, CountModelConfig
from models.dixon_coles import DixonColesConfig, DixonColesModel, fit_dixon_coles
from scripts.clean_league_data import load_clean_fixtures
from scripts.experiment_goals_lgbm_nb import BASE_FEATURE_NAMES, LGBM_PRESETS, build_feature_tables_v2, build_goals_count_rows
from scripts.experiment_goals_over_under import GOAL_LINES, MIN_BOOKMAKERS, load_goals_ou_odds
from scripts.predict_per_league import load_manifest
from scripts.train_goals_single_league import to_target_rows

REPO_ROOT_DB = "data/football.duckdb"

WINDOWS = [
    ("2019-10-24", "2021-10-24", "W0"),
    ("2021-10-24", "2023-10-24", "W1"),
    ("2023-10-24", "2025-10-24", "W2"),
]

STEP = 0.2
WEIGHT_GRID = [
    (round(a, 2), round(b, 2), round(1.0 - a - b, 2))
    for a in [i * STEP for i in range(6)]
    for b in [i * STEP for i in range(6)]
    if a + b <= 1.0 + 1e-9
]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--league-id", type=int, required=True)
    parser.add_argument("--min-season", default=None)
    parser.add_argument("--exclude-season", action="append", default=[])
    parser.add_argument("--half-life", type=float, default=60.0)
    parser.add_argument("--lgbm-preset", choices=list(LGBM_PRESETS), default="reg2")
    parser.add_argument("--dc-xi", type=float, default=0.0005)
    parser.add_argument("--dc-home-advantage", type=float, default=0.27)
    args = parser.parse_args()

    conn = duckdb.connect(REPO_ROOT_DB, read_only=True)
    manifest = load_manifest(args.league_id)
    df = load_clean_fixtures(conn, league_id=args.league_id, min_season=args.min_season, exclude_seasons=args.exclude_season)
    target_rows = sorted(to_target_rows(df), key=lambda r: (r.starting_at, r.fixture_id))
    print(f"3-way ensamble (team_poisson + dixon_coles + LightGBM-NB2) -- liga {args.league_id} ({len(target_rows)} partidos)")
    print(f"dixon_coles config: xi={args.dc_xi} home_advantage={args.dc_home_advantage}  |  grilla de pesos: {len(WEIGHT_GRID)} combinaciones")

    feature_tables = build_feature_tables_v2(conn, target_rows, args.league_id, args.half_life, None)
    count_rows = build_goals_count_rows(target_rows, args.league_id, feature_tables, None)
    count_rows.sort(key=lambda r: (r.starting_at, r.fixture_id))

    g_cfg = manifest["markets"]["goals"]
    dc_config = DixonColesConfig(xi=args.dc_xi, home_advantage=args.dc_home_advantage)

    detailed_picks_by_weight: dict = {}
    pooled_summary: dict = {}
    for cutoff_str, test_end_str, label in WINDOWS:
        cutoff = datetime.strptime(cutoff_str, "%Y-%m-%d")
        test_end = datetime.strptime(test_end_str, "%Y-%m-%d")

        train_rows = [r for r in target_rows if r.starting_at <= cutoff]
        test_rows = [r for r in target_rows if cutoff < r.starting_at <= test_end]
        if len(test_rows) < 10 or len(train_rows) < 50:
            print(f"  {label}: muy pocos partidos, se salta")
            continue

        # --- team_poisson: online update ---
        tp_config = TeamMeanPoissonConfig(**g_cfg["config"])
        tp_model = TeamMeanPoisson(tp_config)
        poisson_lines_by_fixture = {}
        for row in target_rows:
            if cutoff < row.starting_at <= test_end:
                pred = tp_model.predict(row.home_team_id, row.away_team_id, row.league_id, row.starting_at)
                poisson_lines_by_fixture[row.fixture_id] = pred.lines
            tp_model.update(row)

        # --- dixon_coles: fit hasta cutoff, predice el bloque ---
        dc_params = fit_dixon_coles(train_rows, args.league_id, dc_config)
        dc_model = DixonColesModel(dc_config)
        dc_model._params = {args.league_id: dc_params}
        dc_lines_by_fixture = {r.fixture_id: dc_model.predict(r.home_team_id, r.away_team_id, args.league_id).lines for r in test_rows}

        # --- LightGBM-NB2: train <= cutoff, predice bloque ---
        train = [r for r in count_rows if r.starting_at <= cutoff]
        block = [r for r in count_rows if cutoff < r.starting_at <= test_end]
        if len(block) < 20 or len(train) < 100:
            print(f"  {label}: muy pocas filas lgbm, se salta")
            continue
        model = CountModel(BASE_FEATURE_NAMES, CountModelConfig(lgbm_params=LGBM_PRESETS[args.lgbm_preset]))
        model.fit(train)
        train_mu = model.predict_batch([r.features for r in train])
        alpha = estimate_alpha_method_of_moments([float(r.value) for r in train], train_mu)
        block_mu = model.predict_batch([r.features for r in block])
        mu_by_key = {(r.fixture_id, r.is_home): mu for r, mu in zip(block, block_mu)}
        value_by_key = {(r.fixture_id, r.is_home): r.value for r in block}

        actual_by_fixture = {
            fid: value_by_key[(fid, True)] + value_by_key[(fid, False)]
            for fid in {r.fixture_id for r in block}
            if (fid, True) in value_by_key and (fid, False) in value_by_key
        }

        common_fixtures = set(poisson_lines_by_fixture) & set(dc_lines_by_fixture) & set(actual_by_fixture)

        per_fixture_probs = {}
        for fixture_id in common_fixtures:
            mu_h, mu_a = mu_by_key.get((fixture_id, True)), mu_by_key.get((fixture_id, False))
            if mu_h is None or mu_a is None:
                continue
            lgbm_matrix = build_count_matrix(mu_h, alpha, mu_a, alpha, max_count=10)
            lgbm_lines = derive_count_lines_from_matrix(lgbm_matrix, GOAL_LINES, [])
            poisson_lines = poisson_lines_by_fixture[fixture_id]
            dc_lines = dc_lines_by_fixture[fixture_id]
            per_fixture_probs[fixture_id] = {
                line: (poisson_lines.total_over[line], dc_lines.total_over[line], lgbm_lines.total_over[line])
                for line in GOAL_LINES
            }

        odds_by_fixture = {fid: load_goals_ou_odds(conn, fid) for fid in per_fixture_probs}

        detailed_picks_by_weight[label] = {}
        best = None
        for (wp, wdc, wlg) in WEIGHT_GRID:
            picks = []
            for fixture_id, line_probs in per_fixture_probs.items():
                actual_total = actual_by_fixture[fixture_id]
                odds_lines = odds_by_fixture[fixture_id]
                for line in GOAL_LINES:
                    o = odds_lines.get(line)
                    if o is None:
                        continue
                    p_p, p_dc, p_lg = line_probs[line]
                    p_over = wp * p_p + wdc * p_dc + wlg * p_lg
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
            key = f"{wp},{wdc},{wlg}"
            detailed_picks_by_weight[label][key] = picks
            if picks:
                n = len(picks)
                roi = sum(p["profit"] for p in picks) / n * 100
                if best is None or roi > best[1]:
                    best = (key, roi, n)
        pooled_summary[label] = detailed_picks_by_weight[label]
        print(f"  {label}: mejor combo pooled = {best}")

    out_path = Path(__file__).resolve().parents[1] / "picks_log" / f"ensemble3_goals_{args.league_id}.json"
    with open(out_path, "w") as f:
        json.dump(detailed_picks_by_weight, f, indent=2)
    print(f"\nGuardado detalle: {out_path}")

    # Buscar combos de pesos positivos en las 3 ventanas (pooled)
    windows_done = list(detailed_picks_by_weight.keys())
    if len(windows_done) == 3:
        print("\nCombos (wp,wdc,wlg) con ROI pooled positivo en las 3 ventanas:")
        found_any = False
        for (wp, wdc, wlg) in WEIGHT_GRID:
            key = f"{wp},{wdc},{wlg}"
            rois = []
            ok = True
            for w in windows_done:
                picks = detailed_picks_by_weight[w].get(key, [])
                if not picks:
                    ok = False
                    break
                rois.append(sum(p["profit"] for p in picks) / len(picks) * 100)
            if ok and all(r > 0 for r in rois):
                found_any = True
                print(f"  wp={wp} wdc={wdc} wlg={wlg}  rois={[round(r,2) for r in rois]}")
        if not found_any:
            print("  (ninguno)")


if __name__ == "__main__":
    main()
