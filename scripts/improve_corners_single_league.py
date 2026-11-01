"""Dos experimentos para mejorar corners en UNA liga, walk-forward honesto:

(A) Calibracion de recencia (el "xi" de Forma): half_life_days de
    corners_form -- mas peso a partidos recientes = half_life mas chico.
(B) Busqueda de variables nuevas: posesion, tiros a puerta, tiros
    dentro/fuera del area, pases, pases exitosos, centros precisos -- cada
    una se agrega SOLA al set base para medir su aporte marginal (nunca
    todas juntas primero: si se agregan juntas no se sabe cual aporto).

Uso:
    python scripts/improve_corners_single_league.py --league-id 564 \
        --min-season 2017/2018 --exclude-season 2016/2017
"""

import argparse
from pathlib import Path

import duckdb

from features.build_context_features import ContextMatchRow, build_context_features
from features.build_elo_features import build_elo_features
from features.build_form_features import FormConfig, build_form_features
from features.build_style_features import StyleInputRow, build_style_features
from features.corners_target import build_corners_target
from features.elo import EloConfig
from features.team_match_stats import (
    build_accurate_crosses_stat_rows,
    build_corners_stat_rows,
    build_possession_stat_rows,
    build_shots_insidebox_stat_rows,
    build_shots_on_target_stat_rows,
    build_shots_outsidebox_stat_rows,
    build_shots_stat_rows,
    build_successful_passes_pct_stat_rows,
    build_successful_passes_stat_rows,
    build_passes_stat_rows,
)
from models.count_model import CountFeatureRow, prediction_records_count
from scripts.clean_league_data import load_clean_fixtures
from scripts.train_corners_single_league import evaluate_count_records
from scripts.train_goals_single_league import to_target_rows

DB_PATH = Path(__file__).resolve().parents[1] / "data" / "football.duckdb"

BASE_NAMES = (
    "own_corners_for_rate", "own_corners_against_rate", "own_corners_rolling5",
    "opp_corners_against_rate", "opp_corners_for_rate", "own_shots_for_rate", "own_corners_per_shot",
    "own_elo", "opp_elo", "own_rest_days", "own_matches_last_14d", "own_league_position", "is_home",
)

CANDIDATE_STATS = {
    "possession": (build_possession_stat_rows, 50.0),
    "shots_on_target": (build_shots_on_target_stat_rows, 4.3),
    "shots_insidebox": (build_shots_insidebox_stat_rows, 7.6),
    "shots_outsidebox": (build_shots_outsidebox_stat_rows, 5.4),
    "passes": (build_passes_stat_rows, 420.0),
    "successful_passes": (build_successful_passes_stat_rows, 340.0),
    "successful_passes_pct": (build_successful_passes_pct_stat_rows, 80.0),
    "accurate_crosses": (build_accurate_crosses_stat_rows, 6.0),
}


def build_common(conn, target_rows, league_id: int):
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
    allowed = {r.fixture_id for r in target_rows}
    corners_target_league = [r for r in build_corners_target(conn) if r.league_id == league_id and r.fixture_id in allowed]
    return elo_by_fixture, ctx_by_key, corners_target_league


def build_rows(corners_target_league, elo_by_fixture, ctx_by_key, corners_by_key, shots_by_key, style_by_key,
                extra_by_key=None, extra_names: tuple[str, ...] = ()) -> list[CountFeatureRow]:
    extra_by_key = extra_by_key or {}
    rows: list[CountFeatureRow] = []
    for r in corners_target_league:
        for team_id, opp_id, own_value, is_home in (
            (r.home_team_id, r.away_team_id, r.home_corners, True),
            (r.away_team_id, r.home_team_id, r.away_corners, False),
        ):
            own_c, opp_c = corners_by_key.get((r.fixture_id, team_id)), corners_by_key.get((r.fixture_id, opp_id))
            own_s = shots_by_key.get((r.fixture_id, team_id))
            own_style = style_by_key.get((r.fixture_id, team_id))
            own_ctx = ctx_by_key.get((r.fixture_id, team_id))
            if own_c is None or opp_c is None or own_s is None or own_ctx is None:
                continue
            own_elo, away_elo = elo_by_fixture.get(r.fixture_id, (1500.0, 1500.0))
            own_elo_val = own_elo if is_home else away_elo
            opp_elo_val = away_elo if is_home else own_elo
            base_feats = (
                own_c.value_for_rate, own_c.value_against_rate,
                own_c.value_for_rolling.get(5) if own_c.value_for_rolling.get(5) is not None else own_c.value_for_rate,
                opp_c.value_against_rate, opp_c.value_for_rate, own_s.value_for_rate,
                own_style.corners_per_shot if (own_style and own_style.corners_per_shot is not None) else 0.0,
                own_elo_val, opp_elo_val,
                float(own_ctx.rest_days) if own_ctx.rest_days is not None else 7.0,
                float(own_ctx.matches_last_14_days), float(own_ctx.league_position_before),
                1.0 if is_home else 0.0,
            )
            extra_row = extra_by_key.get((r.fixture_id, team_id))
            extra_feats = tuple(getattr(extra_row, name, 0.0) if extra_row else 0.0 for name in extra_names)
            rows.append(
                CountFeatureRow(fixture_id=r.fixture_id, league_id=r.league_id, starting_at=r.starting_at,
                                 team_id=team_id, is_home=is_home, value=own_value, features=base_feats + extra_feats)
            )
    return rows


def experiment_a_half_life(conn, target_rows, league_id, elo_by_fixture, ctx_by_key, corners_target_league, n_windows):
    print("\n=== Experimento A: half_life_days de Forma (corners) ===")
    print(f"{'half_life_days':>15s} {'log_loss':>10s} {'auc':>8s} {'ece':>8s}")

    corners_stat_rows = [r for r in build_corners_stat_rows(conn) if r.league_id == league_id]
    shots_stat_rows = [r for r in build_shots_stat_rows(conn) if r.league_id == league_id]
    shots_form = build_form_features(shots_stat_rows, elo_by_fixture, FormConfig(season_reset_retain_fraction=0.7, absolute_cold_start_prior=11.0))
    shots_by_key = {(f.fixture_id, f.team_id): f for f in shots_form}

    for half_life in (20.0, 30.0, 45.0, 60.0, 90.0, 120.0, 180.0):
        corners_form = build_form_features(
            corners_stat_rows, elo_by_fixture,
            FormConfig(half_life_days=half_life, season_reset_retain_fraction=0.7, absolute_cold_start_prior=4.93),
        )
        corners_by_key = {(f.fixture_id, f.team_id): f for f in corners_form}
        style_by_key = {
            (f.fixture_id, f.team_id): f
            for f in build_style_features(
                {(f.fixture_id, f.team_id): StyleInputRow(f.fixture_id, f.team_id, f.league_id, f.value_for_rate, f.value_against_rate) for f in corners_form},
                {(f.fixture_id, f.team_id): StyleInputRow(f.fixture_id, f.team_id, f.league_id, f.value_for_rate, f.value_against_rate) for f in shots_form},
                {}, {},
            )
        }
        rows = build_rows(corners_target_league, elo_by_fixture, ctx_by_key, corners_by_key, shots_by_key, style_by_key)
        records = prediction_records_count(rows, feature_names=BASE_NAMES, n_windows=n_windows)
        m = evaluate_count_records(records)
        print(f"{half_life:>15.0f} {m['log_loss']:>10.4f} {m['auc']:>8.3f} {m['ece']:>8.4f}")


def experiment_b_new_variables(conn, target_rows, league_id, elo_by_fixture, ctx_by_key, corners_target_league, n_windows):
    print("\n=== Experimento B: variables nuevas (una a la vez) ===")
    corners_stat_rows = [r for r in build_corners_stat_rows(conn) if r.league_id == league_id]
    shots_stat_rows = [r for r in build_shots_stat_rows(conn) if r.league_id == league_id]
    corners_form = build_form_features(corners_stat_rows, elo_by_fixture, FormConfig(season_reset_retain_fraction=0.7, absolute_cold_start_prior=4.93))
    shots_form = build_form_features(shots_stat_rows, elo_by_fixture, FormConfig(season_reset_retain_fraction=0.7, absolute_cold_start_prior=11.0))
    corners_by_key = {(f.fixture_id, f.team_id): f for f in corners_form}
    shots_by_key = {(f.fixture_id, f.team_id): f for f in shots_form}
    style_by_key = {
        (f.fixture_id, f.team_id): f
        for f in build_style_features(
            {(f.fixture_id, f.team_id): StyleInputRow(f.fixture_id, f.team_id, f.league_id, f.value_for_rate, f.value_against_rate) for f in corners_form},
            {(f.fixture_id, f.team_id): StyleInputRow(f.fixture_id, f.team_id, f.league_id, f.value_for_rate, f.value_against_rate) for f in shots_form},
            {}, {},
        )
    }

    base_rows = build_rows(corners_target_league, elo_by_fixture, ctx_by_key, corners_by_key, shots_by_key, style_by_key)
    base_records = prediction_records_count(base_rows, feature_names=BASE_NAMES, n_windows=n_windows)
    base_metrics = evaluate_count_records(base_records)
    print(f"{'variante':>22s} {'log_loss':>10s} {'auc':>8s} {'ece':>8s}")
    print(f"{'base (13 features)':>22s} {base_metrics['log_loss']:>10.4f} {base_metrics['auc']:>8.3f} {base_metrics['ece']:>8.4f}")

    for stat_name, (builder_fn, cold_start_prior) in CANDIDATE_STATS.items():
        stat_rows = [r for r in builder_fn(conn) if r.league_id == league_id]
        stat_form = build_form_features(stat_rows, elo_by_fixture, FormConfig(season_reset_retain_fraction=0.7, absolute_cold_start_prior=cold_start_prior))
        stat_by_key = {(f.fixture_id, f.team_id): f for f in stat_form}
        names = (f"own_{stat_name}_for_rate", f"own_{stat_name}_against_rate")
        rows = build_rows(
            corners_target_league, elo_by_fixture, ctx_by_key, corners_by_key, shots_by_key, style_by_key,
            extra_by_key={k: type("E", (), {"value_for_rate": v.value_for_rate, "value_against_rate": v.value_against_rate}) for k, v in stat_by_key.items()},
            extra_names=("value_for_rate", "value_against_rate"),
        )
        records = prediction_records_count(rows, feature_names=BASE_NAMES + names, n_windows=n_windows)
        m = evaluate_count_records(records)
        delta_ll = m["log_loss"] - base_metrics["log_loss"]
        print(f"{'+' + stat_name:>22s} {m['log_loss']:>10.4f} {m['auc']:>8.3f} {m['ece']:>8.4f}  (delta_log_loss={delta_ll:+.4f})")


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

    elo_by_fixture, ctx_by_key, corners_target_league = build_common(db, target_rows, args.league_id)

    experiment_a_half_life(db, target_rows, args.league_id, elo_by_fixture, ctx_by_key, corners_target_league, args.n_windows)
    experiment_b_new_variables(db, target_rows, args.league_id, elo_by_fixture, ctx_by_key, corners_target_league, args.n_windows)


if __name__ == "__main__":
    main()
