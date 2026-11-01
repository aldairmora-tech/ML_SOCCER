"""Capa residual de LightGBM sobre Dixon-Coles, para UNA liga, medida con
el MISMO harness walk-forward honesto que scripts/train_goals_single_league.py
(nunca el ajuste 'in-sample' que usa scripts/train_final_models.py para
produccion).

Reduce el set de features de produccion (RESIDUAL_FEATURE_NAMES en
train_final_models.py) excluyendo arbitro y Shots-on-Target: ambas
requieren infraestructura adicional (cards_target / new_stats) que no hace
falta para esta primera pasada por liga. Si el resultado es prometedor,
agregarlas es sumar columnas al mismo patron, no rehacer nada.

Uso:
    python scripts/train_goals_residual_single_league.py --league-id 564 \
        --min-season 2017/2018 --exclude-season 2016/2017
"""

import argparse
from pathlib import Path

import duckdb

from features.build_context_features import ContextMatchRow, build_context_features
from features.build_elo_features import build_elo_features
from features.build_form_features import FormConfig, build_form_features, goals_target_to_stat_rows
from features.build_h2h_features import H2HConfig, H2HMatchRow, build_h2h_features
from features.elo import EloConfig
from features.goals_target import GoalsTargetRow
from models.dixon_coles import DixonColesConfig, DixonColesModel
from models.residual_boost import ResidualBoostModel, ResidualFeatureRow
from models.score_lines import build_score_matrix, tau
from models.walk_forward import compare_models, prediction_records_baselines, prediction_records_dc, _prediction
from models.walk_forward_windows import split_window_cuts
from scripts.clean_league_data import load_clean_fixtures
from scripts.train_goals_single_league import to_target_rows

DB_PATH = Path(__file__).resolve().parents[1] / "data" / "football.duckdb"
GOALS_FORM_PRIOR = 1.337

FEATURE_NAMES = (
    "elo_diff", "opp_elo", "rest_days", "matches_last_14d", "league_position",
    "is_first_match_of_season", "h2h_goals_for_rate", "h2h_effective_sample", "is_home",
    "own_goals_for_rate", "own_goals_against_rate", "opp_goals_for_rate", "opp_goals_against_rate",
)


def build_feature_tables(target_rows: list[GoalsTargetRow], league_id: int):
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

    return elo_by_fixture, ctx_by_key, h2h_by_key, goals_by_key


def residual_features(fixture_id, team_id, opp_id, is_home, elo_by_fixture, ctx_by_key, h2h_by_key, goals_by_key):
    own_ctx = ctx_by_key.get((fixture_id, team_id))
    if own_ctx is None:
        return None
    own_elo, away_elo = elo_by_fixture.get(fixture_id, (1500.0, 1500.0))
    own_elo_val = own_elo if is_home else away_elo
    opp_elo_val = away_elo if is_home else own_elo
    h2h = h2h_by_key.get((fixture_id, team_id))
    own_g = goals_by_key.get((fixture_id, team_id))
    opp_g = goals_by_key.get((fixture_id, opp_id))
    return (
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
    )


def _score_matrix_with_tau(lam_home: float, lam_away: float, rho: float, max_goals: int = 10):
    matrix = build_score_matrix(lam_home, lam_away, max_goals)
    adjusted = [row[:] for row in matrix]
    for i in range(min(2, max_goals + 1)):
        for j in range(min(2, max_goals + 1)):
            adjusted[i][j] = matrix[i][j] * tau(i, j, lam_home, lam_away, rho)
    return adjusted


def prediction_records_dc_residual(
    target_rows: list[GoalsTargetRow],
    league_id: int,
    dc_config: DixonColesConfig,
    feature_tables,
    n_windows: int = 6,
):
    from models.baselines import GoalPrediction

    elo_by_fixture, ctx_by_key, h2h_by_key, goals_by_key = feature_tables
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
                feats = residual_features(r.fixture_id, team_id, opp_id, is_home, elo_by_fixture, ctx_by_key, h2h_by_key, goals_by_key)
                if feats is None:
                    continue
                residual_rows.append(
                    ResidualFeatureRow(
                        fixture_id=r.fixture_id, league_id=r.league_id, starting_at=r.starting_at,
                        team_id=team_id, is_home=is_home, value=own_goals, base_lambda=base_lambda, features=feats,
                    )
                )
        if len(residual_rows) < 100:
            continue
        residual_model = ResidualBoostModel(FEATURE_NAMES)
        residual_model.fit(residual_rows)

        for r in block:
            pred = dc_model.predict(r.home_team_id, r.away_team_id, r.league_id)
            home_feats = residual_features(r.fixture_id, r.home_team_id, r.away_team_id, True, elo_by_fixture, ctx_by_key, h2h_by_key, goals_by_key)
            away_feats = residual_features(r.fixture_id, r.away_team_id, r.home_team_id, False, elo_by_fixture, ctx_by_key, h2h_by_key, goals_by_key)
            if home_feats is None or away_feats is None:
                continue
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

    feature_tables = build_feature_tables(target_rows, args.league_id)
    dc_config = DixonColesConfig(xi=0.0005, home_advantage=0.27)

    base_records = prediction_records_baselines(target_rows)
    dc_records = prediction_records_dc(target_rows, [args.league_id], dc_config, n_windows=args.n_windows)
    residual_records = prediction_records_dc_residual(target_rows, args.league_id, dc_config, feature_tables, n_windows=args.n_windows)

    common_ids = {r.fixture_id for r in residual_records}
    table = compare_models(
        base_records + dc_records + residual_records,
        ["league_base", "team_poisson", "dixon_coles", "dixon_coles_residual"],
        fixture_ids=common_ids,
    )
    for model, metrics in table.items():
        print(f"-- {model} --")
        for k, v in metrics.items():
            print(f"  {k}: {v}")
        print()


if __name__ == "__main__":
    main()
