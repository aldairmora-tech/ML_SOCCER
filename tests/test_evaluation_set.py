import pytest

from backtest.evaluation_set import EvaluationSetMismatchError, assert_same_evaluation_set


def test_passes_when_sets_are_identical():
    assert_same_evaluation_set({1, 2, 3}, {1, 2, 3})  # no debe lanzar


def test_raises_when_model_has_extra_fixtures():
    with pytest.raises(EvaluationSetMismatchError):
        assert_same_evaluation_set({1, 2, 3, 4}, {1, 2, 3})


def test_raises_when_market_has_extra_fixtures():
    with pytest.raises(EvaluationSetMismatchError):
        assert_same_evaluation_set({1, 2}, {1, 2, 3})


def test_raises_when_sets_same_size_but_different_composition():
    with pytest.raises(EvaluationSetMismatchError):
        assert_same_evaluation_set({1, 2, 3}, {1, 2, 4})


def test_error_message_reports_counts_on_each_side():
    with pytest.raises(EvaluationSetMismatchError, match=r"1 partidos solo en el modelo.*1 solo en el benchmark"):
        assert_same_evaluation_set({1, 2, 3}, {2, 3, 4})
