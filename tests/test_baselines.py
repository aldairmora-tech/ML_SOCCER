"""Tests de models/baselines.py -- los 3 baselines de goles de Fase 4.

Antipatron del README: la tasa de liga y las medias por equipo se
computan SOLO sobre partidos anteriores. El test de no-leakage sigue el
patron del repo (test_no_leakage.py): procesamiento cronologico y MUTAR el
target de un partido futuro sin que cambie la prediccion de los pasados.
"""
from dataclasses import replace
from datetime import datetime, timedelta

import pytest

from features.goals_target import GoalsTargetRow
from models.baselines import (
    LeagueBaseRate,
    MarketBaseline,
    TeamMeanPoisson,
    build_league_base_predictions,
    build_team_mean_predictions,
)
from models.score_lines import GoalLines


def _row(fixture_id, league_id, starting_at, home_team_id, away_team_id, home_goals, away_goals, season_id=1):
    return GoalsTargetRow(
        fixture_id=fixture_id, league_id=league_id, starting_at=starting_at,
        home_team_id=home_team_id, away_team_id=away_team_id,
        home_goals=home_goals, away_goals=away_goals, season_id=season_id,
    )


def _date(day: int) -> datetime:
    return datetime(2020, 1, 1) + timedelta(days=day)


def _lines(pred) -> GoalLines:
    return pred.lines


def _assert_monotonic_lines(lines: GoalLines):
    total = [lines.total_over[l] for l in [0.5, 1.5, 2.5, 3.5, 4.5, 5.5]]
    assert total == sorted(total, reverse=True)
    for key in ("home_over", "away_over"):
        probs = [getattr(lines, key)[l] for l in [0.5, 1.5, 2.5, 3.5]]
        assert probs == sorted(probs, reverse=True)


# ==================== LeagueBaseRate ====================


def test_league_base_rate_starts_neutral_before_any_data():
    bl = LeagueBaseRate()
    pred = bl.predict(league_id=1)
    lines = _lines(pred)
    _assert_monotonic_lines(lines)
    assert lines.p_home_win + lines.p_draw + lines.p_away == pytest.approx(1.0, abs=1e-6)


def test_league_base_rate_increases_total_goals_after_high_scoring_history():
    bl = LeagueBaseRate()
    for fid in range(1, 40):
        bl.update(_row(fid, 1, _date(fid), 10, 20, 4, 3))
    lines = _lines(bl.predict(1))
    _assert_monotonic_lines(lines)
    assert lines.total_over[2.5] > 0.55


def test_league_base_rate_cold_start_without_league_data_uses_prior_global():
    bl = LeagueBaseRate()
    pred = bl.predict(league_id=999)
    assert pred.lambda_home == pytest.approx(1.25)
    assert pred.lambda_away == pytest.approx(1.25)


def test_league_base_rate_1x2_sums_to_one():
    bl = LeagueBaseRate()
    for fid in range(1, 40):
        bl.update(_row(fid, 1, _date(fid), 10, 20, 2, 1))
    lines = _lines(bl.predict(1))
    assert lines.p_home_win + lines.p_draw + lines.p_away == pytest.approx(1.0, abs=1e-5)


def test_league_base_rate_no_leakage_mutating_future_match():
    rows = [
        _row(1, 1, _date(1), 10, 20, 1, 0),
        _row(2, 1, _date(40), 10, 30, 2, 1),
    ]
    future = _row(3, 1, _date(300), 10, 40, 20, 20)  # goleada futura

    before = build_league_base_predictions(rows)
    mutated = build_league_base_predictions(rows + [replace(future, home_goals=0, away_goals=99)])

    # la tasa base de los partidos 1 y 2 NO depende del resultado futuro
    assert before[1].lambda_home == mutated[1].lambda_home
    assert before[2].lambda_away == mutated[2].lambda_away


def test_league_base_rate_two_fixtures_at_same_timestamp_do_not_see_each_other():
    same_ts = _date(10)
    rows = [
        _row(1, 1, same_ts, 10, 20, 5, 5),
        _row(2, 1, same_ts, 30, 40, 0, 0),
    ]
    out = build_league_base_predictions(rows)
    # ambos parten de prior global (sin historial aun)
    assert out[1].lambda_home == pytest.approx(1.25)
    assert out[2].lambda_home == pytest.approx(1.25)


def test_league_base_rate_walk_forward_history_accumulates():
    rows = [
        _row(1, 1, _date(1), 10, 20, 1, 1),
        _row(2, 1, _date(30), 10, 30, 5, 5),
        _row(3, 1, _date(60), 10, 40, 1, 1),
    ]
    out = build_league_base_predictions(rows)
    # antes de cualquier partido: prior neutro
    assert out[1].lambda_home == pytest.approx(1.25)
    # tras la goleada del partido 2, la media del partido 3 sube
    assert out[3].lambda_home > out[2].lambda_home


# ==================== TeamMeanPoisson ====================


def test_team_mean_poisson_splits_home_away_strength():
    rows = []
    for fid in range(1, 30):
        rows.append(_row(fid, 1, _date(fid), 10, 30, 5, 0))       # 10 golea de local
        rows.append(_row(100 + fid, 1, _date(fid + 60), 30, 20, 0, 4))  # 20 golea de visitante
    # prediccion final 10 (local fuerte) vs 20 (visita fuerte)
    rows.append(_row(500, 1, _date(500), 10, 20, 0, 0))
    out = build_team_mean_predictions(rows)
    pred = out[500]
    assert pred.lambda_home > pred.lambda_away
    _assert_monotonic_lines(_lines(pred))


def test_team_mean_poisson_cold_start_team_falls_back_to_league_mean():
    rows = [_row(fid, 1, _date(fid), 10, 20, 2, 1) for fid in range(1, 30)]
    out = build_team_mean_predictions(rows)
    # equipo 777 nunca ha jugado: su prediccion usa la media de la liga
    pred = out[29]
    # notebook: ultima fila es (29, ..., 10, 20) -- probar con equipo 777 directamente
    tp = TeamMeanPoisson()
    for r in rows:
        tp.update(r)
    pred_777 = tp.predict(777, 20, 1, _date(500))
    _assert_monotonic_lines(_lines(pred_777))
    assert pred_777.lambda_home > 0.0 and pred_777.lambda_away > 0.0


def test_team_mean_poisson_no_leakage_mutating_future_match():
    rows = [
        _row(1, 1, _date(1), 10, 20, 3, 0),
        _row(2, 1, _date(40), 10, 30, 1, 1),
    ]
    future = _row(3, 1, _date(300), 10, 40, 9, 0)

    before = build_team_mean_predictions(rows)
    mutated = build_team_mean_predictions(
        rows + [replace(future, home_goals=0, away_goals=9)]
    )

    assert before[1].lambda_home == pytest.approx(mutated[1].lambda_home, abs=1e-9)
    assert before[1].lambda_away == pytest.approx(mutated[1].lambda_away, abs=1e-9)
    assert before[2].lambda_home == pytest.approx(mutated[2].lambda_home, abs=1e-9)

    # y un partido DESPUES del futuro mutado SI refleja el cambio
    later = _row(4, 1, _date(600), 40, 20, 0, 0)
    after_future = build_team_mean_predictions(rows + [future, later])
    after_mutated = build_team_mean_predictions(
        rows + [replace(future, home_goals=0, away_goals=9), later]
    )
    assert after_future[4].lambda_home != after_mutated[4].lambda_home


def test_team_mean_poisson_temporal_decay_weights_recent_matches_more():
    rows = [_row(fid, 1, _date(fid), 10, 20, 0, 0) for fid in range(1, 20)]
    rows += [_row(fid, 1, _date(fid + 1800), 10, 20, 5, 1) for fid in range(20, 30)]
    out = build_team_mean_predictions(rows)
    pred = out[29]
    # decaimiento: la goleada reciente (5-1) pesa mas que los 0-0 viejos
    assert pred.lambda_home > 1.0
    assert pred.lambda_away < 1.0


# ==================== MarketBaseline ====================


def test_market_baseline_converts_odds_to_inverted_probabilities():
    mb = MarketBaseline()
    pred = mb.predict_from_odds(home_odds=1.6, draw_odds=4.0, away_odds=5.5)
    lines = _lines(pred)
    _assert_monotonic_lines(lines)
    assert lines.p_home_win > lines.p_away


def test_market_baseline_favorite_shift_changes_prediction():
    mb = MarketBaseline()
    p1 = mb.predict_from_odds(home_odds=1.5, draw_odds=4.0, away_odds=6.0)
    p2 = mb.predict_from_odds(home_odds=6.0, draw_odds=4.0, away_odds=1.5)
    assert p1.lambda_home > p2.lambda_home
    assert p1.lambda_away < p2.lambda_away


def test_market_baseline_lines_monotonic():
    mb = MarketBaseline()
    pred = mb.predict_from_odds(home_odds=2.0, draw_odds=3.5, away_odds=3.8)
    lines = _lines(pred)
    _assert_monotonic_lines(lines)
    assert lines.p_home_win + lines.p_draw + lines.p_away == pytest.approx(1.0, abs=1e-4)


def test_market_baseline_probabilities_follow_market_direction():
    mb = MarketBaseline()
    pred = mb.predict_from_probs(p_home=0.5, p_draw=0.28, p_away=0.22)
    assert _lines(pred).p_home_win > 0.4


# ==================== Requisito duro: monotonia en los 3 baselines ====================


def test_all_three_baselines_produce_monotonic_lines():
    rows = [_row(fid, 1, _date(fid), 10, 20, 2, 1) for fid in range(1, 30)]

    baselines = []
    baselines.append(build_league_base_predictions(rows)[29])
    baselines.append(build_team_mean_predictions(rows)[29])
    mb = MarketBaseline()
    baselines.append(mb.predict_from_odds(2.0, 3.4, 3.6))

    for pred in baselines:
        lines = _lines(pred)
        _assert_monotonic_lines(lines)
        total = [lines.total_over[l] for l in [0.5, 1.5, 2.5, 3.5, 4.5, 5.5]]
        assert all(total[i] > total[i + 1] for i in range(len(total) - 1))