from datetime import datetime
from dataclasses import replace

import pytest

from models.count_baseline import LeagueMeanCountConfig, build_league_mean_count_predictions
from models.count_model import CountFeatureRow


def _row(fixture_id, league_id, starting_at, team_id, is_home, value):
    return CountFeatureRow(
        fixture_id=fixture_id, league_id=league_id, starting_at=starting_at,
        team_id=team_id, is_home=is_home, value=value, features=(),
    )


def test_predicts_global_prior_before_any_history():
    rows = [_row(1, 1, datetime(2020, 1, 1), 10, True, 5)]
    out = build_league_mean_count_predictions(rows, LeagueMeanCountConfig(global_prior=4.5))
    assert out[(1, 10)] == pytest.approx(4.5)


def test_walk_forward_history_accumulates():
    rows = [
        _row(1, 1, datetime(2020, 1, 1), 10, True, 2),
        _row(2, 1, datetime(2020, 1, 10), 20, True, 10),
        _row(3, 1, datetime(2020, 1, 20), 30, True, 10),
    ]
    out = build_league_mean_count_predictions(rows, LeagueMeanCountConfig(global_prior=5.0))
    # antes de cualquier historia: prior global
    assert out[(1, 10)] == pytest.approx(5.0)
    # tras el 10 del segundo partido, la media del tercero sube
    assert out[(3, 30)] > out[(2, 20)]


def test_two_fixtures_same_timestamp_do_not_see_each_other():
    same_ts = datetime(2020, 1, 10)
    rows = [
        _row(1, 1, same_ts, 10, True, 5),
        _row(2, 1, same_ts, 20, True, 0),
    ]
    out = build_league_mean_count_predictions(rows, LeagueMeanCountConfig(global_prior=5.0))
    assert out[(1, 10)] == pytest.approx(5.0)
    assert out[(2, 20)] == pytest.approx(5.0)


def test_no_leakage_mutating_future_match():
    rows = [
        _row(1, 1, datetime(2020, 1, 1), 10, True, 3),
        _row(2, 1, datetime(2020, 1, 10), 20, True, 4),
    ]
    future = _row(3, 1, datetime(2020, 6, 1), 30, True, 5)

    before = build_league_mean_count_predictions(rows + [future], LeagueMeanCountConfig())
    mutated = build_league_mean_count_predictions(rows + [replace(future, value=999)], LeagueMeanCountConfig())

    assert before[(1, 10)] == mutated[(1, 10)]
    assert before[(2, 20)] == mutated[(2, 20)]
