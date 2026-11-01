import math

import pytest

from features.referee import (
    RefereeWindowStrategy,
    decay_weight,
    effective_sample_size,
    include_fixture,
    referee_card_rate_feature,
    weighted_mean,
)


def test_include_fixture_hard_cutoff_excludes_before_cutoff_year():
    assert include_fixture(RefereeWindowStrategy.HARD_CUTOFF, fixture_year=2015, cutoff_year=2016) is False


def test_include_fixture_hard_cutoff_includes_at_and_after_cutoff_year():
    assert include_fixture(RefereeWindowStrategy.HARD_CUTOFF, fixture_year=2016, cutoff_year=2016) is True
    assert include_fixture(RefereeWindowStrategy.HARD_CUTOFF, fixture_year=2020, cutoff_year=2016) is True


def test_include_fixture_full_history_includes_everything():
    assert include_fixture(RefereeWindowStrategy.FULL_HISTORY_SHRINKAGE, fixture_year=2001, cutoff_year=2016) is True
    assert include_fixture(RefereeWindowStrategy.FULL_HISTORY_SHRINKAGE, fixture_year=2026, cutoff_year=2016) is True


def test_referee_card_rate_returns_league_mean_when_referee_unknown():
    # La rama "arbitro desconocido" -- debe degradar limpio a la media de
    # liga, nunca lanzar ni devolver None/NaN.
    rate = referee_card_rate_feature(
        referee_id=None, referee_effective_sample=0, referee_mean_cards=None, league_mean_cards=4.2, min_sample=15,
    )
    assert rate == 4.2


def test_referee_card_rate_returns_league_mean_when_zero_matches():
    rate = referee_card_rate_feature(
        referee_id=999, referee_effective_sample=0, referee_mean_cards=None, league_mean_cards=4.2, min_sample=15,
    )
    assert rate == 4.2


def test_referee_card_rate_shrinks_toward_league_mean_with_small_sample():
    # N efectivo 1: casi todo el peso deberia quedar en la media de liga.
    rate = referee_card_rate_feature(
        referee_id=1, referee_effective_sample=1, referee_mean_cards=8.0, league_mean_cards=4.0, min_sample=15,
    )
    assert 4.0 < rate < 4.5


def test_referee_card_rate_approaches_referee_mean_with_large_sample():
    # N efectivo 500: casi todo el peso en la media propia del arbitro.
    rate = referee_card_rate_feature(
        referee_id=1, referee_effective_sample=500, referee_mean_cards=8.0, league_mean_cards=4.0, min_sample=15,
    )
    assert rate > 7.8


def test_referee_card_rate_at_min_sample_is_halfway():
    rate = referee_card_rate_feature(
        referee_id=1, referee_effective_sample=15, referee_mean_cards=8.0, league_mean_cards=4.0, min_sample=15,
    )
    assert rate == pytest.approx(6.0)


def test_decay_weight_is_one_for_a_match_today():
    assert decay_weight(days_since_match=0, half_life_days=730) == pytest.approx(1.0)


def test_decay_weight_is_half_at_the_half_life():
    assert decay_weight(days_since_match=730, half_life_days=730) == pytest.approx(0.5)


def test_decay_weight_is_quarter_at_twice_the_half_life():
    assert decay_weight(days_since_match=1460, half_life_days=730) == pytest.approx(0.25)


def test_effective_sample_size_of_recent_matches_is_close_to_raw_count():
    # 15 partidos todos de la ultima semana -- N efectivo casi 15
    days_ago = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14]
    n_eff = effective_sample_size(days_ago, half_life_days=730)
    assert n_eff == pytest.approx(15, abs=0.3)


def test_effective_sample_size_of_old_matches_is_much_less_than_raw_count():
    # 15 partidos todos de hace 20 años -- N efectivo casi 0
    days_ago = [365 * 20] * 15
    n_eff = effective_sample_size(days_ago, half_life_days=730)
    assert n_eff < 0.1


def test_effective_sample_size_empty_is_zero():
    assert effective_sample_size([], half_life_days=730) == 0.0


def test_weighted_mean_recent_matches_dominate_old_ones():
    # 1 partido reciente con 10 tarjetas, 100 partidos viejos (hace 20 anios) con 0 tarjetas
    values = [10.0] + [0.0] * 100
    days_ago = [0] + [365 * 20] * 100
    result = weighted_mean(values, days_ago, half_life_days=730)
    assert result > 9.0  # el partido reciente domina pese a ser 1 de 101


def test_weighted_mean_returns_none_for_empty_sample():
    assert weighted_mean([], [], half_life_days=730) is None
