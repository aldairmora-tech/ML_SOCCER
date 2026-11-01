from datetime import datetime
from pathlib import Path

from features.goals_target import build_goals_target
from ingest.db import get_connection, upsert_rows


def _insert_league(conn, league_id: int = 1):
    upsert_rows(conn, "leagues", ["league_id"], [{"league_id": league_id, "name": "L", "country": "C", "sub_type": "domestic"}])


def _insert_fixture(conn, fixture_id, league_id, starting_at, home_team_id=1, away_team_id=2, home_goals=1, away_goals=1, state="FT", season_id=None):
    upsert_rows(
        conn, "fixtures", ["fixture_id"],
        [{
            "fixture_id": fixture_id, "league_id": league_id, "season_id": season_id, "starting_at": starting_at,
            "home_team_id": home_team_id, "away_team_id": away_team_id, "home_goals": home_goals, "away_goals": away_goals,
            "state_short_name": state, "referee_id": None, "venue_id": None, "aggregate_id": None,
            "is_second_leg": False, "neutral_venue": None, "has_odds": False,
        }],
    )


def test_fixture_with_goals_is_included(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1, league_id=1, starting_at=datetime(2020, 1, 1), home_goals=2, away_goals=1, season_id=99)

    rows = build_goals_target(conn)
    conn.close()

    assert len(rows) == 1
    assert rows[0].fixture_id == 1
    assert rows[0].home_goals == 2
    assert rows[0].away_goals == 1
    assert rows[0].league_id == 1
    assert rows[0].home_team_id == 1
    assert rows[0].away_team_id == 2
    assert rows[0].season_id == 99


def test_fixture_without_goals_is_excluded(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1, league_id=1, starting_at=datetime(2020, 1, 1), home_goals=None, away_goals=None)

    rows = build_goals_target(conn)
    conn.close()

    assert rows == []


def test_fixture_with_only_one_side_missing_is_excluded(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1, league_id=1, starting_at=datetime(2020, 1, 1), home_goals=2, away_goals=None)

    rows = build_goals_target(conn)
    conn.close()

    assert rows == []


def test_extra_time_fixtures_are_included_using_the_already_corrected_regulation_score(tmp_path: Path):
    # fixtures.home_goals/away_goals ya fue corregido retroactivamente para
    # AET/FTP (scripts/phase3_fix_et_goals.py) -- goals_target no debe
    # excluir AET/FTP como si fuera corners/tarjetas: el mercado de goles SI
    # tiene un valor de 90' valido para esos partidos, ya en la columna.
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1, league_id=1, starting_at=datetime(2020, 1, 1), home_goals=2, away_goals=2, state="AET")

    rows = build_goals_target(conn)
    conn.close()

    assert len(rows) == 1
    assert rows[0].home_goals == 2
