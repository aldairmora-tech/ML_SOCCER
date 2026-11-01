from pathlib import Path

from ingest.db import bulk_insert_rows, get_connection
from scripts.phase3_dedup_events_table import apply_dedup

EVENT_COLUMNS = ["event_id", "fixture_id", "type_id", "minute", "participant_id", "player_name"]


def test_apply_dedup_removes_exact_duplicate_keeping_lowest_event_id(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    bulk_insert_rows(
        conn, "events", EVENT_COLUMNS,
        [
            {"event_id": 5, "fixture_id": 409033, "type_id": 19, "minute": 67, "participant_id": 10, "player_name": "Dejan Lekic"},
            {"event_id": 9, "fixture_id": 409033, "type_id": 19, "minute": 67, "participant_id": 10, "player_name": "Dejan Lekic"},
        ],
    )
    before, after = apply_dedup(conn)
    assert before == 2
    assert after == 1
    remaining = conn.execute("SELECT event_id FROM events").fetchall()
    assert remaining == [(5,)]
    conn.close()


def test_apply_dedup_keeps_distinct_players_same_minute(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    bulk_insert_rows(
        conn, "events", EVENT_COLUMNS,
        [
            {"event_id": 1, "fixture_id": 1, "type_id": 19, "minute": 45, "participant_id": 10, "player_name": "Player A"},
            {"event_id": 2, "fixture_id": 1, "type_id": 19, "minute": 45, "participant_id": 10, "player_name": "Player B"},
        ],
    )
    before, after = apply_dedup(conn)
    assert before == after == 2
    conn.close()


def test_apply_dedup_keeps_rows_without_player_name(tmp_path: Path):
    # corners (type_id=126) nunca traen player_name -- no se tocan.
    conn = get_connection(tmp_path / "test.duckdb")
    bulk_insert_rows(
        conn, "events", EVENT_COLUMNS,
        [
            {"event_id": 1, "fixture_id": 1, "type_id": 126, "minute": 5, "participant_id": 528, "player_name": None},
            {"event_id": 2, "fixture_id": 1, "type_id": 126, "minute": 5, "participant_id": 528, "player_name": None},
        ],
    )
    before, after = apply_dedup(conn)
    assert before == after == 2
    conn.close()


def test_apply_dedup_applies_to_goal_events_not_just_cards(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    bulk_insert_rows(
        conn, "events", EVENT_COLUMNS,
        [
            {"event_id": 1, "fixture_id": 1, "type_id": 14, "minute": 90, "participant_id": 12832, "player_name": "Daniel Moreno"},
            {"event_id": 2, "fixture_id": 1, "type_id": 14, "minute": 90, "participant_id": 12832, "player_name": "Daniel Moreno"},
        ],
    )
    before, after = apply_dedup(conn)
    assert before == 2
    assert after == 1
    conn.close()


def test_apply_dedup_preserves_events_table_schema(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    bulk_insert_rows(
        conn, "events", EVENT_COLUMNS,
        [{"event_id": 1, "fixture_id": 1, "type_id": 14, "minute": 10, "participant_id": 5, "player_name": "A"}],
    )
    apply_dedup(conn)
    columns = [row[1] for row in conn.execute("PRAGMA table_info('events')").fetchall()]
    assert columns == EVENT_COLUMNS
    conn.close()
