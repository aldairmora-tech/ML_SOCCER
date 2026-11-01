"""Modelo de corners (LightGBM-NB) para UNA liga, mismo patron que el de
goles: limpieza -> features -> walk-forward honesto. Reusa
models/count_model.py (ya genera records walk-forward) y
models/count_lines.py (derivador NB de lineas), igual que produccion.

Uso:
    python scripts/train_corners_single_league.py --league-id 564 \
        --min-season 2017/2018 --exclude-season 2016/2017
"""

import argparse
from collections import defaultdict
from pathlib import Path

import duckdb

from features.build_context_features import ContextMatchRow, build_context_features
from features.build_elo_features import build_elo_features
from features.build_form_features import FormConfig, build_form_features
from features.build_style_features import StyleInputRow, build_style_features
from features.build_trailing_reaction_features import (
    TrailingInputRow,
    TrailingReactionConfig,
    build_trailing_reaction_features,
    compute_trailed_at_some_point,
)
from features.corners_target import build_corners_target
from features.elo import EloConfig
from features.team_match_stats import build_corners_stat_rows, build_shots_stat_rows
from models.count_dispersion import estimate_alpha_method_of_moments
from models.count_lines import build_count_matrix, derive_count_lines_from_matrix
from models.count_model import CountFeatureRow, prediction_records_count
from models.metrics import aggregate_metrics
from scripts.clean_league_data import load_clean_fixtures
from scripts.train_goals_single_league import to_target_rows

DB_PATH = Path(__file__).resolve().parents[1] / "data" / "football.duckdb"

# half_life_days=90 (no 60 default) y las 2 features de trailing-reaction
# se adoptan tras scripts/improve_corners_single_league.py: ganan log_loss
# Y auc Y ece juntos vs. la config original (0.5590->0.5566, 0.780->0.782,
# 0.0193->0.0189) para La Liga. SOT/posesion/pases se probaron y NO
# aportaron (overfitting con ~3,420 partidos de una sola liga).
CORNERS_FORM_HALF_LIFE_DAYS = 90.0
TRAILING_REACTION_CONFIG = TrailingReactionConfig(half_life_days=2000.0, min_sample=15.0)

CORNERS_FEATURE_NAMES = (
    "own_corners_for_rate", "own_corners_against_rate", "own_corners_rolling5",
    "opp_corners_against_rate", "opp_corners_for_rate", "own_shots_for_rate", "own_corners_per_shot",
    "own_elo", "opp_elo", "own_rest_days", "own_matches_last_14d", "own_league_position", "is_home",
    "own_corners_trailing_rate", "own_corners_leading_rate",
)
TOTAL_LINES = [6.5, 7.5, 8.5, 9.5, 10.5, 11.5, 12.5, 13.5]
SIDE_LINES = [2.5, 3.5, 4.5, 5.5, 6.5, 7.5]


def build_corners_rows(
    conn, target_rows, league_id: int,
    corners_form_half_life_days: float = CORNERS_FORM_HALF_LIFE_DAYS,
    include_trailing: bool = True,
    trailing_config: TrailingReactionConfig | None = None,
    virtual_row=None,
) -> list[CountFeatureRow]:
    """``virtual_row`` (opcional): un GoalsTargetRow con fixture_id=-1 para
    un partido SIN jugar (uso de scripts/predict_per_league.py) -- se
    inyecta en los engines de Forma (con value=None, "sin observacion",
    nunca contamina el historial) y en la iteracion final, para poder leer
    el vector de features del partido hipotetico sin reescribir el motor."""
    elo_by_fixture = {f.fixture_id: (f.home_elo_prior, f.away_elo_prior) for f in build_elo_features(target_rows, EloConfig())}
    allowed_fixture_ids = {r.fixture_id for r in target_rows}

    ctx_rows = [
        ContextMatchRow(
            fixture_id=r.fixture_id, league_id=r.league_id, season_id=r.season_id,
            starting_at=r.starting_at, home_team_id=r.home_team_id, away_team_id=r.away_team_id,
            home_goals=r.home_goals, away_goals=r.away_goals, is_cup_competition=False,
        )
        for r in target_rows
    ]
    ctx_by_key = {(f.fixture_id, f.team_id): f for f in build_context_features(ctx_rows)}

    corners_stat_rows = [r for r in build_corners_stat_rows(conn) if r.league_id == league_id]
    shots_stat_rows = [r for r in build_shots_stat_rows(conn) if r.league_id == league_id]
    if virtual_row is not None:
        from features.build_form_features import TeamStatMatchRow

        _vr = TeamStatMatchRow(
            fixture_id=virtual_row.fixture_id, league_id=virtual_row.league_id, season_id=virtual_row.season_id,
            starting_at=virtual_row.starting_at, home_team_id=virtual_row.home_team_id, away_team_id=virtual_row.away_team_id,
            home_value=None, away_value=None,
        )
        corners_stat_rows = corners_stat_rows + [_vr]
        shots_stat_rows = shots_stat_rows + [_vr]
    corners_form = build_form_features(
        corners_stat_rows, elo_by_fixture,
        FormConfig(half_life_days=corners_form_half_life_days, season_reset_retain_fraction=0.7, absolute_cold_start_prior=4.93),
    )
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

    corners_target_all = build_corners_target(conn)
    corners_target_league = [r for r in corners_target_all if r.league_id == league_id and r.fixture_id in allowed_fixture_ids]
    print(f"Partidos con target de corners valido: {len(corners_target_league)} / {len(allowed_fixture_ids)}")
    if virtual_row is not None:
        from features.corners_target import CornersTargetRow

        corners_target_league = corners_target_league + [
            CornersTargetRow(
                fixture_id=virtual_row.fixture_id, league_id=virtual_row.league_id, starting_at=virtual_row.starting_at,
                home_team_id=virtual_row.home_team_id, away_team_id=virtual_row.away_team_id,
                home_corners=0, away_corners=0, corners_total=0,
            )
        ]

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
            for r in corners_target_league
            for team_id, value in ((r.home_team_id, r.home_corners), (r.away_team_id, r.away_corners))
            if (r.fixture_id, team_id) in trailed_flags
        ]
        trailing_by_key = {
            (f.fixture_id, f.team_id): f
            for f in build_trailing_reaction_features(trailing_input, trailing_config or TRAILING_REACTION_CONFIG)
        }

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
            own_trailing = trailing_by_key.get((r.fixture_id, team_id)) if include_trailing else None
            if own_c is None or opp_c is None or own_s is None or own_ctx is None or (include_trailing and own_trailing is None):
                continue
            own_elo, away_elo = elo_by_fixture.get(r.fixture_id, (1500.0, 1500.0))
            own_elo_val = own_elo if is_home else away_elo
            opp_elo_val = away_elo if is_home else own_elo
            features = (
                own_c.value_for_rate, own_c.value_against_rate,
                own_c.value_for_rolling.get(5) if own_c.value_for_rolling.get(5) is not None else own_c.value_for_rate,
                opp_c.value_against_rate, opp_c.value_for_rate, own_s.value_for_rate,
                own_style.corners_per_shot if (own_style and own_style.corners_per_shot is not None) else 0.0,
                own_elo_val, opp_elo_val,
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


def evaluate_count_records(records, total_lines=None, side_lines=None) -> dict:
    total_lines = total_lines if total_lines is not None else TOTAL_LINES
    side_lines = side_lines if side_lines is not None else SIDE_LINES
    by_fixture: dict[int, dict[bool, object]] = defaultdict(dict)
    for r in records:
        by_fixture[r.fixture_id][r.is_home] = r

    total_probs, total_outs = defaultdict(list), defaultdict(list)
    side_probs, side_outs = defaultdict(list), defaultdict(list)
    for fixture_id, sides in by_fixture.items():
        if True not in sides or False not in sides:
            continue
        home, away = sides[True], sides[False]
        matrix = build_count_matrix(home.mu, home.alpha, away.mu, away.alpha)
        lines = derive_count_lines_from_matrix(matrix, total_lines, side_lines)
        total = home.value + away.value
        for line in total_lines:
            total_probs[line].append(lines.total_over[line])
            total_outs[line].append(total > line)
        for line in side_lines:
            side_probs[("home", line)].append(lines.home_over[line])
            side_outs[("home", line)].append(home.value > line)
            side_probs[("away", line)].append(lines.away_over[line])
            side_outs[("away", line)].append(away.value > line)

    pooled_probs = [p for probs in total_probs.values() for p in probs] + [p for probs in side_probs.values() for p in probs]
    pooled_outs = [o for outs in total_outs.values() for o in outs] + [o for outs in side_outs.values() for o in outs]
    agg = aggregate_metrics(pooled_probs, pooled_outs)
    agg["n_fixtures"] = len(by_fixture)
    return agg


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

    rows = build_corners_rows(db, target_rows, args.league_id)
    print(f"Filas de entrenamiento (2 por partido): {len(rows)}")

    records = prediction_records_count(rows, feature_names=CORNERS_FEATURE_NAMES, n_windows=args.n_windows)
    metrics = evaluate_count_records(records)
    print("\n=== Corners LightGBM-NB, La Liga (walk-forward) ===")
    for k, v in metrics.items():
        print(f"  {k}: {v}")

    global_alpha = estimate_alpha_method_of_moments([float(r.value) for r in rows], [r.value for r in rows])
    print(f"\n(referencia) alpha global NB sobre y vs y (diagnostico de sobredispersion cruda): {global_alpha:.4f}")


if __name__ == "__main__":
    main()
