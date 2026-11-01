from scripts.phase2_bulk_ingest import extract_event_rows


def test_extract_event_rows_deduplicates_events_reemitted_by_the_api():
    # Regresion: la API de SportMonks puede traer el mismo evento dos veces
    # dentro del array `events` de un mismo fixture, con `id` distinto (ver
    # reports/12_validacion_tarjetas.md, Paso 3). Sin este dedup en el punto
    # de ingesta, cada refresh futuro reintroduce el duplicado en la tabla.
    fixture = {
        "id": 409033,
        "events": [
            {"id": 1, "type_id": 19, "minute": 67, "participant_id": 10, "player_name": "Dejan Lekic"},
            {"id": 2, "type_id": 19, "minute": 67, "participant_id": 10, "player_name": "Dejan Lekic"},
        ],
    }
    rows = extract_event_rows(fixture)
    assert len(rows) == 1
    assert rows[0]["event_id"] == 1


def test_extract_event_rows_keeps_distinct_events():
    fixture = {
        "id": 1,
        "events": [
            {"id": 1, "type_id": 19, "minute": 45, "participant_id": 10, "player_name": "Player A"},
            {"id": 2, "type_id": 14, "minute": 60, "participant_id": 11, "player_name": "Player B"},
        ],
    }
    rows = extract_event_rows(fixture)
    assert len(rows) == 2


def test_extract_event_rows_handles_missing_events_key():
    assert extract_event_rows({"id": 1}) == []
