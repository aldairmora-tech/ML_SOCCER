import pytest

from features.elo import (
    EloConfig,
    actual_score,
    expected_score,
    goal_difference_multiplier,
    update_ratings,
)


def test_expected_score_is_half_for_equal_ratings():
    assert expected_score(1500, 1500) == pytest.approx(0.5)


def test_expected_score_favors_higher_rating():
    assert expected_score(1600, 1400) > 0.5
    assert expected_score(1400, 1600) < 0.5


def test_expected_score_is_symmetric():
    assert expected_score(1600, 1400) == pytest.approx(1 - expected_score(1400, 1600))


def test_expected_score_400_point_gap_is_about_91_percent():
    # Propiedad estandar de la escala Elo (base 400).
    assert expected_score(1900, 1500) == pytest.approx(0.909, abs=0.001)


def test_actual_score_win_draw_loss():
    assert actual_score(2, 0) == 1.0
    assert actual_score(1, 1) == 0.5
    assert actual_score(0, 2) == 0.0


def test_goal_difference_multiplier_one_goal_or_draw_is_baseline():
    assert goal_difference_multiplier(0) == 1.0
    assert goal_difference_multiplier(1) == 1.0
    assert goal_difference_multiplier(-1) == 1.0


def test_goal_difference_multiplier_two_goals_is_one_point_five():
    assert goal_difference_multiplier(2) == 1.5
    assert goal_difference_multiplier(-2) == 1.5


def test_goal_difference_multiplier_three_or_more_uses_formula():
    # (11 + N) / 8 -- formula estandar World Football Elo Ratings
    assert goal_difference_multiplier(3) == pytest.approx((11 + 3) / 8)
    assert goal_difference_multiplier(5) == pytest.approx((11 + 5) / 8)


def test_goal_difference_multiplier_increases_monotonically_with_margin():
    diffs = [goal_difference_multiplier(n) for n in range(0, 8)]
    assert diffs == sorted(diffs)


def test_update_ratings_is_zero_sum():
    config = EloConfig(k_factor=20.0, home_advantage=0.0)
    new_home, new_away = update_ratings(1500, 1500, home_goals=2, away_goals=0, config=config)
    assert (new_home - 1500) == pytest.approx(-(new_away - 1500))


def test_update_ratings_winner_gains_loser_loses():
    config = EloConfig(k_factor=20.0, home_advantage=0.0)
    new_home, new_away = update_ratings(1500, 1500, home_goals=2, away_goals=0, config=config)
    assert new_home > 1500
    assert new_away < 1500


def test_update_ratings_draw_between_equal_teams_does_not_move_ratings():
    config = EloConfig(k_factor=20.0, home_advantage=0.0)
    new_home, new_away = update_ratings(1500, 1500, home_goals=1, away_goals=1, config=config)
    assert new_home == pytest.approx(1500)
    assert new_away == pytest.approx(1500)


def test_update_ratings_home_advantage_shifts_expectation_not_the_final_score_input():
    # Con ventaja de localia > 0, un empate entre iguales YA es "peor que lo
    # esperado" para el local (se esperaba que ganara por la ventaja) -- el
    # local pierde puntos por un empate, el visitante gana.
    config = EloConfig(k_factor=20.0, home_advantage=100.0)
    new_home, new_away = update_ratings(1500, 1500, home_goals=1, away_goals=1, config=config)
    assert new_home < 1500
    assert new_away > 1500


def test_update_ratings_bigger_margin_moves_rating_more():
    config = EloConfig(k_factor=20.0, home_advantage=0.0)
    _, away_after_1 = update_ratings(1500, 1500, home_goals=1, away_goals=0, config=config)
    _, away_after_4 = update_ratings(1500, 1500, home_goals=4, away_goals=0, config=config)
    assert (1500 - away_after_4) > (1500 - away_after_1)
