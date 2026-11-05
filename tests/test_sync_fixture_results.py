import duckdb
import pytest

import scripts.sync_fixture_results as sync

FIXTURE_ID = 100


def _api_data():
    return {
        "lineups": [
            {"id": 1, "team_id": 7, "player_id": 70, "player_name": "Titular", "formation_position": 3, "type_id": 11,
             "details": [{"type_id": 116, "data": {"value": 31}}, {"type_id": 119, "data": {"value": 90}}]},
            {"id": 2, "team_id": 7, "player_id": 71, "player_name": "Suplente", "formation_position": None, "type_id": 12, "details": []},
        ],
        "events": [
            {"id": 10, "type_id": 19, "minute": 30, "participant_id": 7, "player_name": "Titular"},
            {"id": 11, "type_id": 19, "minute": 30, "participant_id": 7, "player_name": "Titular"},  # la API re-emite con otro id
            {"id": 12, "type_id": 14, "minute": 40, "participant_id": 7, "player_name": "Otro"},
        ],
        "referees": [
            {"referee_id": 900, "type_id": 7, "referee": {"name": "Asistente", "country_id": 1}},
            {"referee_id": 901, "type_id": 6, "referee": {"name": "Principal", "country_id": 2}},
        ],
        "coaches": [{"id": 50, "name": "DT", "meta": {"participant_id": 7}}],
    }


@pytest.fixture()
def conn():
    c = duckdb.connect(":memory:")
    c.execute("CREATE TABLE fixtures (fixture_id BIGINT, referee_id BIGINT)")
    c.execute("CREATE TABLE referees (referee_id BIGINT, name VARCHAR, country_id BIGINT, canonical_referee_id BIGINT)")
    c.execute("CREATE TABLE lineups (lineup_id BIGINT, fixture_id BIGINT, team_id BIGINT, player_id BIGINT, player_name VARCHAR, formation_position INTEGER, type_id INTEGER, minutes_played INTEGER)")
    c.execute("CREATE TABLE events (event_id BIGINT, fixture_id BIGINT, type_id BIGINT, minute INTEGER, participant_id BIGINT, player_name VARCHAR)")
    c.execute("CREATE TABLE fixture_coaches (fixture_id BIGINT, team_id BIGINT, coach_id BIGINT, coach_name VARCHAR)")
    c.execute("INSERT INTO fixtures VALUES (?, NULL)", [FIXTURE_ID])
    return c


def test_parse_details_toma_minutos_dedup_y_arbitro_principal():
    d = sync.parse_details(_api_data(), FIXTURE_ID)
    assert d["lineups"][0] == (1, FIXTURE_ID, 7, 70, "Titular", 3, 11, 90)
    assert d["lineups"][1][-1] is None
    assert [e["event_id"] for e in d["events"]] == [10, 12]
    assert d["referee"]["referee_id"] == 901
    assert d["coaches"] == [(FIXTURE_ID, 7, 50, "DT")]


def test_parse_details_sin_datos_no_truena():
    assert sync.parse_details({}, FIXTURE_ID) == {"lineups": [], "events": [], "referee": None, "coaches": []}


def test_save_details_guarda_todo_y_es_repetible(conn):
    details = sync.parse_details(_api_data(), FIXTURE_ID)
    assert sync.save_details(conn, FIXTURE_ID, details) == {"lineups": 2, "events": 2, "referee": 1, "coaches": 1}
    assert sync.save_details(conn, FIXTURE_ID, details) == {"lineups": 0, "events": 0, "referee": 0, "coaches": 0}
    assert conn.execute("SELECT count(*) FROM lineups").fetchone()[0] == 2
    assert conn.execute("SELECT referee_id FROM fixtures").fetchone()[0] == 901
    assert conn.execute("SELECT name, canonical_referee_id FROM referees").fetchall() == [("Principal", 901)]


def test_save_details_no_pisa_lo_existente(conn):
    conn.execute("UPDATE fixtures SET referee_id = 555")
    conn.execute("INSERT INTO lineups (lineup_id, fixture_id) VALUES (99, ?)", [FIXTURE_ID])
    added = sync.save_details(conn, FIXTURE_ID, sync.parse_details(_api_data(), FIXTURE_ID))
    assert added["lineups"] == 0 and added["referee"] == 0
    assert conn.execute("SELECT referee_id FROM fixtures").fetchone()[0] == 555
    assert conn.execute("SELECT count(*) FROM lineups").fetchone()[0] == 1


def test_dry_run_no_escribe(conn):
    added = sync.save_details(conn, FIXTURE_ID, sync.parse_details(_api_data(), FIXTURE_ID), dry_run=True)
    assert added == {"lineups": 2, "events": 2, "referee": 1, "coaches": 1}
    assert conn.execute("SELECT count(*) FROM lineups").fetchone()[0] == 0
    assert conn.execute("SELECT referee_id FROM fixtures").fetchone()[0] is None


def test_fetch_result_pide_y_devuelve_los_detalles(monkeypatch):
    pedido = {}

    class Respuesta:
        def raise_for_status(self):
            pass

        def json(self):
            scores = [{"description": d, "score": {"participant": p, "goals": 1}} for d in ("1ST_HALF", "2ND_HALF") for p in ("home", "away")]
            return {"data": {**_api_data(), "state": {"short_name": "FT"}, "scores": scores, "statistics": []}}

    def fake_get(url, params, timeout):
        pedido.update(params)
        return Respuesta()

    monkeypatch.setattr(sync.httpx, "get", fake_get)

    class Settings:
        base_url = "https://x/"
        api_token = "t"

    result = sync.fetch_result(Settings, FIXTURE_ID)
    for fuente in ("lineups.details", "events", "referees", "coaches"):
        assert fuente in pedido["include"]
    assert len(result["details"]["lineups"]) == 2


def test_fetch_result_ignora_partido_en_juego(monkeypatch):
    scores = [{"description": d, "score": {"participant": p, "goals": 1}}
              for d in ("1ST_HALF", "2ND_HALF") for p in ("home", "away")]

    class _Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"data": {**_api_data(), "state": {"short_name": "INPLAY_2ND_HALF"}, "scores": scores, "statistics": []}}

    monkeypatch.setattr(sync.httpx, "get", lambda *a, **k: _Resp())
    settings = type("S", (), {"base_url": "http://x/", "api_token": "t"})()
    assert sync.fetch_result(settings, 1) is None
