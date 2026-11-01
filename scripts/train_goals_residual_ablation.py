"""Ablation del residual LightGBM para UNA liga: mide cuanto suma CADA
grupo de features (arbitro, Shots-on-Target, forma de goles) por separado,
en vez de asumir que agregar todo junto es lo mejor. Mismo harness
walk-forward honesto que scripts/train_goals_residual_single_league.py.

Uso:
    python scripts/train_goals_residual_ablation.py --league-id 564 \
        --min-season 2017/2018 --exclude-season 2016/2017
"""

import argparse
from pathlib import Path

import duckdb

from features.build_context_features import ContextMatchRow, build_context_features
from features.build_elo_features import build_elo_features
from features.build_form_features import FormConfig, build_form_features, goals_target_to_stat_rows
from features.build_h2h_features import H2HConfig, H2HMatchRow, build_h2h_features
from features.build_referee_features import build_referee_card_rate_features
from features.cards_target import build_cards_target
from features.elo import EloConfig
from features.goals_target import GoalsTargetRow
from features.new_stats import build_shots_off_target_stat_rows
from features.referee import RefereeFeatureConfig, RefereeWindowStrategy
from models.baselines import GoalPrediction
from models.dixon_coles import DixonColesConfig, DixonColesModel
from models.residual_boost import ResidualBoostModel, ResidualFeatureRow
from models.score_lines import build_score_matrix, tau
from models.walk_forward import compare_models, prediction_records_baselines, prediction_records_dc, _prediction
from models.walk_forward_windows import split_window_cuts
from scripts.clean_league_data import load_clean_fixtures
from scripts.train_goals_single_league import to_target_rows

DB_PATH = Path(__file__).resolve().parents[1] / "data" / "football.duckdb"
GOALS_FORM_PRIOR = 1.337

BASE_NAMES = (
    "elo_diff", "opp_elo", "rest_days", "matches_last_14d", "league_position",
    "is_first_match_of_season", "h2h_goals_for_rate", "h2h_effective_sample", "is_home",
)
REFEREE_NAMES = ("referee_card_rate", "referee_effective_sample")
SOT_NAMES = ("own_sot_for_rate", "own_sot_against_rate", "own_sot_rolling5")
FORM_NAMES = ("own_goals_for_rate", "own_goals_against_rate", "opp_goals_for_rate", "opp_goals_against_rate")

VARIANTS = {
    "base_only": BASE_NAMES,
    "+referee": BASE_NAMES + REFEREE_NAMES,
    "+sot": BASE_NAMES + SOT_NAMES,
    "+form": BASE_NAMES + FORM_NAMES,
    "+referee+sot+form (full)": BASE_NAMES + REFEREE_NAMES + SOT_NAMES + FORM_NAMES,
}


def build_feature_tables(conn, target_rows: list[GoalsTargetRow], league_id: int):
    elo_by_fixture = {f.fixture_id: (f.home_elo_prior, f.away_elo_prior) for f in build_elo_features(target_rows, EloConfig())}

    ctx_rows = [
        ContextMatchRow(
            fixture_id=r.fixture_id, league_id=r.league_id, season_id=r.season_id,
            starting_at=r.starting_at, home_team_id=r.home_team_id, away_team_id=r.away_team_id,
            home_goals=r.home_goals, away_goals=r.away_goals, is_cup_competition=False,
        )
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

    goals_form = build_form_features(
        goals_target_to_stat_rows(target_rows), elo_by_fixture,
        FormConfig(season_reset_retain_fraction=0.5, absolute_cold_start_prior=GOALS_FORM_PRIOR),
    )
    goals_by_key = {(f.fixture_id, f.team_id): f for f in goals_form}

    cards_target_all = build_cards_target(conn)
    cards_target_league = [r for r in cards_target_all if r.league_id == league_id]
    referee_by_fixture = {
        f.fixture_id: f
        for f in build_referee_card_rate_features(
            cards_target_league, RefereeFeatureConfig(strategy=RefereeWindowStrategy.FULL_HISTORY_SHRINKAGE, min_sample=15.0)
        )
    }

    sot_rows_league = [r for r in build_shots_off_target_stat_rows(conn) if r.league_id == league_id]
    sot_form = build_form_features(
        sot_rows_league, elo_by_fixture,
        FormConfig(season_reset_retain_fraction=0.7, absolute_cold_start_prior=5.6),
    )
    sot_by_key = {(f.fixture_id, f.team_id): f for f in sot_form}

    return {
        "elo": elo_by_fixture, "ctx": ctx_by_key, "h2h": h2h_by_key,
        "goals_form": goals_by_key, "referee": referee_by_fixture, "sot": sot_by_key,
    }


def feature_dict(fixture_id, team_id, opp_id, is_home, tables):
    own_ctx = tables["ctx"].get((fixture_id, team_id))
    if own_ctx is None:
        return None
    own_elo, away_elo = tables["elo"].get(fixture_id, (1500.0, 1500.0))
    own_elo_val = own_elo if is_home else away_elo
    opp_elo_val = away_elo if is_home else own_elo
    h2h = tables["h2h"].get((fixture_id, team_id))
    own_g = tables["goals_form"].get((fixture_id, team_id))
    opp_g = tables["goals_form"].get((fixture_id, opp_id))
    ref = tables["referee"].get(fixture_id)
    sot = tables["sot"].get((fixture_id, team_id))
    sot_rolling5 = sot.value_for_rolling.get(5) if sot else None

    return {
        "elo_diff": own_elo_val - opp_elo_val, "opp_elo": opp_elo_val,
        "rest_days": float(own_ctx.rest_days) if own_ctx.rest_days is not None else 7.0,
        "matches_last_14d": float(own_ctx.matches_last_14_days),
        "league_position": float(own_ctx.league_position_before),
        "is_first_match_of_season": 1.0 if own_ctx.is_first_match_of_season else 0.0,
        "h2h_goals_for_rate": h2h.h2h_goals_for_rate if h2h else 1.3,
        "h2h_effective_sample": h2h.h2h_effective_sample if h2h else 0.0,
        "is_home": 1.0 if is_home else 0.0,
        "referee_card_rate": ref.referee_card_rate if ref else 4.7,
        "referee_effective_sample": ref.referee_effective_sample if ref else 0.0,
        "own_sot_for_rate": sot.value_for_rate if sot else 5.6,
        "own_sot_against_rate": sot.value_against_rate if sot else 5.6,
        "own_sot_rolling5": sot_rolling5 if sot_rolling5 is not None else (sot.value_for_rate if sot else 5.6),
        "own_goals_for_rate": own_g.value_for_rate if own_g else GOALS_FORM_PRIOR,
        "own_goals_against_rate": own_g.value_against_rate if own_g else GOALS_FORM_PRIOR,
        "opp_goals_for_rate": opp_g.value_for_rate if opp_g else GOALS_FORM_PRIOR,
        "opp_goals_against_rate": opp_g.value_against_rate if opp_g else GOALS_FORM_PRIOR,
    }


def _score_matrix_with_tau(lam_home, lam_away, rho, max_goals=10):
    matrix = build_score_matrix(lam_home, lam_away, max_goals)
    adjusted = [row[:] for row in matrix]
    for i in range(min(2, max_goals + 1)):
        for j in range(min(2, max_goals + 1)):
            adjusted[i][j] = matrix[i][j] * tau(i, j, lam_home, lam_away, rho)
    return adjusted


def prediction_records_variant(target_rows, league_id, dc_config, tables, feature_names, n_windows=6):
    cuts = split_window_cuts(target_rows, n_windows)
    ordered = sorted(target_rows, key=lambda r: (r.starting_at, r.fixture_id))

    records = []
    for fit_until, predict_until in cuts:
        train = [r for r in ordered if r.starting_at <= fit_until]
        block = [r for r in ordered if fit_until < r.starting_at <= predict_until]
        if not block or len(train) < 50:
            continue

        dc_model = DixonColesModel(dc_config)
        dc_model.fit_all(train, [league_id])
        rho = dc_model._params[league_id].rho

        residual_rows = []
        for r in train:
            pred = dc_model.predict(r.home_team_id, r.away_team_id, r.league_id)
            for team_id, opp_id, own_goals, is_home, base_lambda in (
                (r.home_team_id, r.away_team_id, r.home_goals, True, pred.lambda_home),
                (r.away_team_id, r.home_team_id, r.away_goals, False, pred.lambda_away),
            ):
                fd = feature_dict(r.fixture_id, team_id, opp_id, is_home, tables)
                if fd is None:
                    continue
                feats = tuple(fd[name] for name in feature_names)
                residual_rows.append(
                    ResidualFeatureRow(
                        fixture_id=r.fixture_id, league_id=r.league_id, starting_at=r.starting_at,
                        team_id=team_id, is_home=is_home, value=own_goals, base_lambda=base_lambda, features=feats,
                    )
                )
        if len(residual_rows) < 100:
            continue
        residual_model = ResidualBoostModel(feature_names)
        residual_model.fit(residual_rows)

        for r in block:
            pred = dc_model.predict(r.home_team_id, r.away_team_id, r.league_id)
            home_fd = feature_dict(r.fixture_id, r.home_team_id, r.away_team_id, True, tables)
            away_fd = feature_dict(r.fixture_id, r.away_team_id, r.home_team_id, False, tables)
            if home_fd is None or away_fd is None:
                continue
            home_feats = tuple(home_fd[name] for name in feature_names)
            away_feats = tuple(away_fd[name] for name in feature_names)
            corrected_home = residual_model.predict_one(pred.lambda_home, home_feats)
            corrected_away = residual_model.predict_one(pred.lambda_away, away_feats)
            matrix = _score_matrix_with_tau(corrected_home, corrected_away, rho)
            corrected_pred = GoalPrediction(lambda_home=corrected_home, lambda_away=corrected_away, score_matrix=matrix, rho=rho)
            records.append(_prediction("dixon_coles_residual", r, corrected_pred))

    return records


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--league-id", type=int, required=True)
    parser.add_argument("--min-season", default=None)
    parser.add_argument("--exclude-season", action="append", default=[])
    parser.add_argument("--n-windows", type=int, default=6)
    args = parser.parse_args()

    db = duckdb.connect(str(DB_PATH), read_only=True)
    df = load_clean_fixtures(db, league_id=args.league_id, min_season=args.min_season, exclude_seasons=args.exclude_season)
    target_rows = to_target_rows(df)

    tables = build_feature_tables(db, target_rows, args.league_id)
    dc_config = DixonColesConfig(xi=0.0005, home_advantage=0.27)

    base_records = prediction_records_baselines(target_rows)
    dc_records = prediction_records_dc(target_rows, [args.league_id], dc_config, n_windows=args.n_windows)

    print(f"\n{'variant':30s} {'log_loss':>10s} {'1x2_ll':>10s} {'ece':>10s} {'n':>6s}")
    dc_fixture_ids = {r.fixture_id for r in dc_records}
    base_table = compare_models(base_records + dc_records, ["league_base", "team_poisson", "dixon_coles"], fixture_ids=dc_fixture_ids)
    for model in ("league_base", "team_poisson", "dixon_coles"):
        m = base_table[model]
        print(f"{model:30s} {m['log_loss']:>10.4f} {m['1x2_log_loss']:>10.4f} {m['ece']:>10.4f} {m['n_fixtures']:>6d}")

    for variant_name, feature_names in VARIANTS.items():
        records = prediction_records_variant(target_rows, args.league_id, dc_config, tables, feature_names, n_windows=args.n_windows)
        if not records:
            print(f"{variant_name:30s} sin registros")
            continue
        common_ids = {r.fixture_id for r in records}
        table = compare_models(records, ["dixon_coles_residual"], fixture_ids=common_ids)
        m = table["dixon_coles_residual"]
        print(f"{variant_name:30s} {m['log_loss']:>10.4f} {m['1x2_log_loss']:>10.4f} {m['ece']:>10.4f} {m['n_fixtures']:>6d}")


if __name__ == "__main__":
    main()
