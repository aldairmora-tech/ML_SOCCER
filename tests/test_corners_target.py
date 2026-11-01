from datetime import datetime
from pathlib import Path

from features.corners_target import build_corners_target
from ingest.db import bulk_insert_rows, get_connection, upsert_rows

STAT_COLUMNS = ["fixture_id", "type_id", "location", "value", "value_source"]


def _insert_league(conn, league_id: int = 1):
    upsert_rows(conn, "leagues", ["league_id"], [{"league_id": league_id, "name": "L", "country": "C", "sub_type": "domestic"}])


def _insert_fixture(conn, fixture_id, league_id, starting_at, home_team_id=1, away_team_id=2, state="FT"):
    upsert_rows(
        conn, "fixtures", ["fixture_id"],
        [{
            "fixture_id": fixture_id, "league_id": league_id, "season_id": None, "starting_at": starting_at,
            "home_team_id": home_team_id, "away_team_id": away_team_id, "home_goals": 1, "away_goals": 1,
            "state_short_name": state, "referee_id": None, "venue_id": None, "aggregate_id": None,
            "is_second_leg": False, "neutral_venue": None, "has_odds": False,
        }],
    )


def _insert_corners(conn, fixture_id, home_value, away_value, source="explicit"):
    bulk_insert_rows(
        conn, "fixture_statistics", STAT_COLUMNS,
        [
            {"fixture_id": fixture_id, "type_id": 34, "location": "home", "value": home_value, "value_source": source},
            {"fixture_id": fixture_id, "type_id": 34, "location": "away", "value": away_value, "value_source": source},
        ],
    )


def test_fixture_with_explicit_corners_both_sides_is_included(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1, league_id=1, starting_at=datetime(2020, 1, 1), home_team_id=10, away_team_id=20)
    _insert_corners(conn, 1, home_value=6, away_value=4)

    rows = build_corners_target(conn)
    conn.close()

    assert len(rows) == 1
    r = rows[0]
    assert r.fixture_id == 1
    assert r.league_id == 1
    assert r.home_team_id == 10
    assert r.away_team_id == 20
    assert r.home_corners == 6
    assert r.away_corners == 4
    assert r.corners_total == 10


def test_fixture_missing_corners_data_is_excluded(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1, league_id=1, starting_at=datetime(2020, 1, 1))
    # sin filas de fixture_statistics para type_id=34

    rows = build_corners_target(conn)
    conn.close()

    assert rows == []


def test_fixture_with_inferred_zero_source_is_excluded(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1, league_id=1, starting_at=datetime(2020, 1, 1))
    _insert_corners(conn, 1, home_value=0, away_value=3, source="inferred_zero")

    rows = build_corners_target(conn)
    conn.close()

    assert rows == []


def test_fixture_with_mixed_source_is_excluded(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1, league_id=1, starting_at=datetime(2020, 1, 1))
    bulk_insert_rows(
        conn, "fixture_statistics", STAT_COLUMNS,
        [
            {"fixture_id": 1, "type_id": 34, "location": "home", "value": 5, "value_source": "explicit"},
            {"fixture_id": 1, "type_id": 34, "location": "away", "value": 3, "value_source": "inferred_zero"},
        ],
    )

    rows = build_corners_target(conn)
    conn.close()

    assert rows == []


def test_extra_time_fixture_is_excluded_even_with_explicit_corners(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1, league_id=1, starting_at=datetime(2020, 1, 1), state="AET")
    _insert_corners(conn, 1, home_value=6, away_value=4)

    rows = build_corners_target(conn)
    conn.close()

    assert rows == []


def test_multiple_fixtures_are_all_returned(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1, league_id=1, starting_at=datetime(2020, 1, 1))
    _insert_corners(conn, 1, home_value=6, away_value=4)
    _insert_fixture(conn, 2, league_id=1, starting_at=datetime(2020, 1, 2))
    _insert_corners(conn, 2, home_value=3, away_value=5)

    rows = build_corners_target(conn)
    conn.close()

    assert {r.fixture_id for r in rows} == {1, 2}
