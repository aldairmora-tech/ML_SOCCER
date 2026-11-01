"""Tests de no-leakage temporal, uno por familia de features (Fase 3).

Regla innegociable (PROMPT~1.MD): toda feature de un partido en fecha T se
computa SOLO con informacion estrictamente anterior a T. El patron de test
mas fuerte no es solo "el resultado usa las fechas correctas" -- es
MUTAR el target de un partido FUTURO y verificar que el feature de un
partido PASADO no cambia. Si cambiara, habria fuga.
"""

from dataclasses import replace
from datetime import datetime

import pytest

from features.build_referee_features import build_referee_card_rate_features
from features.cards_target import CardsTargetRow
from features.elo import EloConfig
from features.build_elo_features import build_elo_features
from features.build_context_features import ContextMatchRow, build_context_features
from features.build_form_features import FormConfig, TeamStatMatchRow, build_form_features
from features.build_lineup_features import FixtureRow as LineupFixtureRow, LineupQualityRow, LineupRow, XIConfig, build_xi_features
from features.build_lineup_turnover_features import build_lineup_turnover_features
from features.stat_coverage import CoverageIndex, is_stat_enabled_for_league
from features.build_h2h_features import H2HConfig, H2HMatchRow, build_h2h_features
from features.goals_target import GoalsTargetRow
from features.referee import RefereeFeatureConfig, RefereeWindowStrategy

CONFIG = RefereeFeatureConfig(strategy=RefereeWindowStrategy.FULL_HISTORY_SHRINKAGE, min_sample=15.0)
ELO_CONFIG = EloConfig()
FORM_CONFIG = FormConfig(half_life_days=60.0, rolling_windows=(3, 5), min_sample=5.0, season_reset_retain_fraction=0.5)
H2H_CONFIG = H2HConfig(half_life_days=1460.0, min_sample=8.0, rolling_windows=(3,))


def _row(fixture_id, league_id, starting_at, referee_id, cards_total, target_uncertain=False):
    return CardsTargetRow(
        fixture_id=fixture_id, league_id=league_id, starting_at=starting_at,
        referee_canonical_id=referee_id, cards_total=cards_total, source="aggregate",
        target_uncertain=target_uncertain,
        home_team_id=100, away_team_id=200, home_cards=None, away_cards=None,
    )


def _goals_row(fixture_id, league_id, starting_at, home_team_id, away_team_id, home_goals, away_goals, season_id=1):
    return GoalsTargetRow(
        fixture_id=fixture_id, league_id=league_id, starting_at=starting_at,
        home_team_id=home_team_id, away_team_id=away_team_id,
        home_goals=home_goals, away_goals=away_goals, season_id=season_id,
    )


# ==================== familia: referee_card_rate ====================


def test_referee_family_earliest_match_by_a_referee_has_zero_prior_sample():
    rows = [
        _row(1, league_id=1, starting_at=datetime(2020, 1, 1), referee_id=10, cards_total=5),
        _row(2, league_id=1, starting_at=datetime(2020, 6, 1), referee_id=10, cards_total=3),
    ]
    features = {f.fixture_id: f for f in build_referee_card_rate_features(rows, CONFIG)}
    assert features[1].referee_effective_sample == 0.0


def test_referee_family_second_match_only_sees_the_first_not_a_later_one():
    rows = [
        _row(1, league_id=1, starting_at=datetime(2020, 1, 1), referee_id=10, cards_total=5),
        _row(2, league_id=1, starting_at=datetime(2020, 6, 1), referee_id=10, cards_total=3),
        _row(3, league_id=1, starting_at=datetime(2020, 12, 1), referee_id=10, cards_total=9),
    ]
    features = {f.fixture_id: f for f in build_referee_card_rate_features(rows, CONFIG)}
    assert features[2].referee_effective_sample > 0.0
    assert features[3].referee_effective_sample > features[2].referee_effective_sample


def test_referee_family_mutating_a_future_match_does_not_change_a_past_fixtures_feature():
    # EL test de no-leakage real: cambiar el resultado de un partido futuro
    # no puede alterar el feature ya calculado de un partido pasado. Nota:
    # el feature de un fixture NUNCA usa su propio cards_total (seria fuga
    # directa) -- por eso se muta un CUARTO partido, posterior a los 3
    # existentes, y se verifica que 1/2/3 no cambian pero el propio partido
    # mutado (el 4) sí ve reflejado su nuevo valor en su feature (heredado
    # por partidos futuros a EL, no en si mismo).
    rows = [
        _row(1, league_id=1, starting_at=datetime(2020, 1, 1), referee_id=10, cards_total=5),
        _row(2, league_id=1, starting_at=datetime(2020, 6, 1), referee_id=10, cards_total=3),
        _row(3, league_id=1, starting_at=datetime(2020, 12, 1), referee_id=10, cards_total=9),
    ]
    before = {f.fixture_id: f for f in build_referee_card_rate_features(rows, CONFIG)}

    future = _row(4, league_id=1, starting_at=datetime(2021, 6, 1), referee_id=10, cards_total=1)
    features_with_future = {f.fixture_id: f for f in build_referee_card_rate_features(rows + [future], CONFIG)}
    features_with_mutated_future = {
        f.fixture_id: f
        for f in build_referee_card_rate_features(rows + [replace(future, cards_total=99)], CONFIG)
    }

    assert before[1].referee_card_rate == features_with_future[1].referee_card_rate == features_with_mutated_future[1].referee_card_rate
    assert before[2].referee_card_rate == features_with_future[2].referee_card_rate == features_with_mutated_future[2].referee_card_rate
    assert before[3].referee_card_rate == features_with_future[3].referee_card_rate == features_with_mutated_future[3].referee_card_rate
    # el propio fixture 4 tampoco usa su propio cards_total -- pero un QUINTO
    # partido posterior al 4 SI deberia reflejar el cambio.
    later = _row(5, league_id=1, starting_at=datetime(2021, 12, 1), referee_id=10, cards_total=0)
    after_features = {f.fixture_id: f for f in build_referee_card_rate_features(rows + [future, later], CONFIG)}
    mutated_features = {
        f.fixture_id: f
        for f in build_referee_card_rate_features(rows + [replace(future, cards_total=99), later], CONFIG)
    }
    assert after_features[5].referee_card_rate != mutated_features[5].referee_card_rate


def test_referee_family_two_fixtures_at_the_exact_same_timestamp_do_not_see_each_other():
    same_ts = datetime(2020, 1, 1)
    rows = [
        _row(1, league_id=1, starting_at=same_ts, referee_id=10, cards_total=5),
        _row(2, league_id=1, starting_at=same_ts, referee_id=10, cards_total=3),
    ]
    features = {f.fixture_id: f for f in build_referee_card_rate_features(rows, CONFIG)}
    assert features[1].referee_effective_sample == 0.0
    assert features[2].referee_effective_sample == 0.0


def test_referee_family_league_mean_only_uses_strictly_prior_fixtures_in_that_league():
    rows = [
        _row(1, league_id=1, starting_at=datetime(2020, 1, 1), referee_id=None, cards_total=2),
        _row(2, league_id=1, starting_at=datetime(2020, 6, 1), referee_id=None, cards_total=10),
    ]
    before = {f.fixture_id: f for f in build_referee_card_rate_features(rows, CONFIG)}

    mutated_rows = [rows[0], replace(rows[1], cards_total=999)]
    after = {f.fixture_id: f for f in build_referee_card_rate_features(mutated_rows, CONFIG)}

    assert before[1].league_mean_cards_prior == after[1].league_mean_cards_prior


def test_referee_family_different_leagues_do_not_share_history():
    rows = [
        _row(1, league_id=1, starting_at=datetime(2020, 1, 1), referee_id=None, cards_total=2),
        _row(2, league_id=2, starting_at=datetime(2020, 6, 1), referee_id=None, cards_total=10),
    ]
    features = {f.fixture_id: f for f in build_referee_card_rate_features(rows, CONFIG)}
    # liga 2 no tiene historial propio -- cae al fallback global, no al de la liga 1 directamente
    assert features[2].league_mean_cards_prior != 10.0


def test_referee_family_output_includes_league_id_explicitly():
    rows = [_row(1, league_id=7, starting_at=datetime(2020, 1, 1), referee_id=None, cards_total=2)]
    features = build_referee_card_rate_features(rows, CONFIG)
    assert features[0].league_id == 7


def test_referee_family_unknown_referee_falls_back_to_league_mean():
    rows = [
        _row(1, league_id=1, starting_at=datetime(2020, 1, 1), referee_id=10, cards_total=8),
        _row(2, league_id=1, starting_at=datetime(2020, 6, 1), referee_id=None, cards_total=4),
    ]
    features = {f.fixture_id: f for f in build_referee_card_rate_features(rows, CONFIG)}
    assert features[2].referee_card_rate == features[2].league_mean_cards_prior


# ==================== familia: elo ====================


def test_elo_family_first_match_of_both_teams_starts_at_initial_rating():
    rows = [_goals_row(1, league_id=1, starting_at=datetime(2020, 1, 1), home_team_id=10, away_team_id=20, home_goals=1, away_goals=0)]
    features = {f.fixture_id: f for f in build_elo_features(rows, ELO_CONFIG)}
    assert features[1].home_elo_prior == ELO_CONFIG.initial_rating
    assert features[1].away_elo_prior == ELO_CONFIG.initial_rating


def test_elo_family_second_match_reflects_the_first_result_not_a_later_one():
    rows = [
        _goals_row(1, league_id=1, starting_at=datetime(2020, 1, 1), home_team_id=10, away_team_id=20, home_goals=3, away_goals=0),
        _goals_row(2, league_id=1, starting_at=datetime(2020, 6, 1), home_team_id=10, away_team_id=30, home_goals=0, away_goals=0),
    ]
    features = {f.fixture_id: f for f in build_elo_features(rows, ELO_CONFIG)}
    # el equipo 10 gano goleando en el partido 1 -- su rating de entrada al partido 2 debe ser mayor al inicial
    assert features[2].home_elo_prior > ELO_CONFIG.initial_rating


def test_elo_family_mutating_a_future_match_does_not_change_a_past_fixtures_rating():
    rows = [
        _goals_row(1, league_id=1, starting_at=datetime(2020, 1, 1), home_team_id=10, away_team_id=20, home_goals=1, away_goals=0),
        _goals_row(2, league_id=1, starting_at=datetime(2020, 6, 1), home_team_id=10, away_team_id=30, home_goals=1, away_goals=1),
    ]
    before = {f.fixture_id: f for f in build_elo_features(rows, ELO_CONFIG)}

    future = _goals_row(3, league_id=1, starting_at=datetime(2021, 1, 1), home_team_id=10, away_team_id=40, home_goals=5, away_goals=0)
    with_future = {f.fixture_id: f for f in build_elo_features(rows + [future], ELO_CONFIG)}
    with_mutated_future = {
        f.fixture_id: f
        for f in build_elo_features(rows + [replace(future, home_goals=0, away_goals=5)], ELO_CONFIG)
    }

    assert before[1] == with_future[1] == with_mutated_future[1]
    assert before[2] == with_future[2] == with_mutated_future[2]

    later = _goals_row(4, league_id=1, starting_at=datetime(2021, 6, 1), home_team_id=10, away_team_id=50, home_goals=0, away_goals=0)
    after_future = {f.fixture_id: f for f in build_elo_features(rows + [future, later], ELO_CONFIG)}
    after_mutated = {
        f.fixture_id: f
        for f in build_elo_features(rows + [replace(future, home_goals=0, away_goals=5), later], ELO_CONFIG)
    }
    assert after_future[4].home_elo_prior != after_mutated[4].home_elo_prior


def test_elo_family_two_fixtures_at_the_exact_same_timestamp_do_not_see_each_other():
    same_ts = datetime(2020, 1, 1)
    rows = [
        _goals_row(1, league_id=1, starting_at=same_ts, home_team_id=10, away_team_id=20, home_goals=5, away_goals=0),
        _goals_row(2, league_id=1, starting_at=same_ts, home_team_id=30, away_team_id=40, home_goals=1, away_goals=1),
    ]
    features = {f.fixture_id: f for f in build_elo_features(rows, ELO_CONFIG)}
    assert features[1].home_elo_prior == ELO_CONFIG.initial_rating
    assert features[2].home_elo_prior == ELO_CONFIG.initial_rating


def test_elo_family_ratings_use_a_single_pool_per_team_across_leagues():
    # Correccion del usuario: el Barcelona es el MISMO equipo el sabado en
    # Liga y el martes en Champions -- una pool separada por (league_id,
    # team_id) fragmenta su historial y deja a las copas continentales (las
    # que menos partidos por temporada tienen) con la peor estimacion de
    # fuerza. Una sola pool por team_id, sin importar en que liga jugo cada
    # partido previo.
    rows = [
        _goals_row(1, league_id=1, starting_at=datetime(2020, 1, 1), home_team_id=10, away_team_id=20, home_goals=5, away_goals=0),
        _goals_row(2, league_id=2, starting_at=datetime(2020, 6, 1), home_team_id=10, away_team_id=99, home_goals=0, away_goals=0),
    ]
    features = {f.fixture_id: f for f in build_elo_features(rows, ELO_CONFIG)}
    # el equipo 10 goleo en la liga 1 -- su rating de entrada al partido de
    # la liga 2 (copa continental) debe HEREDAR esa fuerza, no arrancar de cero.
    assert features[2].home_elo_prior > ELO_CONFIG.initial_rating


def test_elo_family_rating_pool_is_keyed_by_team_not_by_team_and_league():
    # Mismo equipo, mismo id, en dos ligas -- el segundo partido (liga
    # distinta) debe ver EXACTAMENTE el rating resultante del primero.
    rows = [
        _goals_row(1, league_id=1, starting_at=datetime(2020, 1, 1), home_team_id=10, away_team_id=20, home_goals=3, away_goals=1),
    ]
    only_row_feature = build_elo_features(rows, ELO_CONFIG)[0]
    from features.elo import update_ratings
    expected_home_after, _ = update_ratings(
        only_row_feature.home_elo_prior, only_row_feature.away_elo_prior, 3, 1, ELO_CONFIG
    )

    rows_with_second = rows + [
        _goals_row(2, league_id=2, starting_at=datetime(2020, 6, 1), home_team_id=10, away_team_id=99, home_goals=0, away_goals=0),
    ]
    features = {f.fixture_id: f for f in build_elo_features(rows_with_second, ELO_CONFIG)}
    assert features[2].home_elo_prior == pytest.approx(expected_home_after)


def test_elo_family_output_includes_league_id_explicitly():
    rows = [_goals_row(1, league_id=7, starting_at=datetime(2020, 1, 1), home_team_id=10, away_team_id=20, home_goals=1, away_goals=0)]
    features = build_elo_features(rows, ELO_CONFIG)
    assert features[0].league_id == 7


# ==================== familia: forma (motor generico, todos los mercados) ====================


def _stat_row(fixture_id, league_id, starting_at, home_team_id, away_team_id, home_value, away_value, season_id=1):
    return TeamStatMatchRow(
        fixture_id=fixture_id, league_id=league_id, season_id=season_id, starting_at=starting_at,
        home_team_id=home_team_id, away_team_id=away_team_id,
        home_value=home_value, away_value=away_value,
    )


def _form_by_team(rows_out, fixture_id):
    return {r.team_id: r for r in rows_out if r.fixture_id == fixture_id}


def test_form_family_earliest_match_by_a_team_has_zero_prior_sample():
    rows = [_stat_row(1, league_id=1, starting_at=datetime(2020, 1, 1), home_team_id=10, away_team_id=20, home_value=2, away_value=0)]
    out = build_form_features(rows, {}, FORM_CONFIG)
    by_team = _form_by_team(out, 1)
    assert by_team[10].value_for_effective_sample == 0.0
    assert by_team[20].value_for_effective_sample == 0.0


def test_form_family_mutating_a_future_match_does_not_change_a_past_teams_feature():
    rows = [
        _stat_row(1, league_id=1, starting_at=datetime(2020, 1, 1), home_team_id=10, away_team_id=20, home_value=2, away_value=0),
        _stat_row(2, league_id=1, starting_at=datetime(2020, 6, 1), home_team_id=10, away_team_id=30, home_value=1, away_value=1),
    ]
    future = _stat_row(3, league_id=1, starting_at=datetime(2021, 1, 1), home_team_id=10, away_team_id=40, home_value=5, away_value=0)
    with_future = _form_by_team(build_form_features(rows + [future], {}, FORM_CONFIG), 2)
    with_mutated_future = _form_by_team(
        build_form_features(rows + [replace(future, home_value=0, away_value=5)], {}, FORM_CONFIG), 2
    )

    before_by_fixture_2 = _form_by_team([f for f in build_form_features(rows, {}, FORM_CONFIG) if f.fixture_id == 2], 2)
    assert before_by_fixture_2[10].value_for_rate == with_future[10].value_for_rate == with_mutated_future[10].value_for_rate
    assert before_by_fixture_2[10].value_for_rolling == with_future[10].value_for_rolling == with_mutated_future[10].value_for_rolling
    # tambien el ajuste por fuerza del rival (mean_opponent_elo_window) debe respetar la garantia
    assert before_by_fixture_2[10].mean_opponent_elo_window == with_future[10].mean_opponent_elo_window == with_mutated_future[10].mean_opponent_elo_window

    later = _stat_row(4, league_id=1, starting_at=datetime(2021, 6, 1), home_team_id=10, away_team_id=50, home_value=0, away_value=0)
    after_future = _form_by_team(build_form_features(rows + [future, later], {}, FORM_CONFIG), 4)
    after_mutated = _form_by_team(
        build_form_features(rows + [replace(future, home_value=0, away_value=5), later], {}, FORM_CONFIG), 4
    )
    assert after_future[10].value_for_rate != after_mutated[10].value_for_rate


def test_form_family_two_fixtures_at_the_exact_same_timestamp_do_not_see_each_other():
    same_ts = datetime(2020, 1, 1)
    rows = [
        _stat_row(1, league_id=1, starting_at=same_ts, home_team_id=10, away_team_id=20, home_value=5, away_value=0),
        _stat_row(2, league_id=1, starting_at=same_ts, home_team_id=30, away_team_id=40, home_value=1, away_value=1),
    ]
    out = build_form_features(rows, {}, FORM_CONFIG)
    assert all(r.value_for_effective_sample == 0.0 for r in out)


def test_form_family_different_teams_do_not_share_history():
    rows = [
        _stat_row(1, league_id=1, starting_at=datetime(2020, 1, 1), home_team_id=10, away_team_id=20, home_value=5, away_value=0),
        _stat_row(2, league_id=1, starting_at=datetime(2020, 6, 1), home_team_id=99, away_team_id=20, home_value=1, away_value=1),
    ]
    out = build_form_features(rows, {}, FORM_CONFIG)
    row2_team99 = _form_by_team(out, 2)[99]
    assert row2_team99.value_for_effective_sample == 0.0  # equipo 99 nunca jugo antes


def test_form_family_output_includes_league_id_explicitly():
    rows = [_stat_row(1, league_id=7, starting_at=datetime(2020, 1, 1), home_team_id=10, away_team_id=20, home_value=1, away_value=0)]
    out = build_form_features(rows, {}, FORM_CONFIG)
    assert all(r.league_id == 7 for r in out)


def test_form_family_promoted_team_cold_start_with_no_history_anywhere():
    # Item 3b: equipo recien ascendido, SIN historial en ninguna liga --
    # arranque en frio absoluto. Cae al prior de liga (o 0.0 si tampoco la
    # liga tiene datos previos), N efectivo 0, sin excepciones.
    rows = [
        _stat_row(1, league_id=1, starting_at=datetime(2020, 1, 1), home_team_id=10, away_team_id=20, home_value=3, away_value=1),
        _stat_row(2, league_id=1, starting_at=datetime(2020, 6, 1), home_team_id=777, away_team_id=20, home_value=2, away_value=2),
    ]
    out = build_form_features(rows, {}, FORM_CONFIG)
    row_promoted = _form_by_team(out, 2)[777]
    assert row_promoted.value_for_effective_sample == 0.0
    assert row_promoted.value_for_rate > 0.0  # cae al prior de liga, no es 0/None


def test_form_family_promoted_team_cold_start_in_this_league_but_warm_in_another_division():
    # Item 3b: equipo recien ascendido, SIN historial en la liga NUEVA, pero
    # CON historial en la division de la que vino (otra league_id). La pool
    # de Forma es por team_id (no por (league_id, team_id), igual que Elo
    # tras la correccion del usuario) -- documentado como decision
    # consistente con Elo, no un bug: el historial de la division anterior
    # SI se hereda.
    rows = [
        _stat_row(1, league_id=2, starting_at=datetime(2019, 5, 1), home_team_id=777, away_team_id=888, home_value=4, away_value=0),  # division vieja
        _stat_row(2, league_id=1, starting_at=datetime(2020, 8, 1), home_team_id=777, away_team_id=20, home_value=1, away_value=1),  # division nueva (ascendido)
    ]
    out = build_form_features(rows, {}, FORM_CONFIG)
    row_promoted = _form_by_team(out, 2)[777]
    # N efectivo > 0 porque hereda el historial de la otra division -- NO arranca en 0.
    assert row_promoted.value_for_effective_sample > 0.0


# ==================== familia: contexto ====================


def _ctx_row(fixture_id, league_id, starting_at, home_team_id, away_team_id, home_goals, away_goals, season_id=1, is_cup=False):
    return ContextMatchRow(
        fixture_id=fixture_id, league_id=league_id, season_id=season_id, starting_at=starting_at,
        home_team_id=home_team_id, away_team_id=away_team_id,
        home_goals=home_goals, away_goals=away_goals, is_cup_competition=is_cup,
    )


def _ctx_by_team(rows_out, fixture_id):
    return {r.team_id: r for r in rows_out if r.fixture_id == fixture_id}


def test_context_family_mutating_a_future_match_does_not_change_a_past_teams_feature():
    rows = [
        _ctx_row(1, 1, datetime(2020, 1, 1), 10, 20, 2, 0),
        _ctx_row(2, 1, datetime(2020, 1, 8), 10, 30, 1, 1),
    ]
    future = _ctx_row(3, 1, datetime(2020, 1, 15), 10, 40, 5, 0, is_cup=True)
    before = _ctx_by_team([r for r in build_context_features(rows) if r.fixture_id == 2], 2)
    with_future = _ctx_by_team(build_context_features(rows + [future]), 2)
    with_mutated_future = _ctx_by_team(
        build_context_features(rows + [replace(future, home_goals=0, away_goals=5, is_cup_competition=False)]), 2
    )

    assert before[10].rest_days == with_future[10].rest_days == with_mutated_future[10].rest_days
    assert before[10].league_points_before == with_future[10].league_points_before == with_mutated_future[10].league_points_before
    assert before[10].matches_last_14_days == with_future[10].matches_last_14_days == with_mutated_future[10].matches_last_14_days

    later = _ctx_row(4, 1, datetime(2020, 1, 20), 10, 50, 0, 0)
    after_future = _ctx_by_team(build_context_features(rows + [future, later]), 4)
    after_mutated = _ctx_by_team(
        build_context_features(rows + [replace(future, home_goals=0, away_goals=5, is_cup_competition=False)] + [later]), 4
    )
    assert after_future[10].league_points_before != after_mutated[10].league_points_before
    assert after_future[10].came_from_cup_match != after_mutated[10].came_from_cup_match


def test_context_family_two_fixtures_at_the_exact_same_timestamp_do_not_see_each_other():
    same_ts = datetime(2020, 1, 1)
    rows = [
        _ctx_row(1, 1, same_ts, 10, 20, 5, 0),
        _ctx_row(2, 1, same_ts, 30, 40, 1, 1),
    ]
    out = build_context_features(rows)
    assert all(r.rest_days is None for r in out)
    assert all(r.league_points_before == 0 for r in out)


def test_context_family_output_includes_league_id_explicitly():
    rows = [_ctx_row(1, 7, datetime(2020, 1, 1), 10, 20, 1, 0)]
    out = build_context_features(rows)
    assert all(r.league_id == 7 for r in out)


# ==================== familia: H2H ====================


def _h2h_row(fixture_id, league_id, starting_at, home_team_id, away_team_id, home_goals, away_goals):
    return H2HMatchRow(
        fixture_id=fixture_id, league_id=league_id, starting_at=starting_at,
        home_team_id=home_team_id, away_team_id=away_team_id,
        home_goals=home_goals, away_goals=away_goals,
    )


def _h2h_by_team(rows_out, fixture_id):
    return {r.team_id: r for r in rows_out if r.fixture_id == fixture_id}


def test_h2h_family_earliest_meeting_has_zero_prior_sample():
    rows = [_h2h_row(1, 1, datetime(2020, 1, 1), 10, 20, 2, 1)]
    out = build_h2h_features(rows, H2H_CONFIG)
    by_team = _h2h_by_team(out, 1)
    assert by_team[10].h2h_effective_sample == 0.0
    assert by_team[20].h2h_effective_sample == 0.0


def test_h2h_family_mutating_a_future_meeting_does_not_change_a_past_pairs_feature():
    rows = [
        _h2h_row(1, 1, datetime(2015, 1, 1), 10, 20, 3, 0),
        _h2h_row(2, 1, datetime(2017, 1, 1), 10, 20, 1, 1),
    ]
    future = _h2h_row(3, 1, datetime(2020, 1, 1), 10, 20, 5, 0)
    before = _h2h_by_team([r for r in build_h2h_features(rows, H2H_CONFIG) if r.fixture_id == 2], 2)
    with_future = _h2h_by_team(build_h2h_features(rows + [future], H2H_CONFIG), 2)
    with_mutated_future = _h2h_by_team(
        build_h2h_features(rows + [replace(future, home_goals=0, away_goals=5)], H2H_CONFIG), 2
    )
    assert before[10].h2h_goals_for_rate == with_future[10].h2h_goals_for_rate == with_mutated_future[10].h2h_goals_for_rate

    later = _h2h_row(4, 1, datetime(2021, 1, 1), 10, 20, 0, 0)
    after_future = _h2h_by_team(build_h2h_features(rows + [future, later], H2H_CONFIG), 4)
    after_mutated = _h2h_by_team(
        build_h2h_features(rows + [replace(future, home_goals=0, away_goals=5), later], H2H_CONFIG), 4
    )
    assert after_future[10].h2h_goals_for_rate != after_mutated[10].h2h_goals_for_rate


def test_h2h_family_two_fixtures_at_the_exact_same_timestamp_do_not_see_each_other():
    same_ts = datetime(2020, 1, 1)
    rows = [
        _h2h_row(1, 1, same_ts, 10, 20, 5, 0),
        _h2h_row(2, 1, same_ts, 10, 20, 0, 0),  # mismo par, mismo instante -- no deben verse
    ]
    out = build_h2h_features(rows, H2H_CONFIG)
    assert all(r.h2h_effective_sample == 0.0 for r in out)


def test_h2h_family_output_includes_league_id_explicitly():
    rows = [_h2h_row(1, 7, datetime(2020, 1, 1), 10, 20, 1, 0)]
    out = build_h2h_features(rows, H2H_CONFIG)
    assert all(r.league_id == 7 for r in out)


def _lineup_case_fixture(fid, ts, home=10, away=20):
    return LineupFixtureRow(fid, 1, 1, ts, home, away)


def _lineup_case_data(fixtures, invalid_ids=()):
    lineups, quality = [], []
    for fixture in fixtures:
        for team in (fixture.home_team_id, fixture.away_team_id):
            valid = fixture.fixture_id not in invalid_ids
            players = list(range(team * 100, team * 100 + 11))
            # Fixture four has a changed XI to ensure the future mutation is material.
            if fixture.fixture_id == 4 and team == 10:
                players = list(range(team * 100 + 20, team * 100 + 31))
            if valid:
                lineups.extend(LineupRow(fixture.fixture_id, team, p, 11, 90) for p in players)
            quality.append(LineupQualityRow(fixture.fixture_id, team, 11 if valid else 0, 11 if valid else 0, 11 if valid else 0, valid))
    return lineups, quality


def test_xi_family_mutating_a_future_xi_does_not_change_a_past_xi_delta():
    fixtures = [_lineup_case_fixture(i, datetime(2020, 1, i)) for i in (1, 2, 3)]
    future = _lineup_case_fixture(4, datetime(2020, 1, 4))
    lineups, quality = _lineup_case_data(fixtures + [future])
    original = {(r.fixture_id, r.team_id): r for r in build_xi_features(lineups, quality, fixtures + [future])}
    changed = [r for r in lineups if r.fixture_id != 4]
    changed.extend(LineupRow(4, 10, p, 11, 90) for p in range(1000, 1011))
    mutated = {(r.fixture_id, r.team_id): r for r in build_xi_features(changed, quality, fixtures + [future])}
    assert original[3, 10].xi_delta == mutated[3, 10].xi_delta


def test_xi_features_use_individual_weight_delta_and_expose_absences_and_new_starters():
    assert XIConfig().half_life_days == 60.0
    fixtures = [_lineup_case_fixture(i, datetime(2020, 1, i)) for i in range(1, 7)]
    lineups, quality = [], []
    usual = list(range(1000, 1011))
    for fixture in fixtures:
        for team in (10, 20):
            starters = usual
            if fixture.fixture_id == 6 and team == 10:
                starters = usual[:10] + [9999]
            lineups.extend(LineupRow(fixture.fixture_id, team, p, 11, 90) for p in starters)
            quality.append(LineupQualityRow(fixture.fixture_id, team, 11, 11, 11, True))
    team_row = next(r for r in build_xi_features(lineups, quality, fixtures) if r.fixture_id == 6 and r.team_id == 10)
    assert team_row.xi_delta is not None and team_row.xi_delta < 0
    assert team_row.xi_usual_absent_weight is not None and team_row.xi_usual_absent_weight > 0
    assert team_row.xi_new_starters_count == 1
    assert team_row.xi_available is True


def test_xi_missing_minutes_fall_back_to_starter_rate_and_invalid_row_has_missing_values():
    fixtures = [_lineup_case_fixture(i, datetime(2020, 1, i)) for i in (1, 2)]
    lineups, quality = _lineup_case_data(fixtures, invalid_ids=(2,))
    lineups = [replace(r, minutes_played=None) for r in lineups]
    output = {(r.fixture_id, r.team_id): r for r in build_xi_features(lineups, quality, fixtures)}
    invalid = output[2, 10]
    assert invalid.xi_delta is None and invalid.xi_usual_absent_weight is None
    assert invalid.xi_new_starters_count is None and invalid.xi_available is False


def test_turnover_with_invalid_intermediate_xi_does_not_skip_to_last_valid():
    fixtures = [_lineup_case_fixture(i, datetime(2020, 1, i)) for i in (1, 2, 3)]
    lineups, quality = _lineup_case_data(fixtures, invalid_ids=(2,))
    output = {(r.fixture_id, r.team_id): r for r in build_lineup_turnover_features(lineups, quality, fixtures)}
    assert output[3, 10].turnover_vs_last is None


def test_same_timestamp_fixtures_and_coverage_gate_do_not_contaminate_each_other():
    ts = datetime(2020, 1, 1)
    fixtures = [_lineup_case_fixture(1, ts, 10, 20), _lineup_case_fixture(2, ts, 30, 40)]
    lineups, quality = _lineup_case_data(fixtures)
    out = build_xi_features(lineups, quality, fixtures)
    assert all(r.xi_effective_sample == 0.0 for r in out)
    coverage_as_of = datetime(2020, 2, 1)
    prior = tuple((datetime(2020, 1, day), True) for day in range(1, 21))
    index = CoverageIndex({1: prior + ((coverage_as_of, True), (coverage_as_of, False))})
    mutated_same_time = CoverageIndex({1: prior + ((coverage_as_of, False), (coverage_as_of, True))})
    assert is_stat_enabled_for_league(index, 1, coverage_as_of)
    assert is_stat_enabled_for_league(mutated_same_time, 1, coverage_as_of)
