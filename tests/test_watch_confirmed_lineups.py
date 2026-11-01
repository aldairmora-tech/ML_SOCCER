from datetime import datetime, timezone

from ingest.db import get_connection
from scripts.watch_confirmed_lineups import (
    is_official_lineup, save_if_changed, save_referee_if_changed, valid_starters,
)


def fixture(confirmed):
    rows = []
    for team_id in (10, 20):
        for n in range(11):
            rows.append({
                "id": team_id * 100 + n,
                "team_id": team_id,
                "player_id": team_id * 1000 + n,
                "player_name": f"Player {team_id}-{n}",
                "type_id": 11,
                "formation_position": n + 1,
            })
    return {
        "id": 123,
        "metadata": [{"type_id": 572, "values": {"confirmed": confirmed}}],
        "lineups": rows,
    }


def test_only_official_complete_xi_is_persisted(tmp_path):
    conn = get_connection(tmp_path / "test.duckdb")
    now = datetime(2026, 10, 19, 14, 30, tzinfo=timezone.utc)
    try:
        predicted = fixture(False)
        assert not is_official_lineup(predicted)
        assert valid_starters(predicted, 10, 20)
        assert not save_if_changed(conn, predicted, 123, 10, 20, now)
        assert conn.execute("SELECT count(*) FROM lineups").fetchone()[0] == 0

        confirmed = fixture(True)
        assert save_if_changed(conn, confirmed, 123, 10, 20, now)
        assert conn.execute("SELECT count(*) FROM lineups WHERE type_id=11").fetchone()[0] == 22
        assert conn.execute("SELECT count(*) FROM fixture_lineup_confirmations").fetchone()[0] == 1
        assert not save_if_changed(conn, confirmed, 123, 10, 20, now)

        confirmed["lineups"][0]["player_id"] = 999999
        assert save_if_changed(conn, confirmed, 123, 10, 20, now)
        assert conn.execute("SELECT count(*) FROM lineups WHERE type_id=11").fetchone()[0] == 22
    finally:
        conn.close()


def test_incomplete_official_xi_is_rejected():
    data = fixture(True)
    data["lineups"].pop()
    assert not valid_starters(data, 10, 20)
    data = fixture(True)
    data["lineups"][1]["player_id"] = data["lineups"][0]["player_id"]
    assert not valid_starters(data, 10, 20)


def test_official_xi_with_named_player_missing_id_is_preserved(tmp_path):
    data = fixture(True)
    data["lineups"][11]["player_id"] = None
    assert valid_starters(data, 10, 20)
    conn = get_connection(tmp_path / "test.duckdb")
    try:
        now = datetime(2026, 10, 22, 14, 30, tzinfo=timezone.utc)
        assert save_if_changed(conn, data, 123, 10, 20, now)
        assert conn.execute("SELECT count(*) FROM lineups WHERE fixture_id=123 AND type_id=11").fetchone()[0] == 22
        assert not save_if_changed(conn, data, 123, 10, 20, now)
    finally:
        conn.close()

    data["lineups"][11]["player_name"] = None
    assert not valid_starters(data, 10, 20)


def test_main_referee_updates_only_on_real_assignment_change(tmp_path):
    conn = get_connection(tmp_path / "test.duckdb")
    conn.execute("INSERT INTO fixtures (fixture_id) VALUES (123)")
    try:
        data = {"id": 123, "referees": [{"type_id": 6, "referee": {
            "id": 77, "name": "Árbitro A", "country_id": 1,
        }}]}
        assert save_referee_if_changed(conn, data, 123)
        assert conn.execute("SELECT referee_id FROM fixtures WHERE fixture_id=123").fetchone()[0] == 77
        assert not save_referee_if_changed(conn, data, 123)
        assert not save_referee_if_changed(conn, {"id": 123, "referees": []}, 123)
        assert conn.execute("SELECT referee_id FROM fixtures WHERE fixture_id=123").fetchone()[0] == 77
        data["referees"][0]["referee"] = {"id": 88, "name": "Árbitro B"}
        assert save_referee_if_changed(conn, data, 123)
        assert conn.execute("SELECT referee_id FROM fixtures WHERE fixture_id=123").fetchone()[0] == 88
        assert conn.execute("SELECT name FROM referees WHERE referee_id=88").fetchone()[0] == "Árbitro B"
    finally:
        conn.close()
