"""Pasada de mejora para tarjetas en UNA liga, mismo patron que
scripts/improve_corners_single_league.py:

(A) half_life_days de Forma (tarjetas) -- mas peso a lo reciente o no.
(B) Variables nuevas, una a la vez: SOT/saves/offsides/shots_blocked
    (ya validadas en produccion para tarjetas), XI (alineacion), y el
    rasgo de trailing-reaction (adaptado de corners a tarjetas).

Uso:
    python scripts/improve_cards_single_league.py --league-id 564 \
        --min-season 2017/2018 --exclude-season 2016/2017
"""

import argparse
from pathlib import Path

import duckdb

from features.build_context_features import ContextMatchRow, build_context_features
from features.build_elo_features import build_elo_features
from features.build_form_features import FormConfig, build_form_features
from features.build_lineup_features import XIConfig, XI_FEATURE_NAMES, build_xi_features, load_lineup_inputs
from features.build_referee_features import build_referee_card_rate_features
from features.build_style_features import StyleInputRow, build_style_features
from features.build_trailing_reaction_features import (
    TrailingInputRow,
    TrailingReactionConfig,
    build_trailing_reaction_features,
    compute_trailed_at_some_point,
)
from features.cards_target import build_cards_target
from features.elo import EloConfig
from features.new_stats import (
    build_offsides_stat_rows,
    build_saves_stat_rows,
    build_shots_blocked_stat_rows,
    build_shots_off_target_stat_rows,
)
from features.referee import RefereeFeatureConfig, RefereeWindowStrategy
from features.team_match_stats import build_cards_stat_rows, build_fouls_stat_rows
from models.count_model import CountFeatureRow, prediction_records_count
from scripts.clean_league_data import load_clean_fixtures
from scripts.train_cards_single_league import SIDE_LINES, TOTAL_LINES
from scripts.train_corners_single_league import evaluate_count_records
from scripts.train_goals_single_league import to_target_rows

DB_PATH = Path(__file__).resolve().parents[1] / "data" / "football.duckdb"

BASE_NAMES = (
    "own_cards_for_rate", "own_cards_against_rate", "own_cards_rolling5",
    "opp_cards_against_rate", "opp_cards_for_rate", "own_fouls_for_rate", "own_cards_per_foul",
    "referee_card_rate", "referee_effective_sample", "own_elo", "opp_elo",
    "own_rest_days", "own_matches_last_14d", "own_league_position", "is_home",
)

NEW_STATS_CANDIDATES = {
    "sot": build_shots_off_target_stat_rows,
    "saves": build_saves_stat_rows,
    "offsides": build_offsides_stat_rows,
    "shots_blocked": build_shots_blocked_stat_rows,
}
NEW_STATS_PRIOR = {"sot": 4.3, "saves": 3.4, "offsides": 1.9, "shots_blocked": 3.1}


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
    cards_target_all = build_cards_target(conn)
    cards_target_league = [r for r in cards_target_all if r.league_id == league_id and r.fixture_id in allowed and r.home_cards is not None and r.away_cards is not None]
    referee_by_fixture = {
        f.fixture_id: f
        for f in build_referee_card_rate_features(
            [r for r in cards_target_all if r.league_id == league_id],
            RefereeFeatureConfig(strategy=RefereeWindowStrategy.FULL_HISTORY_SHRINKAGE, min_sample=15.0),
        )
    }
    fouls_stat_rows = [r for r in build_fouls_stat_rows(conn) if r.league_id == league_id]
    fouls_form = build_form_features(fouls_stat_rows, elo_by_fixture, FormConfig(season_reset_retain_fraction=0.9, absolute_cold_start_prior=12.34))
    fouls_by_key = {(f.fixture_id, f.team_id): f for f in fouls_form}
    return elo_by_fixture, ctx_by_key, cards_target_all, cards_target_league, referee_by_fixture, fouls_by_key


def build_rows(cards_target_league, elo_by_fixture, ctx_by_key, cards_by_key, fouls_by_key, style_by_key, referee_by_fixture,
               extra_by_key=None, extra_names=()):
    extra_by_key = extra_by_key or {}
    rows = []
    for r in cards_target_league:
        ref = referee_by_fixture.get(r.fixture_id)
        ref_rate = ref.referee_card_rate if ref else 4.7
        ref_eff = ref.referee_effective_sample if ref else 0.0
        for team_id, opp_id, own_value, is_home in (
            (r.home_team_id, r.away_team_id, r.home_cards, True),
            (r.away_team_id, r.home_team_id, r.away_cards, False),
        ):
            own_c, opp_c = cards_by_key.get((r.fixture_id, team_id)), cards_by_key.get((r.fixture_id, opp_id))
            own_f = fouls_by_key.get((r.fixture_id, team_id))
            own_style = style_by_key.get((r.fixture_id, team_id))
            own_ctx = ctx_by_key.get((r.fixture_id, team_id))
            if own_c is None or opp_c is None or own_f is None or own_ctx is None:
                continue
            extra_row = extra_by_key.get((r.fixture_id, team_id))
            if extra_names and extra_row is None:
                continue
            own_elo, away_elo = elo_by_fixture.get(r.fixture_id, (1500.0, 1500.0))
            own_elo_val = own_elo if is_home else away_elo
            opp_elo_val = away_elo if is_home else own_elo
            base_feats = (
                own_c.value_for_rate, own_c.value_against_rate,
                own_c.value_for_rolling.get(5) if own_c.value_for_rolling.get(5) is not None else own_c.value_for_rate,
                opp_c.value_against_rate, opp_c.value_for_rate, own_f.value_for_rate,
                own_style.cards_per_foul if (own_style and own_style.cards_per_foul is not None) else 0.0,
                ref_rate, ref_eff, own_elo_val, opp_elo_val,
                float(own_ctx.rest_days) if own_ctx.rest_days is not None else 7.0,
                float(own_ctx.matches_last_14_days), float(own_ctx.league_position_before),
                1.0 if is_home else 0.0,
            )
            extra_feats = tuple(getattr(extra_row, name, 0.0) if extra_row else 0.0 for name in extra_names)
            rows.append(
                CountFeatureRow(fixture_id=r.fixture_id, league_id=r.league_id, starting_at=r.starting_at,
                                 team_id=team_id, is_home=is_home, value=own_value, features=base_feats + extra_feats)
            )
    return rows


def cards_tables(conn, cards_target_all, league_id, elo_by_fixture, half_life_days=60.0):
    cards_stat_rows = [r for r in build_cards_stat_rows(conn, cards_target_all) if r.league_id == league_id]
    cards_form = build_form_features(
        cards_stat_rows, elo_by_fixture,
        FormConfig(half_life_days=half_life_days, season_reset_retain_fraction=0.9, absolute_cold_start_prior=2.27),
    )
    cards_by_key = {(f.fixture_id, f.team_id): f for f in cards_form}
    style_by_key = {
        (f.fixture_id, f.team_id): f
        for f in build_style_features(
            {}, {},
            {(f.fixture_id, f.team_id): StyleInputRow(f.fixture_id, f.team_id, f.league_id, f.value_for_rate, f.value_against_rate) for f in cards_form},
            {},
        )
    }
    return cards_by_key, style_by_key


def experiment_a_half_life(conn, league_id, elo_by_fixture, ctx_by_key, cards_target_all, cards_target_league, fouls_by_key, referee_by_fixture, n_windows):
    print("\n=== Experimento A: half_life_days de Forma (tarjetas) ===")
    print(f"{'half_life_days':>15s} {'log_loss':>10s} {'auc':>8s} {'ece':>8s}")
    for half_life in (20.0, 30.0, 45.0, 60.0, 90.0, 120.0, 180.0):
        cards_by_key, style_by_key = cards_tables(conn, cards_target_all, league_id, elo_by_fixture, half_life_days=half_life)
        rows = build_rows(cards_target_league, elo_by_fixture, ctx_by_key, cards_by_key, fouls_by_key, style_by_key, referee_by_fixture)
        records = prediction_records_count(rows, feature_names=BASE_NAMES, n_windows=n_windows)
        m = evaluate_count_records(records, total_lines=TOTAL_LINES, side_lines=SIDE_LINES)
        print(f"{half_life:>15.0f} {m['log_loss']:>10.4f} {m['auc']:>8.3f} {m['ece']:>8.4f}")


def experiment_b_new_variables(conn, league_id, elo_by_fixture, ctx_by_key, cards_target_all, cards_target_league, fouls_by_key, referee_by_fixture, n_windows, best_half_life):
    print("\n=== Experimento B: variables nuevas (una a la vez) ===")
    cards_by_key, style_by_key = cards_tables(conn, cards_target_all, league_id, elo_by_fixture, half_life_days=best_half_life)

    base_rows = build_rows(cards_target_league, elo_by_fixture, ctx_by_key, cards_by_key, fouls_by_key, style_by_key, referee_by_fixture)
    base_records = prediction_records_count(base_rows, feature_names=BASE_NAMES, n_windows=n_windows)
    base_metrics = evaluate_count_records(base_records, total_lines=TOTAL_LINES, side_lines=SIDE_LINES)
    print(f"{'variante':>22s} {'log_loss':>10s} {'auc':>8s} {'ece':>8s}")
    print(f"{'base (15 features)':>22s} {base_metrics['log_loss']:>10.4f} {base_metrics['auc']:>8.3f} {base_metrics['ece']:>8.4f}")

    for stat_name, builder_fn in NEW_STATS_CANDIDATES.items():
        stat_rows = [r for r in builder_fn(conn) if r.league_id == league_id]
        stat_form = build_form_features(stat_rows, elo_by_fixture, FormConfig(season_reset_retain_fraction=0.7, absolute_cold_start_prior=NEW_STATS_PRIOR[stat_name]))
        stat_by_key = {(f.fixture_id, f.team_id): f for f in stat_form}
        names = (f"own_{stat_name}_for_rate", f"own_{stat_name}_against_rate", f"own_{stat_name}_rolling5")
        extra_by_key = {}
        for k, v in stat_by_key.items():
            rolling5 = v.value_for_rolling.get(5)
            extra_by_key[k] = type("E", (), {
                "value_for_rate": v.value_for_rate, "value_against_rate": v.value_against_rate,
                "rolling5": rolling5 if rolling5 is not None else v.value_for_rate,
            })
        rows = build_rows(
            cards_target_league, elo_by_fixture, ctx_by_key, cards_by_key, fouls_by_key, style_by_key, referee_by_fixture,
            extra_by_key=extra_by_key, extra_names=("value_for_rate", "value_against_rate", "rolling5"),
        )
        records = prediction_records_count(rows, feature_names=BASE_NAMES + names, n_windows=n_windows)
        m = evaluate_count_records(records, total_lines=TOTAL_LINES, side_lines=SIDE_LINES)
        delta = m["log_loss"] - base_metrics["log_loss"]
        print(f"{'+' + stat_name:>22s} {m['log_loss']:>10.4f} {m['auc']:>8.3f} {m['ece']:>8.4f}  (delta_log_loss={delta:+.4f})")

    # XI (alineacion)
    lineup_rows, quality_rows, fixture_rows = load_lineup_inputs(conn)
    xi_by_key = {(f.fixture_id, f.team_id): f for f in build_xi_features(lineup_rows, quality_rows, fixture_rows)}
    extra_by_key = {}
    for k, xi in xi_by_key.items():
        extra_by_key[k] = type("E", (), {
            "xi_continuity": xi.xi_continuity if xi.xi_continuity is not None else 0.0,
            "xi_delta": xi.xi_delta if xi.xi_delta is not None else 0.0,
            "xi_effective_sample": xi.xi_effective_sample if xi.xi_effective_sample is not None else 0.0,
            "xi_n_valid": xi.xi_n_valid if xi.xi_n_valid is not None else 0.0,
            "xi_attenuation": xi.xi_attenuation if xi.xi_attenuation is not None else 0.0,
            "xi_usual_absent_weight": xi.xi_usual_absent_weight if xi.xi_usual_absent_weight is not None else 0.0,
            "xi_new_starters_count": xi.xi_new_starters_count if xi.xi_new_starters_count is not None else 0.0,
            "xi_available": float(xi.xi_available),
        })
    rows = build_rows(
        cards_target_league, elo_by_fixture, ctx_by_key, cards_by_key, fouls_by_key, style_by_key, referee_by_fixture,
        extra_by_key=extra_by_key, extra_names=XI_FEATURE_NAMES,
    )
    records = prediction_records_count(rows, feature_names=BASE_NAMES + XI_FEATURE_NAMES, n_windows=n_windows)
    m = evaluate_count_records(records, total_lines=TOTAL_LINES, side_lines=SIDE_LINES)
    delta = m["log_loss"] - base_metrics["log_loss"]
    print(f"{'+xi (alineacion)':>22s} {m['log_loss']:>10.4f} {m['auc']:>8.3f} {m['ece']:>8.4f}  (delta_log_loss={delta:+.4f})")

    # trailing-reaction (adaptado de corners)
    flags = compute_trailed_at_some_point(conn, league_id)
    trailing_input = [
        TrailingInputRow(fixture_id=r.fixture_id, league_id=r.league_id, starting_at=r.starting_at, team_id=team_id, value=float(value), trailed_at_some_point=flags[(r.fixture_id, team_id)])
        for r in cards_target_league
        for team_id, value in ((r.home_team_id, r.home_cards), (r.away_team_id, r.away_cards))
        if (r.fixture_id, team_id) in flags
    ]
    trailing_by_key = {(f.fixture_id, f.team_id): f for f in build_trailing_reaction_features(trailing_input, TrailingReactionConfig(half_life_days=2000.0, min_sample=15.0))}
    extra_by_key = {k: type("E", (), {"trailing_value_rate": v.trailing_value_rate, "leading_value_rate": v.leading_value_rate}) for k, v in trailing_by_key.items()}
    rows = build_rows(
        cards_target_league, elo_by_fixture, ctx_by_key, cards_by_key, fouls_by_key, style_by_key, referee_by_fixture,
        extra_by_key=extra_by_key, extra_names=("trailing_value_rate", "leading_value_rate"),
    )
    names = ("own_cards_trailing_rate", "own_cards_leading_rate")
    records = prediction_records_count(rows, feature_names=BASE_NAMES + names, n_windows=n_windows)
    m = evaluate_count_records(records, total_lines=TOTAL_LINES, side_lines=SIDE_LINES)
    delta = m["log_loss"] - base_metrics["log_loss"]
    print(f"{'+trailing-reaction':>22s} {m['log_loss']:>10.4f} {m['auc']:>8.3f} {m['ece']:>8.4f}  (delta_log_loss={delta:+.4f})")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--league-id", type=int, required=True)
    parser.add_argument("--min-season", default=None)
    parser.add_argument("--exclude-season", action="append", default=[])
    parser.add_argument("--n-windows", type=int, default=6)
    parser.add_argument("--best-half-life", type=float, default=None, help="Si se sabe de antemano, salta experimento A")
    args = parser.parse_args()

    db = duckdb.connect(str(DB_PATH), read_only=True)
    df = load_clean_fixtures(db, league_id=args.league_id, min_season=args.min_season, exclude_seasons=args.exclude_season)
    target_rows = to_target_rows(df)

    elo_by_fixture, ctx_by_key, cards_target_all, cards_target_league, referee_by_fixture, fouls_by_key = build_common(db, target_rows, args.league_id)
    print(f"Partidos con target de tarjetas valido: {len(cards_target_league)}")

    best_half_life = args.best_half_life or 60.0
    if args.best_half_life is None:
        experiment_a_half_life(db, args.league_id, elo_by_fixture, ctx_by_key, cards_target_all, cards_target_league, fouls_by_key, referee_by_fixture, args.n_windows)

    experiment_b_new_variables(db, args.league_id, elo_by_fixture, ctx_by_key, cards_target_all, cards_target_league, fouls_by_key, referee_by_fixture, args.n_windows, best_half_life)


if __name__ == "__main__":
    main()
