from datetime import datetime, timedelta

import duckdb
import pytest

from features.goals_target import GoalsTargetRow
from models.baselines import TeamMeanPoisson, TeamMeanPoissonConfig
from scripts.uefa_goals_model import build_goals_predictor, goals_model_name

NOW = datetime(2026, 11, 5)
STRONG, WEAK, COLD_A, COLD_B, RIVAL = 1, 2, 3, 4, 5


def _row(fid, league, days_ago, home, away, hg, ag):
    return GoalsTargetRow(fixture_id=fid, league_id=league, starting_at=NOW - timedelta(days=days_ago),
                          home_team_id=home, away_team_id=away, home_goals=hg, away_goals=ag, season_id=1)


def _db(rows):
    c = duckdb.connect(":memory:")
    c.execute("""CREATE TABLE fixtures (fixture_id BIGINT, league_id BIGINT, starting_at TIMESTAMP, home_team_id BIGINT,
                 away_team_id BIGINT, home_goals INTEGER, away_goals INTEGER, state_short_name VARCHAR)""")
    for r in rows:
        c.execute("INSERT INTO fixtures VALUES (?,?,?,?,?,?,?,'FT')",
                  [r.fixture_id, r.league_id, r.starting_at, r.home_team_id, r.away_team_id, r.home_goals, r.away_goals])
    return c


def _history(league):
    """Fuerte y debil con mucha historia en la competicion; COLD_* con muy poca."""
    rows = [_row(i, league, 400 + i, STRONG if i % 2 else WEAK, RIVAL, 3 if i % 2 else 0, 1) for i in range(1, 41)]
    rows += [_row(100, league, 30, COLD_A, RIVAL, 4, 0), _row(101, league, 25, COLD_B, RIVAL, 0, 3)]
    return rows


def test_cada_competicion_usa_su_modelo():
    assert goals_model_name(2) == "team_poisson_540_8"
    assert goals_model_name(5) == "encoge"
    assert goals_model_name(2286) == "elo"
    assert goals_model_name(9) == "team_poisson_540_8"


def test_champions_sigue_igual_que_team_poisson():
    rows = _history(2)
    tp = TeamMeanPoisson(TeamMeanPoissonConfig(half_life_days=540.0, min_matches=8.0))
    for r in rows:
        tp.update(r)
    got = build_goals_predictor(_db(rows), 2, rows, NOW)(COLD_A, COLD_B)
    want = tp.predict(COLD_A, COLD_B, 2, NOW)
    assert (got.lambda_home, got.lambda_away) == (want.lambda_home, want.lambda_away)


def test_equipos_sin_historia_ya_no_dan_el_mismo_1x2():
    rows = _history(5)
    predict = build_goals_predictor(_db(rows), 5, rows, NOW)
    uno, otro = predict(COLD_A, COLD_B).lines, predict(COLD_B, COLD_A).lines
    assert uno.p_home_win > otro.p_home_win


@pytest.mark.parametrize("league", [5, 2286])
def test_un_equipo_sin_ningun_dato_da_prediccion_valida(league):
    rows = _history(league)
    pred = build_goals_predictor(_db(rows), league, rows, NOW)(COLD_A, 999)
    assert 0 < pred.lambda_home < 10 and 0 < pred.lambda_away < 10


def test_elo_usa_otras_competiciones():
    # Dos equipos sin partidos en Conference: solo la liga local los distingue.
    uefa = _history(2286)
    domestic = [_row(1000 + i, 9, 50 + i, 20, 21, 4, 0) for i in range(30)]
    rows = uefa + domestic
    pred = build_goals_predictor(_db(rows), 2286, uefa, NOW)(20, 21)
    assert pred.lambda_home > pred.lambda_away * 1.5


def test_no_mira_partidos_futuros():
    rows = _history(2286)
    base = build_goals_predictor(_db(rows), 2286, rows, NOW)(STRONG, WEAK)
    futuro = [_row(5000, 2286, -3, WEAK, STRONG, 9, 0)]
    # Resultado posterior a match_date en la base: no debe cambiar la prediccion.
    otro = build_goals_predictor(_db(rows + futuro), 2286, rows, NOW)(STRONG, WEAK)
    assert (base.lambda_home, base.lambda_away) == (otro.lambda_home, otro.lambda_away)


def test_goles_en_el_mismo_minuto_se_ordenan_siempre_igual():
    from features.build_trailing_reaction_features import compute_trailed_at_some_point

    c = duckdb.connect(":memory:")
    c.execute("CREATE TABLE fixtures (fixture_id BIGINT, league_id BIGINT, home_team_id BIGINT, away_team_id BIGINT)")
    c.execute("CREATE TABLE events (event_id BIGINT, fixture_id BIGINT, type_id BIGINT, minute INTEGER, participant_id BIGINT)")
    c.execute("INSERT INTO fixtures VALUES (1, 5, 10, 20)")
    # Insertados al reves: decide event_id, no el orden fisico de las filas.
    c.execute("INSERT INTO events VALUES (2, 1, 14, 30, 20), (1, 1, 14, 30, 10)")
    assert compute_trailed_at_some_point(c, 5) == {(1, 10): False, (1, 20): True}
