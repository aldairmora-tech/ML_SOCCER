"""Evaluacion offline de calidad predictiva UEFA; no calcula ROI ni pick candidates.

Usa tres ventanas cronologicas disjuntas por competicion. Los targets son
solo temporadas completas. Elo, forma, descanso y congestion se construyen
con el historial previo de todos los equipos por ``team_id``; los modelos se
ajustan solo con partidos de la competicion evaluada. Se omite la posicion
de tabla de corners/tarjetas porque no representa una tabla domestica.

Las vueltas se dejan como baseline sin ajuste por marcador agregado y se
reportan por separado. Para Dixon-Coles, los partidos neutrales no entran
al ajuste de ataque/defensa y reciben home_advantage=0 al predecir.

Uso:
    .venv/Scripts/python scripts/evaluate_european_competitions_quality.py
    .venv/Scripts/python scripts/evaluate_european_competitions_quality.py --league-ids 2 5 2286
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import duckdb

from features.build_context_features import ContextMatchRow, build_context_features
from features.build_elo_features import build_elo_features
from features.build_form_features import FormConfig, TeamStatMatchRow, build_form_features
from features.build_referee_features import build_referee_card_rate_features
from features.build_style_features import StyleInputRow, build_style_features
from features.cards_target import CardsTargetRow, build_cards_target
from features.corners_target import CornersTargetRow, build_corners_target
from features.elo import EloConfig
from features.goals_target import GoalsTargetRow, build_goals_target
from features.referee import RefereeFeatureConfig, RefereeWindowStrategy
from features.team_match_stats import (
    build_cards_stat_rows,
    build_corners_stat_rows,
    build_fouls_stat_rows,
    build_shots_stat_rows,
)
from models.baselines import GoalPrediction, LeagueBaseRate, TeamMeanPoisson
from models.count_dispersion import estimate_alpha_method_of_moments
from models.count_lines import build_count_matrix, derive_count_lines_from_matrix
from models.count_model import CountFeatureRow, CountModel, CountPredictionRecord
from models.dixon_coles import DixonColesConfig, DixonColesParams, fit_dixon_coles
from models.metrics import aggregate_metrics
from models.score_lines import build_score_matrix, tau
from models.walk_forward import (
    PredictionRecord,
    aggregate_metrics_by_lines,
    evaluate_1x2,
    evaluate_by_line,
)
from models.walk_forward_windows import split_window_cuts
from scripts.clean_league_data import load_clean_fixtures
from scripts.train_cards_single_league import CARDS_FEATURE_NAMES as _CARDS_FULL_FEATURE_NAMES
from scripts.train_corners_single_league import CORNERS_FEATURE_NAMES as _CORNERS_FULL_FEATURE_NAMES
from scripts.train_goals_single_league import to_target_rows

ROOT = Path(__file__).resolve().parents[1]
DB_PATH = ROOT / "data" / "football.duckdb"
EUROPEAN_COMPETITIONS = {
    2: "Champions League",
    5: "Europa League",
    2286: "Conference League",
}
N_WINDOWS = 3
GOALS_CONFIG = DixonColesConfig()

# Base feature set: conserva la arquitectura existente, omite posicion de
# tabla (inexistente para un torneo de clubes) y omite trailing-reaction,
# que es una feature adicional, no parte del primer baseline.
CORNERS_FEATURE_NAMES = tuple(
    name for name in _CORNERS_FULL_FEATURE_NAMES
    if name not in {"own_league_position", "own_corners_trailing_rate", "own_corners_leading_rate"}
)
CARDS_FEATURE_NAMES = tuple(
    name for name in _CARDS_FULL_FEATURE_NAMES
    if name not in {"own_league_position", "own_cards_trailing_rate", "own_cards_leading_rate"}
)
CORNERS_TOTAL_LINES = [6.5, 7.5, 8.5, 9.5, 10.5, 11.5, 12.5, 13.5]
CORNERS_SIDE_LINES = [2.5, 3.5, 4.5, 5.5, 6.5, 7.5]
CARDS_TOTAL_LINES = [1.5, 2.5, 3.5, 4.5, 5.5, 6.5]
CARDS_SIDE_LINES = [0.5, 1.5, 2.5, 3.5, 4.5]


def _date(value: datetime | None) -> str | None:
    return value.isoformat(sep=" ") if value is not None else None


def _shared_season_id(starting_at: datetime) -> int:
    """Alinea la temporada de clubes para evitar shocks por IDs de liga distintos.

    Los season_id de SportMonks son propios de cada competicion: si se
    mezclan sin normalizar, el historial se contrae cada vez que el mismo
    equipo alterna liga domestica y torneo UEFA. Para clubes europeos usamos
    el año de inicio de temporada julio-junio como clave compartida.
    """
    return starting_at.year if starting_at.month >= 7 else starting_at.year - 1


def _with_shared_season_ids(rows: list[TeamStatMatchRow]) -> list[TeamStatMatchRow]:
    return [
        TeamStatMatchRow(
            fixture_id=r.fixture_id, league_id=r.league_id,
            season_id=_shared_season_id(r.starting_at), starting_at=r.starting_at,
            home_team_id=r.home_team_id, away_team_id=r.away_team_id,
            home_value=r.home_value, away_value=r.away_value,
        )
        for r in rows
    ]


def _goal_prediction(params: DixonColesParams, home_id: int, away_id: int, neutral: bool) -> GoalPrediction:
    alpha_h = params.attack.get(home_id, 0.0)
    beta_a = params.defense.get(away_id, 0.0)
    alpha_a = params.attack.get(away_id, 0.0)
    beta_h = params.defense.get(home_id, 0.0)
    home_advantage = 0.0 if neutral else params.home_advantage
    lam_home = math.exp(alpha_h + beta_a + home_advantage)
    lam_away = math.exp(alpha_a + beta_h)
    matrix = build_score_matrix(lam_home, lam_away, GOALS_CONFIG.max_goals)
    adjusted = [row[:] for row in matrix]
    for i in range(min(2, GOALS_CONFIG.max_goals + 1)):
        for j in range(min(2, GOALS_CONFIG.max_goals + 1)):
            adjusted[i][j] = matrix[i][j] * tau(i, j, lam_home, lam_away, params.rho)
    return GoalPrediction(lam_home, lam_away, adjusted, params.rho)


def _goal_metrics(rows: list[GoalsTargetRow], predictions: dict[int, GoalPrediction]) -> dict:
    records = [
        PredictionRecord(
            fixture_id=r.fixture_id, league_id=r.league_id, starting_at=r.starting_at,
            home_team_id=r.home_team_id, away_team_id=r.away_team_id,
            home_goals=r.home_goals, away_goals=r.away_goals, model="model", pred=predictions[r.fixture_id],
        )
        for r in rows if r.fixture_id in predictions
    ]
    if not records:
        return {"n_fixtures": 0}
    return {
        "n_fixtures": len(records),
        "1x2": evaluate_1x2(records),
        "all_totals_and_btts": aggregate_metrics_by_lines(
            records, [f"total_over_{line:g}" for line in (0.5, 1.5, 2.5, 3.5, 4.5, 5.5)] + ["btts"]
        ),
        "by_line": evaluate_by_line(records),
    }


def _goal_strata(
    rows: list[GoalsTargetRow],
    dc_predictions: dict[int, GoalPrediction],
    flags: dict[int, tuple[bool, bool, int | None]],
    seasons: dict[int, str],
) -> dict:
    result: dict[str, dict] = {}
    groups: dict[str, list[GoalsTargetRow]] = defaultdict(list)
    for row in rows:
        neutral, second_leg, _aggregate_id = flags.get(row.fixture_id, (False, False, None))
        groups[f"neutral={str(neutral).lower()}"].append(row)
        groups[f"second_leg={str(second_leg).lower()}"].append(row)
        season = seasons.get(row.fixture_id, "")
        groups["format_swiss_2024_25_plus" if season[:4].isdigit() and int(season[:4]) >= 2024 else "format_pre_swiss"].append(row)
    for name, group_rows in groups.items():
        if len(group_rows) < 10:
            continue
        result[name] = _goal_metrics(group_rows, dc_predictions)
    return result


def _cross_league_history_summary(
    all_goals: list[GoalsTargetRow], target_rows: list[GoalsTargetRow], league_id: int
) -> dict:
    by_team_all: dict[int, list[datetime]] = defaultdict(list)
    by_team_comp: dict[tuple[int, int], list[datetime]] = defaultdict(list)
    for row in all_goals:
        by_team_all[row.home_team_id].append(row.starting_at)
        by_team_all[row.away_team_id].append(row.starting_at)
        by_team_comp[(row.home_team_id, row.league_id)].append(row.starting_at)
        by_team_comp[(row.away_team_id, row.league_id)].append(row.starting_at)
    for dates in by_team_all.values():
        dates.sort()
    for dates in by_team_comp.values():
        dates.sort()

    from bisect import bisect_left

    counts: list[int] = []
    for row in target_rows:
        for team_id in (row.home_team_id, row.away_team_id):
            all_prior = bisect_left(by_team_all.get(team_id, []), row.starting_at)
            comp_prior = bisect_left(by_team_comp.get((team_id, league_id), []), row.starting_at)
            counts.append(max(0, all_prior - comp_prior))
    return {
        "team_appearances": len(counts),
        "median_prior_matches_outside_competition": statistics.median(counts) if counts else None,
        "pct_with_5plus_prior_matches_outside_competition": (
            sum(c >= 5 for c in counts) / len(counts) if counts else None
        ),
        "note": "Mide disponibilidad de historial; los modelos de goles DC se ajustan solo con la competicion.",
    }


def _build_goal_window_results(
    league_id: int,
    rows: list[GoalsTargetRow],
    all_goal_rows: list[GoalsTargetRow],
    windows: list[tuple[datetime, datetime]],
    flags: dict[int, tuple[bool, bool, int | None]],
    seasons: dict[int, str],
) -> list[dict]:
    output = []
    for window_number, (fit_until, test_until) in enumerate(windows, 1):
        train = [r for r in rows if r.starting_at <= fit_until]
        test = [r for r in rows if fit_until < r.starting_at <= test_until]
        pooled_train = [r for r in all_goal_rows if r.starting_at <= fit_until]
        if len(train) < 50 or not test:
            output.append({"window": window_number, "fit_until": _date(fit_until), "skipped": "muestra insuficiente"})
            continue

        league_base = LeagueBaseRate()
        team_comp = TeamMeanPoisson()
        team_pooled = TeamMeanPoisson()
        for row in train:
            league_base.update(row)
            team_comp.update(row)
        for row in pooled_train:
            team_pooled.update(row)

        preds: dict[str, dict[int, GoalPrediction]] = {
            "league_base": {}, "team_poisson_competition": {}, "team_poisson_pooled": {}, "dixon_coles": {},
        }
        for row in test:
            neutral = flags.get(row.fixture_id, (False, False, None))[0]
            preds["league_base"][row.fixture_id] = league_base.predict(league_id)
            preds["team_poisson_competition"][row.fixture_id] = team_comp.predict(
                row.home_team_id, row.away_team_id, league_id, row.starting_at
            )
            preds["team_poisson_pooled"][row.fixture_id] = team_pooled.predict(
                row.home_team_id, row.away_team_id, league_id, row.starting_at
            )

        # Una sede neutral no participa en la estimacion de fuerza de equipo
        # y se predice con home_advantage=0. La definicion no queda limitada
        # a las finales: usa la bandera real de cada fixture.
        train_for_dc = [r for r in train if not flags.get(r.fixture_id, (False, False, None))[0]]
        params = fit_dixon_coles(train_for_dc, league_id, GOALS_CONFIG)
        for row in test:
            neutral = flags.get(row.fixture_id, (False, False, None))[0]
            preds["dixon_coles"][row.fixture_id] = _goal_prediction(
                params, row.home_team_id, row.away_team_id, neutral
            )

        model_metrics = {name: _goal_metrics(test, model_preds) for name, model_preds in preds.items()}
        output.append({
            "window": window_number,
            "train_end": _date(max(r.starting_at for r in train)),
            "test_start": _date(min(r.starting_at for r in test)),
            "test_end": _date(max(r.starting_at for r in test)),
            "n_train_fixtures": len(train),
            "n_dc_train_non_neutral": len(train_for_dc),
            "n_test_fixtures": len(test),
            "models": model_metrics,
            "dixon_coles_strata": _goal_strata(test, preds["dixon_coles"], flags, seasons),
        })
    return output


def _stat_rows_for_context(all_goal_rows: list[GoalsTargetRow]) -> list[ContextMatchRow]:
    european_ids = set(EUROPEAN_COMPETITIONS)
    return [
        ContextMatchRow(
            fixture_id=r.fixture_id, league_id=r.league_id, season_id=_shared_season_id(r.starting_at),
            starting_at=r.starting_at, home_team_id=r.home_team_id, away_team_id=r.away_team_id,
            home_goals=r.home_goals, away_goals=r.away_goals,
            is_cup_competition=r.league_id in european_ids,
        )
        for r in all_goal_rows
    ]


def _form_style_inputs(rows) -> dict[tuple[int, int], StyleInputRow]:
    return {
        (r.fixture_id, r.team_id): StyleInputRow(
            fixture_id=r.fixture_id, team_id=r.team_id, league_id=r.league_id,
            value_for_rate=r.value_for_rate, value_against_rate=r.value_against_rate,
        )
        for r in rows
    }


def _count_rows_for_competition(
    league_id: int,
    clean_fixture_ids: set[int],
    goal_rows_by_fixture: dict[int, GoalsTargetRow],
    corners_targets: list[CornersTargetRow],
    cards_targets: list[CardsTargetRow],
    elo_by_fixture: dict[int, tuple[float, float]],
    ctx_by_key: dict,
    corners_form_by_key: dict,
    shots_form_by_key: dict,
    corners_style_by_key: dict,
    cards_form_by_key: dict,
    fouls_form_by_key: dict,
    cards_style_by_key: dict,
    referee_by_fixture: dict,
) -> tuple[list[CountFeatureRow], list[CountFeatureRow]]:
    corners_rows: list[CountFeatureRow] = []
    for target in corners_targets:
        if target.league_id != league_id or target.fixture_id not in clean_fixture_ids:
            continue
        goal = goal_rows_by_fixture.get(target.fixture_id)
        if goal is None:
            continue
        home_elo, away_elo = elo_by_fixture.get(target.fixture_id, (1500.0, 1500.0))
        for team_id, own_value, is_home, own_elo, opp_elo in (
            (target.home_team_id, target.home_corners, True, home_elo, away_elo),
            (target.away_team_id, target.away_corners, False, away_elo, home_elo),
        ):
            own_c = corners_form_by_key.get((target.fixture_id, team_id))
            opp_c = corners_form_by_key.get((target.fixture_id, target.away_team_id if is_home else target.home_team_id))
            own_s = shots_form_by_key.get((target.fixture_id, team_id))
            own_style = corners_style_by_key.get((target.fixture_id, team_id))
            own_ctx = ctx_by_key.get((target.fixture_id, team_id))
            if own_c is None or opp_c is None or own_s is None or own_ctx is None:
                continue
            full_features = (
                own_c.value_for_rate, own_c.value_against_rate,
                own_c.value_for_rolling.get(5) if own_c.value_for_rolling.get(5) is not None else own_c.value_for_rate,
                opp_c.value_against_rate, opp_c.value_for_rate, own_s.value_for_rate,
                own_style.corners_per_shot if (own_style and own_style.corners_per_shot is not None) else 0.0,
                own_elo, opp_elo,
                float(own_ctx.rest_days) if own_ctx.rest_days is not None else 7.0,
                float(own_ctx.matches_last_14_days), float(own_ctx.league_position_before),
                1.0 if is_home else 0.0,
            )
            selected = tuple(value for name, value in zip(_CORNERS_FULL_FEATURE_NAMES, full_features) if name in CORNERS_FEATURE_NAMES)
            corners_rows.append(CountFeatureRow(
                target.fixture_id, league_id, target.starting_at, team_id, is_home, own_value, selected
            ))

    cards_rows: list[CountFeatureRow] = []
    for target in cards_targets:
        if target.league_id != league_id or target.fixture_id not in clean_fixture_ids:
            continue
        if target.home_cards is None or target.away_cards is None:
            continue
        home_elo, away_elo = elo_by_fixture.get(target.fixture_id, (1500.0, 1500.0))
        ref = referee_by_fixture.get(target.fixture_id)
        referee_rate = ref.referee_card_rate if ref is not None else 4.7
        referee_sample = ref.referee_effective_sample if ref is not None else 0.0
        for team_id, opp_id, own_value, is_home, own_elo, opp_elo in (
            (target.home_team_id, target.away_team_id, target.home_cards, True, home_elo, away_elo),
            (target.away_team_id, target.home_team_id, target.away_cards, False, away_elo, home_elo),
        ):
            own_c = cards_form_by_key.get((target.fixture_id, team_id))
            opp_c = cards_form_by_key.get((target.fixture_id, opp_id))
            own_f = fouls_form_by_key.get((target.fixture_id, team_id))
            own_style = cards_style_by_key.get((target.fixture_id, team_id))
            own_ctx = ctx_by_key.get((target.fixture_id, team_id))
            if own_c is None or opp_c is None or own_f is None or own_ctx is None:
                continue
            full_features = (
                own_c.value_for_rate, own_c.value_against_rate,
                own_c.value_for_rolling.get(5) if own_c.value_for_rolling.get(5) is not None else own_c.value_for_rate,
                opp_c.value_against_rate, opp_c.value_for_rate, own_f.value_for_rate,
                own_style.cards_per_foul if (own_style and own_style.cards_per_foul is not None) else 0.0,
                referee_rate, referee_sample, own_elo, opp_elo,
                float(own_ctx.rest_days) if own_ctx.rest_days is not None else 7.0,
                float(own_ctx.matches_last_14_days), float(own_ctx.league_position_before),
                1.0 if is_home else 0.0,
            )
            selected = tuple(value for name, value in zip(_CARDS_FULL_FEATURE_NAMES, full_features) if name in CARDS_FEATURE_NAMES)
            cards_rows.append(CountFeatureRow(
                target.fixture_id, league_id, target.starting_at, team_id, is_home, own_value, selected
            ))
    return corners_rows, cards_rows


def _count_metrics(records: list[CountPredictionRecord], total_lines: list[float], side_lines: list[float]) -> dict:
    by_fixture: dict[int, dict[bool, CountPredictionRecord]] = defaultdict(dict)
    for row in records:
        by_fixture[row.fixture_id][row.is_home] = row
    total_probs: dict[tuple[float, str], list[float]] = defaultdict(list)
    total_outcomes: dict[tuple[float, str], list[bool]] = defaultdict(list)
    side_probs: dict[tuple[str, float, str], list[float]] = defaultdict(list)
    side_outcomes: dict[tuple[str, float, str], list[bool]] = defaultdict(list)
    fixture_count = 0
    for sides in by_fixture.values():
        if True not in sides or False not in sides:
            continue
        home, away = sides[True], sides[False]
        fixture_count += 1
        lines = derive_count_lines_from_matrix(
            build_count_matrix(home.mu, home.alpha, away.mu, away.alpha), total_lines, side_lines
        )
        actual_total = home.value + away.value
        for line in total_lines:
            p_over = lines.total_over[line]
            outcome_over = actual_total > line
            total_probs[(line, "over")].append(p_over)
            total_outcomes[(line, "over")].append(outcome_over)
            total_probs[(line, "under")].append(1.0 - p_over)
            total_outcomes[(line, "under")].append(not outcome_over)
        for side, row, probs in (("home", home, lines.home_over), ("away", away, lines.away_over)):
            for line in side_lines:
                p_over = probs[line]
                outcome_over = row.value > line
                side_probs[(side, line, "over")].append(p_over)
                side_outcomes[(side, line, "over")].append(outcome_over)
                side_probs[(side, line, "under")].append(1.0 - p_over)
                side_outcomes[(side, line, "under")].append(not outcome_over)

    return {
        "n_fixtures": fixture_count,
        "total_lines": {
            f"{line:g}": {
                side: {**aggregate_metrics(total_probs[(line, side)], total_outcomes[(line, side)]), "n": len(total_probs[(line, side)])}
                for side in ("over", "under")
            }
            for line in total_lines
        },
        "team_lines": {
            f"{side}_{line:g}": {
                pick_side: {**aggregate_metrics(side_probs[(side, line, pick_side)], side_outcomes[(side, line, pick_side)]), "n": len(side_probs[(side, line, pick_side)])}
                for pick_side in ("over", "under")
            }
            for side in ("home", "away") for line in side_lines
        },
    }


def _count_mean_line_logloss(metrics: dict) -> float:
    values = [v["over"]["log_loss"] for v in metrics["total_lines"].values()]
    values.extend(v["over"]["log_loss"] for v in metrics["team_lines"].values())
    return sum(values) / len(values) if values else float("nan")


def _count_format_strata(
    model_records: list[CountPredictionRecord],
    baseline_records: list[CountPredictionRecord],
    total_lines: list[float],
    side_lines: list[float],
) -> dict:
    groups: dict[str, set[int]] = defaultdict(set)
    for row in model_records:
        fmt = "swiss_2024_25_plus" if _shared_season_id(row.starting_at) >= 2024 else "pre_swiss"
        groups[fmt].add(row.fixture_id)
    output = {}
    for fmt, fixture_ids in groups.items():
        if len(fixture_ids) < 10:
            continue
        model_subset = [r for r in model_records if r.fixture_id in fixture_ids]
        base_subset = [r for r in baseline_records if r.fixture_id in fixture_ids]
        model_metrics = _count_metrics(model_subset, total_lines, side_lines)
        base_metrics = _count_metrics(base_subset, total_lines, side_lines)
        # Count each total line and each home/away line once. Over and Under
        # have the same binary log-loss after taking complementary probability.
        model_values = [v["over"]["log_loss"] for v in model_metrics["total_lines"].values()]
        model_values.extend(v["over"]["log_loss"] for v in model_metrics["team_lines"].values())
        base_values = [v["over"]["log_loss"] for v in base_metrics["total_lines"].values()]
        base_values.extend(v["over"]["log_loss"] for v in base_metrics["team_lines"].values())
        wins = sum(m < b for m, b in zip(model_values, base_values))
        output[fmt] = {
            "n_fixtures": model_metrics["n_fixtures"],
            "line_groups_better_than_training_mean": wins,
            "line_group_count": len(model_values),
            "models": {
                "lightgbm_nb_base_mean_line_logloss": sum(model_values) / len(model_values),
                "training_mean_nb_mean_line_logloss": sum(base_values) / len(base_values),
            },
        }
    return output


def _count_window_results(
    rows: list[CountFeatureRow],
    feature_names: tuple[str, ...],
    total_lines: list[float],
    side_lines: list[float],
) -> list[dict]:
    # Market-specific targets begin later than goals in this database.
    # Split each market's available timeline so all three folds have real
    # training examples instead of inheriting empty early goal windows.
    windows = split_window_cuts(rows, N_WINDOWS)
    output = []
    for window_number, (fit_until, test_until) in enumerate(windows, 1):
        train = [r for r in rows if r.starting_at <= fit_until]
        test = [r for r in rows if fit_until < r.starting_at <= test_until]
        if len(train) < 200 or not test:
            output.append({"window": window_number, "fit_until": _date(fit_until), "skipped": "muestra insuficiente"})
            continue
        model = CountModel(feature_names)
        model.fit(train)
        train_mu = model.predict_batch([r.features for r in train])
        train_y = [float(r.value) for r in train]
        model_alpha = estimate_alpha_method_of_moments(train_y, train_mu)
        model_mu = model.predict_batch([r.features for r in test])
        model_records = [
            CountPredictionRecord(r.fixture_id, r.league_id, r.starting_at, r.team_id, r.is_home, r.value, mu, model_alpha)
            for r, mu in zip(test, model_mu)
        ]

        baseline_mu = max(1e-6, sum(train_y) / len(train_y))
        baseline_alpha = estimate_alpha_method_of_moments(train_y, [baseline_mu] * len(train_y))
        baseline_records = [
            CountPredictionRecord(r.fixture_id, r.league_id, r.starting_at, r.team_id, r.is_home, r.value, baseline_mu, baseline_alpha)
            for r in test
        ]
        output.append({
            "window": window_number,
            "train_end": _date(max(r.starting_at for r in train)),
            "test_start": _date(min(r.starting_at for r in test)),
            "test_end": _date(max(r.starting_at for r in test)),
            "n_train_team_rows": len(train),
            "n_test_team_rows": len(test),
            "naive_training_mean": baseline_mu,
            "models": {
                "lightgbm_nb_base": _count_metrics(model_records, total_lines, side_lines),
                "training_mean_nb": _count_metrics(baseline_records, total_lines, side_lines),
            },
            "format_strata": _count_format_strata(model_records, baseline_records, total_lines, side_lines),
        })
    return output


def _metadata(conn) -> dict[int, tuple[bool, bool, int | None]]:
    flags = {
        int(fid): (bool(neutral), bool(second_leg), int(aggregate_id) if aggregate_id is not None else None)
        for fid, neutral, second_leg, aggregate_id in conn.execute(
            "SELECT fixture_id, neutral_venue, is_second_leg, aggregate_id FROM fixtures"
        ).fetchall()
    }
    return flags


def run(league_ids: list[int] | None = None) -> dict:
    league_ids = league_ids or list(EUROPEAN_COMPETITIONS)
    invalid = sorted(set(league_ids) - set(EUROPEAN_COMPETITIONS))
    if invalid:
        raise ValueError(f"league_id no soportado: {invalid}")
    conn = duckdb.connect(str(DB_PATH), read_only=True)
    try:
        print("Cargando targets de goles y metadatos...", flush=True)
        all_goal_rows = build_goals_target(conn)
        goal_rows_by_fixture = {r.fixture_id: r for r in all_goal_rows}
        flags = _metadata(conn)
        corners_targets = build_corners_target(conn)
        cards_targets = build_cards_target(conn)

        targets: dict[int, list[GoalsTargetRow]] = {}
        seasons: dict[int, dict[int, str]] = {}
        for league_id in league_ids:
            frame = load_clean_fixtures(conn, league_id=league_id)
            rows = to_target_rows(frame)
            targets[league_id] = rows
            seasons[league_id] = {int(r.fixture_id): str(r.season) for r in frame.itertuples()}
        print(
            "Targets completos: " + ", ".join(f"{lid}={len(targets[lid])}" for lid in league_ids),
            flush=True,
        )

        # Shared pre-match histories over all competitions (same team_id).
        target_fixture_ids = {r.fixture_id for rows in targets.values() for r in rows}
        print("Calculando Elo pooled por team_id...", flush=True)
        elo_rows = build_elo_features(all_goal_rows, EloConfig())
        elo_by_fixture = {r.fixture_id: (r.home_elo_prior, r.away_elo_prior) for r in elo_rows}
        print("Calculando contexto cronologico pooled...", flush=True)
        context_rows = _stat_rows_for_context(all_goal_rows)
        context_by_key = {
            (r.fixture_id, r.team_id): r
            for r in build_context_features(context_rows)
            if r.fixture_id in target_fixture_ids
        }
        del context_rows

        print("Calculando forma pooled de corners y tiros...", flush=True)
        corners_form = build_form_features(
            _with_shared_season_ids(build_corners_stat_rows(conn)), elo_by_fixture,
            FormConfig(half_life_days=90.0, season_reset_retain_fraction=0.7, absolute_cold_start_prior=4.93),
        )
        corners_form = [r for r in corners_form if r.fixture_id in target_fixture_ids]
        shots_form = build_form_features(
            _with_shared_season_ids(build_shots_stat_rows(conn)), elo_by_fixture,
            FormConfig(season_reset_retain_fraction=0.7, absolute_cold_start_prior=11.0),
        )
        shots_form = [r for r in shots_form if r.fixture_id in target_fixture_ids]
        corners_by_key = {(r.fixture_id, r.team_id): r for r in corners_form}
        shots_by_key = {(r.fixture_id, r.team_id): r for r in shots_form}
        corners_style = {
            (r.fixture_id, r.team_id): r for r in build_style_features(
                _form_style_inputs(corners_form), _form_style_inputs(shots_form), {}, {}
            )
        }
        del corners_form, shots_form

        print("Calculando forma pooled de tarjetas y faltas...", flush=True)
        cards_stat_rows = build_cards_stat_rows(conn, cards_targets)
        fouls_stat_rows = build_fouls_stat_rows(conn)
        cards_form = build_form_features(
            _with_shared_season_ids(cards_stat_rows), elo_by_fixture,
            FormConfig(half_life_days=60.0, season_reset_retain_fraction=0.9, absolute_cold_start_prior=2.27),
        )
        cards_form = [r for r in cards_form if r.fixture_id in target_fixture_ids]
        fouls_form = build_form_features(
            _with_shared_season_ids(fouls_stat_rows), elo_by_fixture,
            FormConfig(season_reset_retain_fraction=0.9, absolute_cold_start_prior=12.34),
        )
        fouls_form = [r for r in fouls_form if r.fixture_id in target_fixture_ids]
        cards_by_key = {(r.fixture_id, r.team_id): r for r in cards_form}
        fouls_by_key = {(r.fixture_id, r.team_id): r for r in fouls_form}
        cards_style = {
            (r.fixture_id, r.team_id): r for r in build_style_features(
                {}, {}, _form_style_inputs(cards_form), _form_style_inputs(fouls_form)
            )
        }
        del cards_form, fouls_form, cards_stat_rows, fouls_stat_rows
        referee_by_fixture = {
            r.fixture_id: r for r in build_referee_card_rate_features(
                cards_targets,
                RefereeFeatureConfig(strategy=RefereeWindowStrategy.FULL_HISTORY_SHRINKAGE, min_sample=15.0),
            )
        }
        print("Calculando folds y modelos por competicion...", flush=True)

        results: dict[str, object] = {}
        for league_id in league_ids:
            target_rows = targets[league_id]
            windows = split_window_cuts(target_rows, N_WINDOWS)
            clean_ids = {r.fixture_id for r in target_rows}
            corners_rows, cards_rows = _count_rows_for_competition(
                league_id, clean_ids, goal_rows_by_fixture, corners_targets, cards_targets,
                elo_by_fixture, context_by_key, corners_by_key, shots_by_key, corners_style,
                cards_by_key, fouls_by_key, cards_style, referee_by_fixture,
            )
            results[str(league_id)] = {
                "competition": EUROPEAN_COMPETITIONS[league_id],
                "n_complete_goal_fixtures": len(target_rows),
                "n_corners_target_fixtures": len({r.fixture_id for r in corners_rows}),
                "n_cards_split_target_fixtures": len({r.fixture_id for r in cards_rows}),
                "n_windows": len(windows),
                "goal_windows": [
                    {"fit_until": _date(a), "test_until": _date(b)} for a, b in windows
                ],
                "cross_league_team_history": _cross_league_history_summary(all_goal_rows, target_rows, league_id),
                "goals": _build_goal_window_results(
                    league_id, target_rows, all_goal_rows, windows, flags, seasons[league_id]
                ),
                "corners": _count_window_results(
                    corners_rows, CORNERS_FEATURE_NAMES, CORNERS_TOTAL_LINES, CORNERS_SIDE_LINES
                ),
                "cards": _count_window_results(
                    cards_rows, CARDS_FEATURE_NAMES, CARDS_TOTAL_LINES, CARDS_SIDE_LINES
                ),
            }
            print(f"Evaluada {EUROPEAN_COMPETITIONS[league_id]} ({league_id})", flush=True)
        return {
            "evaluation": "predictive_quality_only_no_odds_no_roi",
            "as_of": "2026-11-02",
            "db_path": str(DB_PATH),
            "training_architecture": {
                "goals": "Dixon-Coles temporal; neutral fixtures excluded from fit and home_advantage=0 at prediction",
                "corners_cards": "LightGBM-NB base features; pooled team histories; own_league_position and trailing-reaction excluded",
            },
            "competition_format": "Include completed pre-2024/25 seasons; report test strata pre-Swiss vs 2024/25+; 2026/27 incomplete excluded.",
            "second_legs": "No aggregate-score feature in baseline; report as a separate stratum.",
            "odds": "No ROI evaluation: verified odds rows absent for these competitions.",
            "competitions": results,
        }
    finally:
        conn.close()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--league-ids", nargs="+", type=int, default=None)
    parser.add_argument("--json-out", type=Path, default=None)
    args = parser.parse_args()
    result = run(args.league_ids)
    rendered = json.dumps(result, ensure_ascii=False, indent=2)
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(rendered + "\n", encoding="utf-8", newline="\n")
        print(f"Resultados guardados: {args.json_out}")
    else:
        print(rendered)


if __name__ == "__main__":
    main()
