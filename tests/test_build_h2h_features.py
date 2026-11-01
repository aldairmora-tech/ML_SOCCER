"""H2H (PROMPT~1.MD): historico especifico entre DOS equipos (no equipo vs
liga), con decaimiento temporal, "sin sobrepesarlo" -- min_sample
deliberadamente alto para que la muestra tipicamente chica de h2h (2-4
encuentros/año entre el mismo par) se quede shrinkeada hacia el nivel
general de la liga salvo que haya una historia sustancial. Alcance de esta
primera instancia: goles (el mismo patron es extensible a otras
estadisticas con solo cambiar el insumo, igual que Forma).
"""

from datetime import datetime

import pytest

from features.build_h2h_features import H2HConfig, H2HMatchRow, build_h2h_features

CONFIG = H2HConfig(half_life_days=1460.0, min_sample=8.0, rolling_windows=(3,))


def _row(fixture_id, league_id, starting_at, home_team_id, away_team_id, home_goals, away_goals):
    return H2HMatchRow(
        fixture_id=fixture_id, league_id=league_id, starting_at=starting_at,
        home_team_id=home_team_id, away_team_id=away_team_id,
        home_goals=home_goals, away_goals=away_goals,
    )


def _by_team(rows_out, fixture_id):
    return {r.team_id: r for r in rows_out if r.fixture_id == fixture_id}


def test_first_ever_meeting_has_zero_effective_sample():
    rows = [_row(1, 1, datetime(2020, 1, 1), 10, 20, 2, 1)]
    out = build_h2h_features(rows, CONFIG)
    by_team = _by_team(out, 1)
    assert by_team[10].h2h_effective_sample == 0.0
    assert by_team[20].h2h_effective_sample == 0.0


def test_h2h_history_is_specific_to_the_pair_not_the_team_in_general():
    rows = [
        _row(1, 1, datetime(2015, 1, 1), 10, 20, 5, 0),   # 10 vs 20: golea
        _row(2, 1, datetime(2020, 1, 1), 10, 30, 0, 0),   # 10 vs 30: primer cruce, NO debe ver el historial de 10 vs 20
    ]
    out = build_h2h_features(rows, CONFIG)
    row2 = _by_team(out, 2)[10]
    assert row2.h2h_effective_sample == 0.0


def test_h2h_rate_shrinks_heavily_toward_league_level_with_typical_thin_sample():
    # 1 solo encuentro previo (muestra tipica de h2h) -- con min_sample=8,
    # el peso del propio historial debe ser chico (1/(1+8) ~ 11%).
    rows = [
        _row(1, 1, datetime(2018, 1, 1), 10, 20, 6, 0),  # 10 anoto 6 contra 20 (outlier)
        _row(2, 1, datetime(2018, 6, 1), 30, 40, 1, 1),  # relleno para dar nivel de liga ~1.0
        _row(3, 1, datetime(2020, 1, 1), 10, 20, 1, 1),  # revancha -- evaluar antes de este partido
    ]
    out = build_h2h_features(rows, CONFIG)
    row3 = _by_team(out, 3)[10]
    # sin shrinkage seria 6.0 -- con shrinkage fuerte debe quedar MUY por debajo
    assert row3.h2h_goals_for_rate < 3.0


def test_h2h_rolling_window_is_config_not_hardcoded():
    config = H2HConfig(half_life_days=1460.0, min_sample=8.0, rolling_windows=(2,))
    rows = [
        _row(1, 1, datetime(2018, 1, 1), 10, 20, 3, 0),
        _row(2, 1, datetime(2019, 1, 1), 10, 20, 1, 0),
        _row(3, 1, datetime(2020, 1, 1), 10, 20, 0, 0),
    ]
    out = build_h2h_features(rows, config)
    row3 = _by_team(out, 3)[10]
    assert set(row3.h2h_rolling.keys()) == {2}
    assert row3.h2h_rolling[2] == pytest.approx((3.0 + 1.0) / 2)


def test_league_id_present_explicitly():
    rows = [_row(1, 7, datetime(2020, 1, 1), 10, 20, 1, 0)]
    out = build_h2h_features(rows, CONFIG)
    assert all(r.league_id == 7 for r in out)


def test_opponent_team_id_is_exposed():
    rows = [_row(1, 1, datetime(2020, 1, 1), 10, 20, 2, 1)]
    out = build_h2h_features(rows, CONFIG)
    by_team = _by_team(out, 1)
    assert by_team[10].opponent_team_id == 20
    assert by_team[20].opponent_team_id == 10
