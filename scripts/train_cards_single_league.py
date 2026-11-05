"""Modelo de tarjetas (LightGBM-NB) para UNA liga, mismo patron que corners:
limpieza -> features -> walk-forward honesto. Set BASE (15 features, sin
new_stats/XI todavia) -- igual que arrancamos corners antes de iterar.

Uso:
    python scripts/train_cards_single_league.py --league-id 564 \
        --min-season 2017/2018 --exclude-season 2016/2017
"""

import argparse
from pathlib import Path

import duckdb

from features.build_context_features import ContextMatchRow, build_context_features
from features.build_elo_features import build_elo_features
from features.build_form_features import FormConfig, build_form_features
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
from features.goals_target import build_goals_target
from features.referee import RefereeFeatureConfig, RefereeWindowStrategy
from features.team_match_stats import build_cards_stat_rows, build_fouls_stat_rows
from models.count_model import CountFeatureRow, prediction_records_count
from scripts.clean_league_data import load_clean_fixtures
from scripts.train_corners_single_league import evaluate_count_records
from scripts.train_goals_single_league import to_target_rows

DB_PATH = Path(__file__).resolve().parents[1] / "data" / "football.duckdb"

# trailing-reaction se adopta tras scripts/improve_cards_single_league.py:
# unica variable nueva que mejora ECE limpio (0.0151->0.0133, -12%) y log_loss
# (0.5075->0.5073) a la vez para La Liga. half_life_days=60 (default) ya era
# optimo -- el grid 20-180 no mostro mejora real. SOT/saves/offsides/
# shots_blocked/XI se probaron y NO justifican el costo (mezcla de mejoras
# marginales en una metrica a costa de la otra).
TRAILING_REACTION_CONFIG = TrailingReactionConfig(half_life_days=2000.0, min_sample=15.0)

CARDS_FEATURE_NAMES = (
    "own_cards_for_rate", "own_cards_against_rate", "own_cards_rolling5",
    "opp_cards_against_rate", "opp_cards_for_rate", "own_fouls_for_rate", "own_cards_per_foul",
    "referee_card_rate", "referee_effective_sample", "own_elo", "opp_elo",
    "own_rest_days", "own_matches_last_14d", "own_league_position", "is_home",
    "own_cards_trailing_rate", "own_cards_leading_rate",
)
TOTAL_LINES = [1.5, 2.5, 3.5, 4.5, 5.5, 6.5]
SIDE_LINES = [0.5, 1.5, 2.5, 3.5, 4.5]


def build_cards_rows(
    conn, target_rows, league_id: int,
    cards_form_half_life_days: float = 60.0,
    include_trailing: bool = True,
    trailing_config: TrailingReactionConfig | None = None,
    virtual_row=None,
    virtual_referee_id: int | None = None,
) -> list[CountFeatureRow]:
    """``virtual_row``: ver docstring de build_corners_rows -- mismo patron
    para servir un partido sin jugar (scripts/predict_per_league.py).
    ``virtual_referee_id``: si se conoce el arbitro asignado al partido
    virtual, se usa su tasa de tarjetas real en vez del prior neutral de
    liga (fallback cuando es None o el arbitro no tiene historial)."""
    allowed_fixture_ids = {r.fixture_id for r in target_rows}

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

    cards_target_all = build_cards_target(conn)
    cards_target_league = [r for r in cards_target_all if r.league_id == league_id and r.fixture_id in allowed_fixture_ids]
    print(f"Partidos con target de tarjetas valido: {len(cards_target_league)} / {len(allowed_fixture_ids)}")

    referee_pool = [r for r in cards_target_all if r.league_id == league_id]
    if virtual_row is not None:
        from features.cards_target import CardsTargetRow
        from features.build_form_features import TeamStatMatchRow

        _virtual_cards = CardsTargetRow(
            fixture_id=virtual_row.fixture_id, league_id=virtual_row.league_id, starting_at=virtual_row.starting_at,
            referee_canonical_id=virtual_referee_id, cards_total=0, source="events", target_uncertain=False,
            home_team_id=virtual_row.home_team_id, away_team_id=virtual_row.away_team_id,
            home_cards=0, away_cards=0,
        )
        referee_pool = referee_pool + [_virtual_cards]
        cards_target_league = cards_target_league + [_virtual_cards]
        _vr_stat = TeamStatMatchRow(
            fixture_id=virtual_row.fixture_id, league_id=virtual_row.league_id, season_id=virtual_row.season_id,
            starting_at=virtual_row.starting_at, home_team_id=virtual_row.home_team_id, away_team_id=virtual_row.away_team_id,
            home_value=None, away_value=None,
        )

    referee_by_fixture = {
        f.fixture_id: f
        for f in build_referee_card_rate_features(
            referee_pool,
            RefereeFeatureConfig(strategy=RefereeWindowStrategy.FULL_HISTORY_SHRINKAGE, min_sample=15.0),
        )
    }

    cards_stat_rows = [r for r in build_cards_stat_rows(conn, cards_target_all) if r.league_id == league_id]
    fouls_stat_rows = [r for r in build_fouls_stat_rows(conn) if r.league_id == league_id]
    if virtual_row is not None:
        cards_stat_rows = cards_stat_rows + [_vr_stat]
        fouls_stat_rows = fouls_stat_rows + [_vr_stat]
    cards_form = build_form_features(
        cards_stat_rows, elo_by_fixture,
        FormConfig(half_life_days=cards_form_half_life_days, season_reset_retain_fraction=0.9, absolute_cold_start_prior=2.27),
    )
    fouls_form = build_form_features(fouls_stat_rows, elo_by_fixture, FormConfig(season_reset_retain_fraction=0.9, absolute_cold_start_prior=12.34))
    cards_by_key = {(f.fixture_id, f.team_id): f for f in cards_form}
    fouls_by_key = {(f.fixture_id, f.team_id): f for f in fouls_form}

    style_by_key = {
        (f.fixture_id, f.team_id): f
        for f in build_style_features(
            {}, {},
            {(f.fixture_id, f.team_id): StyleInputRow(f.fixture_id, f.team_id, f.league_id, f.value_for_rate, f.value_against_rate) for f in cards_form},
            {(f.fixture_id, f.team_id): StyleInputRow(f.fixture_id, f.team_id, f.league_id, f.value_for_rate, f.value_against_rate) for f in fouls_form},
        )
    }

    trailing_by_key: dict = {}
    if include_trailing:
        trailed_flags = compute_trailed_at_some_point(conn, league_id)
        if virtual_row is not None:
            trailed_flags = dict(trailed_flags)
            trailed_flags.setdefault((virtual_row.fixture_id, virtual_row.home_team_id), False)
            trailed_flags.setdefault((virtual_row.fixture_id, virtual_row.away_team_id), False)
        trailing_input = [
            TrailingInputRow(
                fixture_id=r.fixture_id, league_id=r.league_id, starting_at=r.starting_at,
                team_id=team_id, value=float(value), trailed_at_some_point=trailed_flags[(r.fixture_id, team_id)],
            )
            for r in cards_target_league
            for team_id, value in ((r.home_team_id, r.home_cards), (r.away_team_id, r.away_cards))
            if (r.fixture_id, team_id) in trailed_flags and value is not None  # sin reparto por equipo, como abajo
        ]
        trailing_by_key = {
            (f.fixture_id, f.team_id): f
            for f in build_trailing_reaction_features(trailing_input, trailing_config or TRAILING_REACTION_CONFIG)
        }

    rows: list[CountFeatureRow] = []
    for r in cards_target_league:
        if r.home_cards is None or r.away_cards is None:
            continue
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
            own_trailing = trailing_by_key.get((r.fixture_id, team_id)) if include_trailing else None
            if own_c is None or opp_c is None or own_f is None or own_ctx is None or (include_trailing and own_trailing is None):
                continue
            own_elo, away_elo = elo_by_fixture.get(r.fixture_id, (1500.0, 1500.0))
            own_elo_val = own_elo if is_home else away_elo
            opp_elo_val = away_elo if is_home else own_elo
            features = (
                own_c.value_for_rate, own_c.value_against_rate,
                own_c.value_for_rolling.get(5) if own_c.value_for_rolling.get(5) is not None else own_c.value_for_rate,
                opp_c.value_against_rate, opp_c.value_for_rate, own_f.value_for_rate,
                own_style.cards_per_foul if (own_style and own_style.cards_per_foul is not None) else 0.0,
                ref_rate, ref_eff, own_elo_val, opp_elo_val,
                float(own_ctx.rest_days) if own_ctx.rest_days is not None else 7.0,
                float(own_ctx.matches_last_14_days), float(own_ctx.league_position_before),
                1.0 if is_home else 0.0,
            ) + (
                (own_trailing.trailing_value_rate, own_trailing.leading_value_rate) if include_trailing else ()
            )
            rows.append(
                CountFeatureRow(fixture_id=r.fixture_id, league_id=r.league_id, starting_at=r.starting_at,
                                 team_id=team_id, is_home=is_home, value=own_value, features=features)
            )
    return rows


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

    rows = build_cards_rows(db, target_rows, args.league_id)
    print(f"Filas de entrenamiento (2 por partido): {len(rows)}")

    records = prediction_records_count(rows, feature_names=CARDS_FEATURE_NAMES, n_windows=args.n_windows)
    metrics = evaluate_count_records(records, total_lines=TOTAL_LINES, side_lines=SIDE_LINES)
    print("\n=== Tarjetas LightGBM-NB, La Liga (walk-forward) ===")
    for k, v in metrics.items():
        print(f"  {k}: {v}")


if __name__ == "__main__":
    main()
