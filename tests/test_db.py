from pathlib import Path

from ingest.db import bulk_insert_rows, delete_by_column_values, get_connection, upsert_rows


def test_get_connection_creates_all_tables(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    tables = {row[0] for row in conn.execute("SHOW TABLES").fetchall()}
    expected = {
        "leagues", "seasons", "teams", "venues", "referees",
        "fixtures", "fixture_statistics", "events", "lineups", "odds", "types",
    }
    assert expected <= tables
    conn.close()


def test_has_verified_odds_view_reflects_real_odds_rows_not_the_api_flag(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    upsert_rows(
        conn, "fixtures", ["fixture_id"],
        [
            {
                "fixture_id": 1, "league_id": None, "season_id": None, "starting_at": None,
                "home_team_id": None, "away_team_id": None, "home_goals": None, "away_goals": None,
                "state_short_name": None, "referee_id": None, "venue_id": None, "aggregate_id": None,
                "is_second_leg": False, "neutral_venue": None, "has_odds": True,  # miente: no tiene filas reales
            },
            {
                "fixture_id": 2, "league_id": None, "season_id": None, "starting_at": None,
                "home_team_id": None, "away_team_id": None, "home_goals": None, "away_goals": None,
                "state_short_name": None, "referee_id": None, "venue_id": None, "aggregate_id": None,
                "is_second_leg": False, "neutral_venue": None, "has_odds": False,
            },
        ],
    )
    bulk_insert_rows(
        conn, "odds",
        ["odd_id", "fixture_id", "bookmaker_id", "market_id", "market_description", "label", "total", "handicap", "value", "latest_bookmaker_update"],
        [{"odd_id": 1, "fixture_id": 2, "bookmaker_id": 1, "market_id": 1, "market_description": "1X2", "label": "Home", "total": None, "handicap": None, "value": 1.5, "latest_bookmaker_update": None}],
    )

    rows = conn.execute("SELECT fixture_id, has_odds, has_verified_odds FROM fixtures_with_verified_odds ORDER BY fixture_id").fetchall()
    conn.close()

    assert rows[0] == (1, True, False)  # has_odds miente -- sin filas reales
    assert rows[1] == (2, False, True)  # has_odds miente al reves -- si tiene filas reales


def test_upsert_rows_inserts_new_rows(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    upsert_rows(
        conn, "leagues", ["league_id"],
        [{"league_id": 8, "name": "Premier League", "country": "England", "sub_type": "domestic"}],
    )
    result = conn.execute("SELECT name FROM leagues WHERE league_id = 8").fetchone()
    assert result[0] == "Premier League"
    conn.close()


def test_upsert_rows_replaces_existing_row_by_key(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    upsert_rows(
        conn, "leagues", ["league_id"],
        [{"league_id": 8, "name": "Old Name", "country": "England", "sub_type": "domestic"}],
    )
    upsert_rows(
        conn, "leagues", ["league_id"],
        [{"league_id": 8, "name": "New Name", "country": "England", "sub_type": "domestic"}],
    )
    rows = conn.execute("SELECT name FROM leagues WHERE league_id = 8").fetchall()
    assert len(rows) == 1
    assert rows[0][0] == "New Name"
    conn.close()


def test_upsert_rows_does_nothing_for_empty_list(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    upsert_rows(conn, "leagues", ["league_id"], [])
    conn.close()


def test_bulk_insert_rows_inserts_all_rows(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    rows = [
        {"event_id": 1, "fixture_id": 100, "type_id": 14, "minute": 10, "participant_id": 5, "player_name": "A"},
        {"event_id": 2, "fixture_id": 100, "type_id": 14, "minute": 55, "participant_id": 6, "player_name": "B"},
    ]
    bulk_insert_rows(conn, "events", ["event_id", "fixture_id", "type_id", "minute", "participant_id", "player_name"], rows)
    count = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    assert count == 2
    conn.close()


def test_bulk_insert_rows_handles_mixed_none_and_string_in_same_column(tmp_path: Path):
    # Regresion: un DataFrame de polars registrado rompia con ComputeError
    # cuando una columna string mezclaba None y "" (o strings no vacios) en
    # el mismo lote -- paso en produccion con total/handicap de odds.
    conn = get_connection(tmp_path / "test.duckdb")
    columns = [
        "odd_id", "fixture_id", "bookmaker_id", "market_id", "market_description",
        "label", "total", "handicap", "value", "latest_bookmaker_update",
    ]
    rows = [
        {"odd_id": 1, "fixture_id": 100, "bookmaker_id": 2, "market_id": 1, "market_description": "1X2",
         "label": "Home", "total": None, "handicap": "", "value": 1.5, "latest_bookmaker_update": None},
        {"odd_id": 2, "fixture_id": 100, "bookmaker_id": 2, "market_id": 12, "market_description": "Over/Under",
         "label": "Over", "total": "2.5", "handicap": None, "value": 1.9, "latest_bookmaker_update": None},
        {"odd_id": 3, "fixture_id": 100, "bookmaker_id": 2, "market_id": 12, "market_description": "Over/Under",
         "label": "Under", "total": "", "handicap": None, "value": 1.95, "latest_bookmaker_update": None},
    ]
    bulk_insert_rows(conn, "odds", columns, rows)
    count = conn.execute("SELECT COUNT(*) FROM odds").fetchone()[0]
    assert count == 3
    conn.close()


def test_bulk_insert_rows_handles_missing_optional_columns_as_null(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    rows = [{"event_id": 1, "fixture_id": 100, "type_id": 14}]
    bulk_insert_rows(conn, "events", ["event_id", "fixture_id", "type_id", "minute", "participant_id", "player_name"], rows)
    row = conn.execute("SELECT minute, player_name FROM events WHERE event_id = 1").fetchone()
    assert row == (None, None)
    conn.close()


def test_bulk_insert_rows_does_nothing_for_empty_list(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    bulk_insert_rows(conn, "events", ["event_id"], [])
    count = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    assert count == 0
    conn.close()


def test_delete_by_column_values_removes_matching_rows(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    rows = [
        {"event_id": 1, "fixture_id": 100, "type_id": 14, "minute": 10, "participant_id": 5, "player_name": "A"},
        {"event_id": 2, "fixture_id": 200, "type_id": 14, "minute": 20, "participant_id": 6, "player_name": "B"},
    ]
    bulk_insert_rows(conn, "events", ["event_id", "fixture_id", "type_id", "minute", "participant_id", "player_name"], rows)
    delete_by_column_values(conn, "events", "fixture_id", [100])
    remaining = conn.execute("SELECT fixture_id FROM events").fetchall()
    assert remaining == [(200,)]
    conn.close()


def test_delete_by_column_values_does_nothing_for_empty_list(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    delete_by_column_values(conn, "events", "fixture_id", [])
    conn.close()


def test_delete_then_bulk_insert_makes_batch_reprocessing_idempotent(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    columns = ["event_id", "fixture_id", "type_id", "minute", "participant_id", "player_name"]
    rows = [{"event_id": 1, "fixture_id": 100, "type_id": 14, "minute": 10, "participant_id": 5, "player_name": "A"}]
    bulk_insert_rows(conn, "events", columns, rows)
    # reprocesar el mismo fixture (como pasaria al retomar tras un corte)
    delete_by_column_values(conn, "events", "fixture_id", [100])
    bulk_insert_rows(conn, "events", columns, rows)
    count = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    assert count == 1
    conn.close()
