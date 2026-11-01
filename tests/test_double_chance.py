"""Tests de scripts/backtest_double_chance.py: clasificacion de etiquetas
del mercado (genericas y con nombre de equipo en cualquier orden),
liquidacion por clase, ventanas anuales y regla de decision."""

from datetime import datetime

import pytest

from scripts.backtest_double_chance import classify_label, evaluate, outcome_wins, window_of


@pytest.mark.parametrize("label,expected", [
    ("1X", "1X"), ("1/X", "1X"), ("Home/Draw", "1X"), ("Draw/Home", "1X"),
    ("X2", "X2"), ("X/2", "X2"), ("Draw/Away", "X2"), ("Away/Draw", "X2"),
    ("12", "12"), ("1/2", "12"), ("Home/Away", "12"), ("Away/Home", "12"),
])
def test_generic_labels(label, expected):
    assert classify_label(label, "Millwall", "Queens Park Rangers") == expected


def test_named_label_both_orders():
    assert classify_label("Millwall or Draw", "Millwall", "Stoke City") == "1X"
    assert classify_label("Draw or Millwall", "Millwall", "Stoke City") == "1X"
    assert classify_label("Draw or Stoke", "Millwall", "Stoke City") == "X2"


def test_named_label_short_name_matches_by_similarity():
    assert classify_label("Draw or Middlesbrough", "Coventry City", "Middlesbrough FC") == "X2"


def test_named_label_both_teams_is_12():
    assert classify_label("Junior or Millonarios", "Junior", "Millonarios") == "12"
    assert classify_label("Millonarios or Junior", "Junior", "Millonarios") == "12"


def test_ambiguous_or_unknown_label_is_none():
    assert classify_label("Draw or Zzzz", "Arsenal", "Arsenal Tula") is None
    assert classify_label("Over 2.5", "Millwall", "Stoke") is None


@pytest.mark.parametrize("cls,hg,ag,won", [
    ("1X", 2, 1, True), ("1X", 1, 1, True), ("1X", 0, 1, False),
    ("X2", 0, 1, True), ("X2", 1, 1, True), ("X2", 2, 1, False),
    ("12", 2, 1, True), ("12", 0, 1, True), ("12", 1, 1, False),
])
def test_outcome_wins(cls, hg, ag, won):
    assert outcome_wins(cls, hg, ag) is won


def test_window_of_boundaries():
    assert window_of(datetime(2023, 10, 24, 23, 0)) == "2023-24"
    assert window_of(datetime(2024, 10, 24, 0, 0)) == "2023-24"
    assert window_of(datetime(2019, 1, 1)) is None


def _picks(window, n, profit, start_id=0):
    return [{"fixture_id": start_id + i, "window": window, "profit": profit} for i in range(n)]


def test_evaluate_requires_all_usable_windows_positive():
    picks = _picks("2022-23", 30, 0.2) + _picks("2023-24", 30, 0.2, 100) + _picks("2024-25", 30, -0.1, 200)
    res = evaluate(picks, min_n=20)
    assert not res["passes_windows"] and not res["candidate"]


def test_evaluate_small_window_does_not_count():
    picks = (_picks("2022-23", 30, 0.2) + _picks("2023-24", 30, 0.2, 100)
             + _picks("2024-25", 30, 0.2, 200) + _picks("2025-26", 5, -1.0, 300))
    res = evaluate(picks, min_n=20)
    assert res["usable_windows"] == 3 and res["passes_windows"] and res["candidate"]


def test_evaluate_needs_three_windows():
    picks = _picks("2022-23", 30, 0.2) + _picks("2023-24", 30, 0.2, 100)
    assert not evaluate(picks, min_n=20)["passes_windows"]
