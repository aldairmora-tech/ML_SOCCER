"""Barrido de la feature XI/lineup (nunca probada para GOLES en ninguna
liga -- solo existia para tarjetas, scripts/train_portugal_production.py)
para Besta deild/Iceland (345), combinada con half-life x preset
LightGBM. Carga lineups UNA sola vez (6.1M filas en toda la base, caro)
y reusa el resultado en todas las combinaciones del barrido.

Uso:
    python scripts/sweep_iceland_goals_xi.py
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path

import duckdb

from features.build_context_features import ContextMatchRow, build_context_features
from features.build_elo_features import build_elo_features
from features.build_form_features import FormConfig, build_form_features, goals_target_to_stat_rows
from features.build_h2h_features import H2HConfig, H2HMatchRow, build_h2h_features
from features.build_lineup_features import XIConfig, build_xi_features, load_lineup_inputs
from features.elo import EloConfig
from models.count_dispersion import estimate_alpha_method_of_moments
from models.count_lines import build_count_matrix, derive_count_lines_from_matrix
from models.count_model import CountFeatureRow, CountModel, CountModelConfig
from scripts.clean_league_data import load_clean_fixtures
from scripts.experiment_goals_lgbm_nb import LGBM_PRESETS, BASE_FEATURE_NAMES
from scripts.experiment_goals_over_under import GOAL_LINES, MIN_BOOKMAKERS, load_goals_ou_odds
from scripts.train_goals_residual_single_league import GOALS_FORM_PRIOR
from scripts.train_goals_single_league import to_target_rows

REPO_ROOT_DB = "data/football.duckdb"
HALF_LIVES = [30.0, 45.0, 60.0, 90.0, 120.0, 180.0]
PRESETS = list(LGBM_PRESETS)
XI_FEATURE_NAMES = ("xi_continuity", "xi_delta", "xi_attenuation", "xi_usual_absent_weight", "xi_new_starters_count")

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
    args = parser.parse_args()
    league_id = args.league_id
    out_path = Path(__file__).resolve().parents[1] / "picks_log" / f"sweep_goals_xi_{league_id}.json"

    conn = duckdb.connect(REPO_ROOT_DB, read_only=True)
    df = load_clean_fixtures(conn, league_id=league_id, min_season=args.min_season, exclude_seasons=args.exclude_season)
    target_rows = sorted(to_target_rows(df), key=lambda r: (r.starting_at, r.fixture_id))
    allowed_ids = {r.fixture_id for r in target_rows}
    print(f"Partidos: {len(target_rows)}")

    elo_by_fixture = {f.fixture_id: (f.home_elo_prior, f.away_elo_prior) for f in build_elo_features(target_rows, EloConfig())}
    ctx_rows = [
        ContextMatchRow(fixture_id=r.fixture_id, league_id=r.league_id, season_id=r.season_id,
                         starting_at=r.starting_at, home_team_id=r.home_team_id, away_team_id=r.away_team_id,
                         home_goals=r.home_goals, away_goals=r.away_goals, is_cup_competition=False)
        for r in target_rows
    ]
    ctx_by_key = {(f.fixture_id, f.team_id): f for f in build_context_features(ctx_rows)}
    h2h_rows = [
        H2HMatchRow(fixture_id=r.fixture_id, league_id=r.league_id, starting_at=r.starting_at,
                     home_team_id=r.home_team_id, away_team_id=r.away_team_id,
                     home_goals=r.home_goals, away_goals=r.away_goals)
        for r in target_rows
    ]
    h2h_by_key = {(f.fixture_id, f.team_id): f for f in build_h2h_features(h2h_rows, H2HConfig())}

    print("Cargando lineups (toda la base, una sola vez)...")
    lineup_rows, quality_rows, fixture_rows = load_lineup_inputs(conn)
    print(f"  {len(lineup_rows)} filas de lineup, {len(fixture_rows)} fixtures globales")
    xi_rows = build_xi_features(lineup_rows, quality_rows, fixture_rows, XIConfig())
    xi_by_key = {(f.fixture_id, f.team_id): f for f in xi_rows if f.fixture_id in allowed_ids}
    n_available = sum(1 for f in xi_by_key.values() if f.xi_available)
    print(f"  XI disponible para {n_available} de {len(target_rows)*2} filas team-partido")

    results = []
    i = 0
    total = len(HALF_LIVES) * len(PRESETS)
    for hl in HALF_LIVES:
        goals_form = build_form_features(
            goals_target_to_stat_rows(target_rows), elo_by_fixture,
            FormConfig(half_life_days=hl, season_reset_retain_fraction=0.5, absolute_cold_start_prior=GOALS_FORM_PRIOR),
        )
        goals_by_key = {(f.fixture_id, f.team_id): f for f in goals_form}

        rows: list[CountFeatureRow] = []
        for r in target_rows:
            for team_id, opp_id, own_goals, is_home in (
                (r.home_team_id, r.away_team_id, r.home_goals, True),
                (r.away_team_id, r.home_team_id, r.away_goals, False),
            ):
                own_ctx = ctx_by_key.get((r.fixture_id, team_id))
                if own_ctx is None:
                    continue
                own_elo, away_elo = elo_by_fixture.get(r.fixture_id, (1500.0, 1500.0))
                own_elo_val = own_elo if is_home else away_elo
                opp_elo_val = away_elo if is_home else own_elo
                h2h = h2h_by_key.get((r.fixture_id, team_id))
                own_g = goals_by_key.get((r.fixture_id, team_id))
                opp_g = goals_by_key.get((r.fixture_id, opp_id))
                own_xi = xi_by_key.get((r.fixture_id, team_id))
                xi_feats = (
                    (own_xi.xi_continuity, own_xi.xi_delta, own_xi.xi_attenuation, own_xi.xi_usual_absent_weight, float(own_xi.xi_new_starters_count))
                    if (own_xi is not None and own_xi.xi_available) else (0.5, 0.0, 0.0, 0.0, 0.0)
                )
                feats = (
                    own_elo_val - opp_elo_val, opp_elo_val,
                    float(own_ctx.rest_days) if own_ctx.rest_days is not None else 7.0,
                    float(own_ctx.matches_last_14_days), float(own_ctx.league_position_before),
                    1.0 if own_ctx.is_first_match_of_season else 0.0,
                    h2h.h2h_goals_for_rate if h2h else 1.3, h2h.h2h_effective_sample if h2h else 0.0,
                    1.0 if is_home else 0.0,
                    own_g.value_for_rate if own_g else GOALS_FORM_PRIOR,
                    own_g.value_against_rate if own_g else GOALS_FORM_PRIOR,
                    opp_g.value_for_rate if opp_g else GOALS_FORM_PRIOR,
                    opp_g.value_against_rate if opp_g else GOALS_FORM_PRIOR,
                ) + xi_feats
                rows.append(CountFeatureRow(fixture_id=r.fixture_id, league_id=league_id, starting_at=r.starting_at,
                                             team_id=team_id, is_home=is_home, value=own_goals, features=feats))
        rows.sort(key=lambda r: (r.starting_at, r.fixture_id))
        feature_names = BASE_FEATURE_NAMES + XI_FEATURE_NAMES

        for preset in PRESETS:
            i += 1
            window_results = {}
            picks_by_window = {}
            for cutoff_str, test_end_str, label in WINDOWS:
                cutoff = datetime.strptime(cutoff_str, "%Y-%m-%d")
                test_end = datetime.strptime(test_end_str, "%Y-%m-%d")
                train = [r for r in rows if r.starting_at <= cutoff]
                block = [r for r in rows if cutoff < r.starting_at <= test_end]
                if len(block) < 20 or len(train) < 100:
                    window_results[label] = None
                    continue
                model = CountModel(feature_names, CountModelConfig(lgbm_params=LGBM_PRESETS[preset]))
                model.fit(train)
                train_mu = model.predict_batch([r.features for r in train])
                alpha = estimate_alpha_method_of_moments([float(r.value) for r in train], train_mu)
                block_mu = model.predict_batch([r.features for r in block])
                mu_by_key = {(r.fixture_id, r.is_home): mu for r, mu in zip(block, block_mu)}
                value_by_key = {(r.fixture_id, r.is_home): r.value for r in block}
                fixture_ids = {r.fixture_id for r in block}
                picks = []
                for fixture_id in fixture_ids:
                    mu_h, mu_a = mu_by_key.get((fixture_id, True)), mu_by_key.get((fixture_id, False))
                    if mu_h is None or mu_a is None:
                        continue
                    actual_total = value_by_key[(fixture_id, True)] + value_by_key[(fixture_id, False)]
                    matrix = build_count_matrix(mu_h, alpha, mu_a, alpha, max_count=10)
                    lines = derive_count_lines_from_matrix(matrix, GOAL_LINES, [])
                    odds_lines = load_goals_ou_odds(conn, fixture_id)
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
                if picks:
                    n = len(picks)
                    roi = sum(p["profit"] for p in picks) / n * 100
                    window_results[label] = {"n": n, "roi": roi}
                    picks_by_window[label] = picks
                else:
                    window_results[label] = None

            rois = [v["roi"] for v in window_results.values() if v]
            print(f"[{i}/{total}] hl={hl:>5.0f} preset={preset:<5} -> "
                  + " ".join(f"{k}={v['roi']:+.2f}%(n={v['n']})" if v else f"{k}=--" for k, v in window_results.items()))
            results.append({"config": {"half_life": hl, "preset": preset}, "windows": window_results, "picks": picks_by_window})

    out_path.parent.mkdir(exist_ok=True)
    with open(out_path, "w") as f:
        json.dump(results, f, indent=2)
    print(f"\nGuardado: {out_path}")

    positive_all3 = [r for r in results if all(r["windows"].get(w[2]) for w in WINDOWS) and all(r["windows"][w[2]]["roi"] > 0 for w in WINDOWS)]
    print(f"\nConfigs con ROI pooled positivo en las 3 ventanas: {len(positive_all3)}")
    for r in positive_all3:
        print(f"  {r['config']}")


if __name__ == "__main__":
    main()
