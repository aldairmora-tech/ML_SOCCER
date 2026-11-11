from datetime import datetime

import duckdb

from scripts.ingest_live_odds import RELEVANT_MARKET_IDS, guardar_cuotas, solo_pre_partido

KICKOFF = datetime(2026, 11, 7, 20, 0)


def _db():
    conn = duckdb.connect(":memory:")
    conn.execute(
        "CREATE TABLE odds(odd_id BIGINT, fixture_id BIGINT, bookmaker_id BIGINT, market_id BIGINT, "
        "market_description VARCHAR, label VARCHAR, total VARCHAR, handicap VARCHAR, value DOUBLE, "
        "latest_bookmaker_update TIMESTAMP)"
    )
    return conn


def _row(market_id, value=1.9, odd_id=None, update="2026-11-07 18:00:00", fixture_id=1):
    return {"id": odd_id or market_id, "fixture_id": fixture_id, "bookmaker_id": 2, "market_id": market_id,
            "market_description": "x", "label": "Over", "total": "2.5", "value": value,
            "latest_bookmaker_update": update}


def _mercados(conn, fixture_id=1):
    return dict(conn.execute("SELECT market_id, max(value) FROM odds WHERE fixture_id = ? GROUP BY 1", [fixture_id]).fetchall())


def test_guarda_goles_y_ambos_marcan():
    assert {14, 80} <= set(RELEVANT_MARKET_IDS)


def test_solo_reemplaza_los_mercados_que_trae_la_api():
    conn = _db()
    guardar_cuotas(conn, 1, [_row(1), _row(80, 2.0)])
    guardar_cuotas(conn, 1, [_row(1, 1.5)])
    assert _mercados(conn) == {1: 1.5, 80: 2.0}


def test_sin_cuotas_no_borra_nada():
    conn = _db()
    guardar_cuotas(conn, 1, [_row(80)])
    assert guardar_cuotas(conn, 1, []) == 0
    assert _mercados(conn) == {80: 1.9}


def test_no_toca_otros_partidos():
    conn = _db()
    guardar_cuotas(conn, 2, [_row(1, fixture_id=2)])
    guardar_cuotas(conn, 1, [_row(1, 3.0)])
    assert _mercados(conn, 2) == {1: 1.9}


def test_solo_faltantes_no_toca_lo_que_ya_hay_y_no_duplica():
    conn = _db()
    guardar_cuotas(conn, 1, [_row(1, 1.5)])
    nuevas = [_row(1, 9.0), _row(80, 2.0)]
    assert guardar_cuotas(conn, 1, nuevas, solo_faltantes=True) == 1
    assert guardar_cuotas(conn, 1, nuevas, solo_faltantes=True) == 0
    assert _mercados(conn) == {1: 1.5, 80: 2.0}
    assert conn.execute("SELECT count(*) FROM odds").fetchone()[0] == 2


def test_recuperar_descarta_precios_en_o_despues_del_inicio_y_sin_fecha():
    rows = [_row(80, odd_id=1), _row(80, odd_id=2, update="2026-11-07 20:00:00"),
            _row(80, odd_id=3, update="2026-11-07 21:30:00"), _row(80, odd_id=4, update=None)]
    assert [r["id"] for r in solo_pre_partido(rows, KICKOFF)] == [1]
