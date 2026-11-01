"""Tests de correctitud (no de leakage puro -- ver tests/test_no_leakage.py
para esos) del motor GENERICO de Forma: pooling home+away en un solo
historial (decision a), reset de temporada (decision b), arranque en frio
con fallback a liga + N efectivo (decision c), politica de huecos (span de
la ventana), y el ajuste por fuerza del rival via Elo -- tanto el del
proximo rival como el de los rivales DENTRO de la ventana reciente.

El motor es agnostico de que estadistica mide (goles, corners, tarjetas,
tiros, posesion, faltas) -- consume `TeamStatMatchRow` generico, no
`GoalsTargetRow`. Cada mercado tiene su propio adaptador que lo alimenta
(ver features/team_match_stats.py para corners/tarjetas/tiros/posesion/faltas
y build_goals_stat_rows en este modulo para goles).
"""

from datetime import datetime

import pytest

from features.build_form_features import FormConfig, TeamStatMatchRow, build_form_features

CONFIG = FormConfig(half_life_days=60.0, rolling_windows=(3, 5), min_sample=5.0, season_reset_retain_fraction=0.5)


def _row(fixture_id, league_id, starting_at, home_team_id, away_team_id, home_value, away_value, season_id=1):
    return TeamStatMatchRow(
        fixture_id=fixture_id, league_id=league_id, season_id=season_id, starting_at=starting_at,
        home_team_id=home_team_id, away_team_id=away_team_id,
        home_value=home_value, away_value=away_value,
    )


def _by_team(rows_out, fixture_id):
    return {r.team_id: r for r in rows_out if r.fixture_id == fixture_id}


def test_produces_one_row_per_team_per_fixture():
    rows = [_row(1, league_id=1, starting_at=datetime(2020, 1, 1), home_team_id=10, away_team_id=20, home_value=2, away_value=1)]
    out = build_form_features(rows, {}, CONFIG)
    assert len(out) == 2
    ids = {(r.team_id, r.is_home) for r in out}
    assert ids == {(10, True), (20, False)}


def test_league_level_anchor_is_exposed_as_its_own_feature():
    # Mismo mecanismo que ya se aplico al arbitro: el nivel actual de liga
    # (EWMA decayed, NO plano) se expone como feature propia -- no solo se
    # usa puertas adentro para el shrinkage. Necesario para que el modelo
    # pueda anclar el nivel en vez de heredar el sesgo retrospectivo de una
    # unica media historica (reports/15_sesgo_retrospectivo_forma.md).
    rows = [
        _row(1, league_id=1, starting_at=datetime(2020, 1, 1), home_team_id=10, away_team_id=20, home_value=4, away_value=0),
        _row(2, league_id=1, starting_at=datetime(2020, 1, 8), home_team_id=30, away_team_id=40, home_value=2, away_value=2),
    ]
    out = build_form_features(rows, {}, CONFIG)
    row2 = _by_team(out, 2)[30]
    # liga tiene 2 observaciones previas del partido 1 (4 y 0) -- media 2.0
    assert row2.league_level == pytest.approx(2.0)


def test_league_level_anchor_is_none_before_any_league_data():
    rows = [_row(1, league_id=1, starting_at=datetime(2020, 1, 1), home_team_id=10, away_team_id=20, home_value=4, away_value=0)]
    out = build_form_features(rows, {}, CONFIG)
    row1 = _by_team(out, 1)[10]
    assert row1.league_level is None


def test_home_and_away_matches_pool_into_a_single_history_for_the_team():
    # Decision (a): NO dos historiales separados por localia.
    rows = [
        _row(1, league_id=1, starting_at=datetime(2020, 1, 1), home_team_id=10, away_team_id=20, home_value=4, away_value=0),
        _row(2, league_id=1, starting_at=datetime(2020, 1, 8), home_team_id=30, away_team_id=10, home_value=0, away_value=2),
        _row(3, league_id=1, starting_at=datetime(2020, 1, 15), home_team_id=10, away_team_id=40, home_value=1, away_value=1),
    ]
    out = build_form_features(rows, {}, CONFIG)
    row3 = _by_team(out, 3)[10]
    assert row3.value_for_rolling[3] == pytest.approx((4.0 + 2.0) / 2)


def test_league_id_present_explicitly():
    rows = [_row(1, league_id=42, starting_at=datetime(2020, 1, 1), home_team_id=10, away_team_id=20, home_value=1, away_value=1)]
    out = build_form_features(rows, {}, CONFIG)
    assert all(r.league_id == 42 for r in out)


def test_absolute_cold_start_uses_configured_prior_not_hardcoded_zero():
    # Bug real encontrado al correr posesion contra la base: cuando NI el
    # equipo NI la liga tienen historial previo, el fallback caia siempre a
    # 0.0 -- sensato para conteos (corners, tarjetas), sin sentido para un
    # PORCENTAJE (posesion, donde el neutral real es ~50, no 0). Debe ser
    # un parametro configurable por mercado, no un literal fijo.
    config = FormConfig(
        half_life_days=60.0, rolling_windows=(3,), min_sample=5.0,
        season_reset_retain_fraction=0.5, absolute_cold_start_prior=50.0,
    )
    rows = [_row(1, league_id=1, starting_at=datetime(2020, 1, 1), home_team_id=10, away_team_id=20, home_value=45, away_value=55)]
    out = build_form_features(rows, {}, config)
    row = _by_team(out, 1)[10]
    # primer partido de la liga entera -- ni equipo ni liga tienen prior
    assert row.value_for_effective_sample == 0.0
    assert row.value_for_rate == 50.0


def test_absolute_cold_start_prior_defaults_to_zero_for_backward_compatibility():
    rows = [_row(1, league_id=1, starting_at=datetime(2020, 1, 1), home_team_id=10, away_team_id=20, home_value=3, away_value=1)]
    out = build_form_features(rows, {}, CONFIG)  # CONFIG no especifica absolute_cold_start_prior
    row = _by_team(out, 1)[10]
    assert row.value_for_rate == 0.0


def test_cold_start_falls_back_to_league_mean_with_zero_effective_sample():
    rows = [
        _row(1, league_id=1, starting_at=datetime(2020, 1, 1), home_team_id=10, away_team_id=20, home_value=3, away_value=0),
        _row(2, league_id=1, starting_at=datetime(2020, 1, 8), home_team_id=99, away_team_id=20, home_value=1, away_value=1),
    ]
    out = build_form_features(rows, {}, CONFIG)
    row2_team99 = _by_team(out, 2)[99]
    assert row2_team99.value_for_effective_sample == 0.0
    assert row2_team99.value_for_rate > 0.0


def test_season_transition_reduces_effective_sample_via_shock():
    rows = [
        _row(1, league_id=1, starting_at=datetime(2020, 5, 1), home_team_id=10, away_team_id=20, home_value=2, away_value=0, season_id=100),
        _row(2, league_id=1, starting_at=datetime(2020, 8, 1), home_team_id=10, away_team_id=30, home_value=1, away_value=0, season_id=101),
    ]
    out_with_reset = build_form_features(rows, {}, CONFIG)
    out_without_reset = build_form_features(rows, {}, FormConfig(**{**CONFIG.__dict__, "season_reset_retain_fraction": 1.0}))
    row_with_reset = _by_team(out_with_reset, 2)[10]
    row_without_reset = _by_team(out_without_reset, 2)[10]
    assert row_with_reset.value_for_effective_sample < row_without_reset.value_for_effective_sample


def test_rolling_windows_are_config_not_hardcoded():
    config = FormConfig(half_life_days=60.0, rolling_windows=(7,), min_sample=5.0, season_reset_retain_fraction=0.5)
    rows = [_row(1, league_id=1, starting_at=datetime(2020, 1, 1), home_team_id=10, away_team_id=20, home_value=1, away_value=0)]
    out = build_form_features(rows, {}, config)
    assert set(out[0].value_for_rolling.keys()) == {7}


# ==================== politica de huecos: solo cuenta observaciones validas ====================


def test_missing_observation_is_skipped_not_counted_as_zero():
    # home_value/away_value = None significa "sin dato valido" (ej. liga sin
    # cobertura de corners esa temporada) -- NO debe sumar como un 0 real.
    rows = [
        _row(1, league_id=1, starting_at=datetime(2020, 1, 1), home_team_id=10, away_team_id=20, home_value=None, away_value=5),
        _row(2, league_id=1, starting_at=datetime(2020, 1, 8), home_team_id=10, away_team_id=30, home_value=8, away_value=1),
    ]
    out = build_form_features(rows, {}, CONFIG)
    row2 = _by_team(out, 2)[10]
    # el equipo 10 solo tiene UNA observacion valida (partido 1 no cuenta, su
    # propio home_value era None) antes del partido 2 -- efectivo 0, no 1.
    assert row2.value_for_effective_sample == 0.0


def test_rolling_span_days_reflects_gaps_between_valid_observations_only():
    rows = [
        _row(1, league_id=1, starting_at=datetime(2020, 1, 1), home_team_id=10, away_team_id=20, home_value=3, away_value=1),
        _row(2, league_id=1, starting_at=datetime(2020, 2, 1), home_team_id=10, away_team_id=30, home_value=None, away_value=1),  # sin dato para el equipo 10
        _row(3, league_id=1, starting_at=datetime(2020, 4, 1), home_team_id=10, away_team_id=40, home_value=5, away_value=0),
    ]
    out = build_form_features(rows, {}, FormConfig(half_life_days=60.0, rolling_windows=(2,), min_sample=5.0, season_reset_retain_fraction=0.5))
    row3 = _by_team(out, 3)[10]
    # solo 1 observacion valida previa (partido 1) -- ventana de 2 tiene 1 solo punto -> span 0
    assert row3.value_for_rolling_span_days[2] == pytest.approx(0.0)


# ==================== ajuste por fuerza del rival (item 1) ====================


def test_opponent_elo_prior_is_the_opposing_teams_elo_for_that_fixture():
    rows = [_row(1, league_id=1, starting_at=datetime(2020, 1, 1), home_team_id=10, away_team_id=20, home_value=1, away_value=0)]
    elo_by_fixture = {1: (1600.0, 1400.0)}
    out = build_form_features(rows, elo_by_fixture, CONFIG)
    by_team = _by_team(out, 1)
    assert by_team[10].opponent_elo_prior == 1400.0
    assert by_team[20].opponent_elo_prior == 1600.0


def test_opponent_elo_prior_defaults_to_initial_rating_when_elo_data_missing():
    rows = [_row(1, league_id=1, starting_at=datetime(2020, 1, 1), home_team_id=10, away_team_id=20, home_value=1, away_value=0)]
    out = build_form_features(rows, {}, CONFIG)
    by_team = _by_team(out, 1)
    assert by_team[10].opponent_elo_prior == 1500.0
    assert by_team[20].opponent_elo_prior == 1500.0


def test_mean_opponent_elo_window_averages_elo_of_opponents_faced_within_the_window_not_the_next_one():
    # El equipo 10 enfrenta, en 2 partidos previos, rivales de Elo 1200 y
    # 1800 (media 1500) -- el 3er partido es contra alguien de Elo 2000, que
    # NO debe entrar en la media de la ventana (ese es el rival del proximo
    # partido, no uno "dentro" de la ventana historica).
    rows = [
        _row(1, league_id=1, starting_at=datetime(2020, 1, 1), home_team_id=10, away_team_id=20, home_value=1, away_value=0),
        _row(2, league_id=1, starting_at=datetime(2020, 1, 8), home_team_id=30, away_team_id=10, home_value=0, away_value=1),
        _row(3, league_id=1, starting_at=datetime(2020, 1, 15), home_team_id=10, away_team_id=40, home_value=1, away_value=1),
    ]
    elo_by_fixture = {
        1: (1200.0, 1500.0),  # rival del equipo 10 en partido 1 (visitante, id 20) tiene elo "away"=1500... ver abajo
        2: (1800.0, 1500.0),
        3: (2000.0, 1500.0),
    }
    # ajustamos para que el RIVAL del equipo 10 tenga exactamente 1200 y 1800:
    # partido 1: equipo 10 es local -> su rival (20) es el visitante -> away_elo debe ser 1200
    # partido 2: equipo 10 es visitante -> su rival (30) es el local -> home_elo debe ser 1800
    elo_by_fixture = {1: (9999.0, 1200.0), 2: (1800.0, 9999.0), 3: (2000.0, 9999.0)}

    out = build_form_features(rows, elo_by_fixture, CONFIG)
    row3 = _by_team(out, 3)[10]
    assert row3.mean_opponent_elo_window[3] == pytest.approx((1200.0 + 1800.0) / 2)
    # el rival de HOY (partido 3, id 40) tiene elo 9999 (away de la fixture 3) -- no debe filtrarse en la ventana
    assert row3.mean_opponent_elo_window[3] != pytest.approx(9999.0)


def test_mean_opponent_elo_ewma_is_also_exposed():
    rows = [
        _row(1, league_id=1, starting_at=datetime(2020, 1, 1), home_team_id=10, away_team_id=20, home_value=1, away_value=0),
        _row(2, league_id=1, starting_at=datetime(2020, 6, 1), home_team_id=10, away_team_id=30, home_value=1, away_value=0),
    ]
    elo_by_fixture = {1: (9999.0, 1300.0), 2: (9999.0, 1700.0)}
    out = build_form_features(rows, elo_by_fixture, CONFIG)
    row2 = _by_team(out, 2)[10]
    assert row2.mean_opponent_elo_ewma == pytest.approx(1300.0)  # unico rival previo: equipo 20, elo 1300


def test_mean_opponent_elo_window_is_none_for_a_teams_first_match():
    rows = [_row(1, league_id=1, starting_at=datetime(2020, 1, 1), home_team_id=10, away_team_id=20, home_value=1, away_value=0)]
    out = build_form_features(rows, {}, CONFIG)
    row1 = _by_team(out, 1)[10]
    assert row1.mean_opponent_elo_window[3] is None
    assert row1.mean_opponent_elo_ewma is None


# ==================== ratio-de-sumas, no promedio-de-ratios (pedido explicito) ====================
# Una feature de ratio (ej. corners_per_shot = corners_value_for_rate /
# shots_value_for_rate) DEBE construirse como "acumular numerador y
# denominador por separado dentro de la ventana, dividir al final" -- no
# como "promediar el ratio partido a partido" (un partido de 2 tiros no
# puede pesar igual que uno de 20). Esto confirma que la EWMA de
# TemporalHistory ya tiene esa propiedad por construccion: dividir dos
# medias ponderadas (corners_ewma / shots_ewma) que comparten los MISMOS
# pesos por fecha equivale exactamente a dividir las sumas ponderadas
# (los denominadores de peso se cancelan) -- NO es un promedio de ratios
# partido a partido.


def test_value_for_rate_ratio_equals_ratio_of_sums_not_average_of_per_match_ratios():
    # min_sample=0 para que el shrinkage no pese (weight=1.0 siempre) y el
    # test aisle limpiamente la propiedad de la EWMA, no la mezcla con el
    # prior de liga.
    config_no_shrinkage = FormConfig(half_life_days=1e9, rolling_windows=(), min_sample=0.0, season_reset_retain_fraction=1.0)

    # equipo 10: partido A (corners=10, tiros=2 -> ratio 5.0), partido B
    # (corners=2, tiros=20 -> ratio 0.1) -- mismo dia para que el
    # decaimiento no distorsione la comparacion (peso identico en ambos).
    same_day = datetime(2020, 1, 1)
    corners_rows = [
        _row(1, league_id=1, starting_at=same_day, home_team_id=10, away_team_id=888, home_value=10, away_value=0),
        _row(2, league_id=1, starting_at=same_day, home_team_id=10, away_team_id=889, home_value=2, away_value=0),
        _row(3, league_id=1, starting_at=datetime(2020, 6, 1), home_team_id=10, away_team_id=999, home_value=0, away_value=0),
    ]
    shots_rows = [
        _row(1, league_id=1, starting_at=same_day, home_team_id=10, away_team_id=888, home_value=2, away_value=0),
        _row(2, league_id=1, starting_at=same_day, home_team_id=10, away_team_id=889, home_value=20, away_value=0),
        _row(3, league_id=1, starting_at=datetime(2020, 6, 1), home_team_id=10, away_team_id=999, home_value=0, away_value=0),
    ]
    corners_out = {(f.fixture_id, f.team_id): f for f in build_form_features(corners_rows, {}, config_no_shrinkage)}
    shots_out = {(f.fixture_id, f.team_id): f for f in build_form_features(shots_rows, {}, config_no_shrinkage)}

    corners_rate = corners_out[(3, 10)].value_for_rate
    shots_rate = shots_out[(3, 10)].value_for_rate
    ratio = corners_rate / shots_rate

    naive_average_of_per_match_ratios = (10 / 2 + 2 / 20) / 2  # = 2.55 -- lo que NO queremos
    ratio_of_sums = (10 + 2) / (2 + 20)  # = 12/22 ≈ 0.5455 -- lo correcto

    assert ratio == pytest.approx(ratio_of_sums, rel=1e-6)
    assert ratio != pytest.approx(naive_average_of_per_match_ratios, rel=1e-2)
