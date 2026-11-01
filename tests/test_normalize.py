from ingest.normalize import StatValueSource, deduplicate_event_rows, normalize_stat_value


def test_explicit_value_is_kept_as_is():
    result = normalize_stat_value(raw_value=3, coverage_pct=10.0)
    assert result.value == 3
    assert result.source == StatValueSource.EXPLICIT


def test_explicit_zero_is_still_explicit_not_inferred():
    result = normalize_stat_value(raw_value=0, coverage_pct=5.0)
    assert result.value == 0
    assert result.source == StatValueSource.EXPLICIT


def test_missing_value_with_high_coverage_is_inferred_zero():
    result = normalize_stat_value(raw_value=None, coverage_pct=95.0)
    assert result.value == 0
    assert result.source == StatValueSource.INFERRED_ZERO


def test_missing_value_with_low_coverage_is_missing():
    result = normalize_stat_value(raw_value=None, coverage_pct=10.0)
    assert result.value is None
    assert result.source == StatValueSource.MISSING


def test_missing_value_with_unknown_coverage_is_missing():
    result = normalize_stat_value(raw_value=None, coverage_pct=None)
    assert result.value is None
    assert result.source == StatValueSource.MISSING


def test_threshold_boundary_is_inclusive():
    result = normalize_stat_value(raw_value=None, coverage_pct=50.0, threshold=50.0)
    assert result.source == StatValueSource.INFERRED_ZERO


def test_deduplicate_event_rows_drops_exact_duplicate_with_different_event_id():
    # Fixture real 409033: la amarilla de Dejan Lekic al 67' llega dos veces
    # en el feed de la API con event_id distinto (reports/12_validacion_tarjetas.md, Paso 3).
    rows = [
        {"event_id": 1, "fixture_id": 409033, "type_id": 19, "minute": 67, "participant_id": 10, "player_name": "Dejan Lekic"},
        {"event_id": 2, "fixture_id": 409033, "type_id": 19, "minute": 67, "participant_id": 10, "player_name": "Dejan Lekic"},
    ]
    result = deduplicate_event_rows(rows)
    assert len(result) == 1
    assert result[0]["event_id"] == 1


def test_deduplicate_event_rows_keeps_two_different_players_same_minute():
    rows = [
        {"event_id": 1, "fixture_id": 1, "type_id": 19, "minute": 45, "participant_id": 10, "player_name": "Player A"},
        {"event_id": 2, "fixture_id": 1, "type_id": 19, "minute": 45, "participant_id": 10, "player_name": "Player B"},
    ]
    result = deduplicate_event_rows(rows)
    assert len(result) == 2


def test_deduplicate_event_rows_keeps_rows_without_player_name():
    # Sin player_name (ej. corners) no se puede distinguir duplicado real de
    # dos eventos legitimos -- default conservador, no borra nada.
    rows = [
        {"event_id": 1, "fixture_id": 1, "type_id": 126, "minute": 5, "participant_id": 528, "player_name": None},
        {"event_id": 2, "fixture_id": 1, "type_id": 126, "minute": 5, "participant_id": 528, "player_name": None},
    ]
    result = deduplicate_event_rows(rows)
    assert len(result) == 2


def test_deduplicate_event_rows_applies_to_any_event_type_not_just_cards():
    # El hallazgo del Paso 3 se escopeo a type_id IN (19,20,21) -- pero el
    # bug es de la tabla entera (verificado: tambien pasa con goles, type_id=14).
    rows = [
        {"event_id": 1, "fixture_id": 1, "type_id": 14, "minute": 90, "participant_id": 12832, "player_name": "Daniel Moreno"},
        {"event_id": 2, "fixture_id": 1, "type_id": 14, "minute": 90, "participant_id": 12832, "player_name": "Daniel Moreno"},
    ]
    result = deduplicate_event_rows(rows)
    assert len(result) == 1


def test_deduplicate_event_rows_does_not_cross_fixture_boundaries():
    rows = [
        {"event_id": 1, "fixture_id": 1, "type_id": 19, "minute": 10, "participant_id": 5, "player_name": "A"},
        {"event_id": 2, "fixture_id": 2, "type_id": 19, "minute": 10, "participant_id": 5, "player_name": "A"},
    ]
    result = deduplicate_event_rows(rows)
    assert len(result) == 2
