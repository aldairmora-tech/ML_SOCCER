"""Tests de correctitud del motor de Contexto (descanso, congestion de
calendario, procedencia de copa/continental, mes/fin-de-semana, posicion en
tabla). Anti-leakage en tests/test_no_leakage.py.
"""

from datetime import datetime

import pytest

from features.build_context_features import ContextMatchRow, build_context_features


def _row(fixture_id, league_id, starting_at, home_team_id, away_team_id, home_goals, away_goals, season_id=1, is_cup=False):
    return ContextMatchRow(
        fixture_id=fixture_id, league_id=league_id, season_id=season_id, starting_at=starting_at,
        home_team_id=home_team_id, away_team_id=away_team_id,
        home_goals=home_goals, away_goals=away_goals, is_cup_competition=is_cup,
    )


def _by_team(rows_out, fixture_id):
    return {r.team_id: r for r in rows_out if r.fixture_id == fixture_id}


def test_first_match_of_a_team_has_no_rest_days_info():
    rows = [_row(1, 1, datetime(2020, 1, 1), 10, 20, 1, 0)]
    out = build_context_features(rows)
    by_team = _by_team(out, 1)
    assert by_team[10].rest_days is None
    assert by_team[20].rest_days is None


def test_rest_days_is_the_gap_since_the_teams_previous_match():
    rows = [
        _row(1, 1, datetime(2020, 1, 1), 10, 20, 1, 0),
        _row(2, 1, datetime(2020, 1, 8), 10, 30, 2, 0),
    ]
    out = build_context_features(rows)
    row2 = _by_team(out, 2)[10]
    assert row2.rest_days == 7


# ==================== descanso: cap + suspicious_gap + first-match-of-season ====================
# Hallazgo real (media 16.79d contra ~6-8d esperado): la cola de la
# distribucion (p99=236, max=8365 dias) esta contaminada por huecos que NO
# son descanso real -- competiciones no cubiertas por las 34 ligas (copas
# domesticas, continentales fuera de Europa) generan huecos falsos de
# 30-200+ dias. Confirmado: 4.46% de los huecos superan 30 dias, y de esos,
# 23.2% ocurren DENTRO de la misma temporada (no explicables por el parón
# de verano) -- concentrados en paises cuyas competiciones continentales
# (Libertadores/Sudamericana, AFC Champions League) no estan en las 34
# ligas, pero tambien presentes en ligas europeas (copas domesticas).


def test_first_match_of_season_flag_true_on_season_transition():
    rows = [
        _row(1, 1, datetime(2020, 5, 1), 10, 20, 1, 0, season_id=100),
        _row(2, 1, datetime(2020, 8, 1), 10, 30, 0, 0, season_id=101),
    ]
    out = build_context_features(rows)
    row2 = _by_team(out, 2)[10]
    assert row2.is_first_match_of_season is True


def test_first_match_of_season_flag_true_on_absolute_first_match():
    rows = [_row(1, 1, datetime(2020, 1, 1), 10, 20, 1, 0)]
    out = build_context_features(rows)
    assert _by_team(out, 1)[10].is_first_match_of_season is True


def test_first_match_of_season_flag_false_mid_season():
    rows = [
        _row(1, 1, datetime(2020, 1, 1), 10, 20, 1, 0, season_id=100),
        _row(2, 1, datetime(2020, 1, 8), 10, 30, 0, 0, season_id=100),
    ]
    out = build_context_features(rows)
    assert _by_team(out, 2)[10].is_first_match_of_season is False


def test_mid_season_gap_beyond_cap_is_flagged_suspicious_and_capped():
    rows = [
        _row(1, 1, datetime(2020, 1, 1), 10, 20, 1, 0, season_id=100),
        _row(2, 1, datetime(2020, 4, 1), 10, 30, 0, 0, season_id=100),  # 91 dias, MISMA temporada
    ]
    out = build_context_features(rows)
    row2 = _by_team(out, 2)[10]
    assert row2.suspicious_gap is True
    assert row2.rest_days < 91  # capeado, no el valor crudo


def test_normal_mid_season_gap_is_not_suspicious():
    rows = [
        _row(1, 1, datetime(2020, 1, 1), 10, 20, 1, 0, season_id=100),
        _row(2, 1, datetime(2020, 1, 8), 10, 30, 0, 0, season_id=100),  # 7 dias, normal
    ]
    out = build_context_features(rows)
    row2 = _by_team(out, 2)[10]
    assert row2.suspicious_gap is False
    assert row2.rest_days == 7


def test_season_transition_gap_within_reasonable_offseason_length_is_not_suspicious():
    rows = [
        _row(1, 1, datetime(2020, 5, 1), 10, 20, 1, 0, season_id=100),
        _row(2, 1, datetime(2020, 7, 15), 10, 30, 0, 0, season_id=101),  # ~75 dias, parón de verano normal
    ]
    out = build_context_features(rows)
    row2 = _by_team(out, 2)[10]
    assert row2.suspicious_gap is False


def test_extreme_gap_even_across_season_transition_is_flagged_suspicious():
    rows = [
        _row(1, 1, datetime(2019, 1, 1), 10, 20, 1, 0, season_id=100),
        _row(2, 1, datetime(2020, 6, 1), 10, 30, 0, 0, season_id=101),  # ~1.4 años, ni un parón de verano real explica esto
    ]
    out = build_context_features(rows)
    row2 = _by_team(out, 2)[10]
    assert row2.suspicious_gap is True


def test_first_match_ever_is_not_suspicious():
    rows = [_row(1, 1, datetime(2020, 1, 1), 10, 20, 1, 0)]
    out = build_context_features(rows)
    assert _by_team(out, 1)[10].suspicious_gap is False


def test_matches_last_14_days_counts_prior_matches_within_the_window():
    rows = [
        _row(1, 1, datetime(2020, 1, 1), 10, 99, 1, 0),
        _row(2, 1, datetime(2020, 1, 5), 10, 98, 1, 0),
        _row(3, 1, datetime(2020, 1, 10), 10, 97, 1, 0),  # partido a evaluar
    ]
    out = build_context_features(rows)
    row3 = _by_team(out, 3)[10]
    # partidos 1 (9 dias antes) y 2 (5 dias antes) -- ambos dentro de 14 dias
    assert row3.matches_last_14_days == 2


def test_matches_last_14_days_excludes_matches_outside_the_window():
    rows = [
        _row(1, 1, datetime(2019, 1, 1), 10, 99, 1, 0),  # muy viejo
        _row(2, 1, datetime(2020, 1, 10), 10, 97, 1, 0),
    ]
    out = build_context_features(rows)
    row2 = _by_team(out, 2)[10]
    assert row2.matches_last_14_days == 0


def test_came_from_cup_match_true_when_previous_match_was_cup():
    rows = [
        _row(1, 2, datetime(2020, 1, 1), 10, 99, 1, 0, is_cup=True),
        _row(2, 1, datetime(2020, 1, 5), 10, 97, 1, 0, is_cup=False),
    ]
    out = build_context_features(rows)
    row2 = _by_team(out, 2)[10]
    assert row2.came_from_cup_match is True


def test_came_from_cup_match_false_when_previous_match_was_domestic():
    rows = [
        _row(1, 1, datetime(2020, 1, 1), 10, 99, 1, 0, is_cup=False),
        _row(2, 1, datetime(2020, 1, 5), 10, 97, 1, 0, is_cup=False),
    ]
    out = build_context_features(rows)
    row2 = _by_team(out, 2)[10]
    assert row2.came_from_cup_match is False


def test_came_from_cup_match_false_on_first_match():
    rows = [_row(1, 1, datetime(2020, 1, 1), 10, 20, 1, 0)]
    out = build_context_features(rows)
    assert _by_team(out, 1)[10].came_from_cup_match is False


def test_month_and_weekend_are_derived_from_the_fixtures_own_date():
    # domingo 2020-01-05
    rows = [_row(1, 1, datetime(2020, 1, 5), 10, 20, 1, 0)]
    out = build_context_features(rows)
    row = _by_team(out, 1)[10]
    assert row.month == 1
    assert row.is_weekend is True


def test_weekday_match_is_not_weekend():
    # miercoles 2020-01-08
    rows = [_row(1, 1, datetime(2020, 1, 8), 10, 20, 1, 0)]
    out = build_context_features(rows)
    row = _by_team(out, 1)[10]
    assert row.is_weekend is False


def test_league_id_present_explicitly():
    rows = [_row(1, 7, datetime(2020, 1, 1), 10, 20, 1, 0)]
    out = build_context_features(rows)
    assert all(r.league_id == 7 for r in out)


# ==================== posicion/puntos en tabla ====================


def test_standings_start_at_zero_points_before_any_match():
    rows = [_row(1, 1, datetime(2020, 1, 1), 10, 20, 1, 0)]
    out = build_context_features(rows)
    by_team = _by_team(out, 1)
    assert by_team[10].league_points_before == 0
    assert by_team[20].league_points_before == 0


def test_standings_accumulate_points_from_prior_results_win_draw_loss():
    rows = [
        _row(1, 1, datetime(2020, 1, 1), 10, 20, 2, 0),   # 10 gana (3 pts), 20 pierde (0 pts)
        _row(2, 1, datetime(2020, 1, 8), 30, 40, 1, 1),   # empate (1 pt cada uno)
        _row(3, 1, datetime(2020, 1, 15), 10, 30, 0, 0),  # partido a evaluar
    ]
    out = build_context_features(rows)
    row3 = _by_team(out, 3)
    assert row3[10].league_points_before == 3
    assert row3[30].league_points_before == 1


def test_standings_position_ranks_by_points_then_goal_difference():
    rows = [
        _row(1, 1, datetime(2020, 1, 1), 10, 20, 3, 0),  # 10: 3pts, +3 GD
        _row(2, 1, datetime(2020, 1, 2), 30, 40, 1, 0),  # 30: 3pts, +1 GD
        _row(3, 1, datetime(2020, 1, 10), 10, 30, 0, 0),  # evaluar posicion de 10 y 30 antes de este partido
    ]
    out = build_context_features(rows)
    row3 = _by_team(out, 3)
    # 10 tiene mejor diferencia de gol con los mismos puntos -> mejor posicion (numero mas bajo)
    assert row3[10].league_position_before < row3[30].league_position_before


def test_standings_reset_at_season_boundary():
    rows = [
        _row(1, 1, datetime(2020, 5, 1), 10, 20, 3, 0, season_id=100),
        _row(2, 1, datetime(2020, 8, 1), 10, 30, 0, 0, season_id=101),  # temporada nueva
    ]
    out = build_context_features(rows)
    row2 = _by_team(out, 2)[10]
    assert row2.league_points_before == 0  # no arrastra puntos de la temporada anterior
