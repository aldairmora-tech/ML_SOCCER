from datetime import datetime
from pathlib import Path

from features.cards_target import build_cards_target
from ingest.db import bulk_insert_rows, get_connection, upsert_rows

EVENT_COLUMNS = ["event_id", "fixture_id", "type_id", "minute", "participant_id", "player_name"]
STAT_COLUMNS = ["fixture_id", "type_id", "location", "value", "value_source"]


def _insert_league(conn, league_id: int = 1):
    upsert_rows(conn, "leagues", ["league_id"], [{"league_id": league_id, "name": "L", "country": "C", "sub_type": "domestic"}])
    upsert_rows(conn, "types", ["type_id"], [
        {"type_id": 14, "name": "Goal", "developer_name": "GOAL", "model_type": "event"},
        {"type_id": 15, "name": "Own Goal", "developer_name": "OWNGOAL", "model_type": "event"},
        {"type_id": 16, "name": "Penalty", "developer_name": "PENALTY", "model_type": "event"},
        {"type_id": 19, "name": "Yellowcard", "developer_name": "YELLOWCARD", "model_type": "event"},
        {"type_id": 20, "name": "Redcard", "developer_name": "REDCARD", "model_type": "event"},
        {"type_id": 21, "name": "Yellow/Red card", "developer_name": "YELLOWREDCARD", "model_type": "event"},
        {"type_id": 83, "name": "Redcards", "developer_name": "REDCARDS", "model_type": "statistic"},
        {"type_id": 84, "name": "Yellowcards", "developer_name": "YELLOWCARDS", "model_type": "statistic"},
    ])


def _insert_fixture(conn, fixture_id, league_id, starting_at, home_goals=1, away_goals=1, state="FT", referee_id=None):
    upsert_rows(
        conn, "fixtures", ["fixture_id"],
        [{
            "fixture_id": fixture_id, "league_id": league_id, "season_id": None, "starting_at": starting_at,
            "home_team_id": 1, "away_team_id": 2, "home_goals": home_goals, "away_goals": away_goals,
            "state_short_name": state, "referee_id": referee_id, "venue_id": None, "aggregate_id": None,
            "is_second_leg": False, "neutral_venue": None, "has_odds": False,
        }],
    )


def _insert_aggregate_cards(conn, fixture_id, home_yellow, away_yellow, home_red, away_red, source="explicit"):
    bulk_insert_rows(
        conn, "fixture_statistics", STAT_COLUMNS,
        [
            {"fixture_id": fixture_id, "type_id": 84, "location": "home", "value": home_yellow, "value_source": source},
            {"fixture_id": fixture_id, "type_id": 84, "location": "away", "value": away_yellow, "value_source": source},
            {"fixture_id": fixture_id, "type_id": 83, "location": "home", "value": home_red, "value_source": source},
            {"fixture_id": fixture_id, "type_id": 83, "location": "away", "value": away_red, "value_source": source},
        ],
    )


def _insert_card_events(conn, fixture_id, event_id_start, minutes_and_names, participant_id=1):
    rows = [
        {"event_id": event_id_start + i, "fixture_id": fixture_id, "type_id": 19, "minute": minute, "participant_id": participant_id, "player_name": name}
        for i, (minute, name) in enumerate(minutes_and_names)
    ]
    bulk_insert_rows(conn, "events", EVENT_COLUMNS, rows)


def _insert_typed_card_events(conn, fixture_id, event_id_start, entries):
    rows = [
        {"event_id": event_id_start + i, "fixture_id": fixture_id, "type_id": type_id,
         "minute": minute, "participant_id": participant_id, "player_name": name}
        for i, (type_id, minute, name, participant_id) in enumerate(entries)
    ]
    bulk_insert_rows(conn, "events", EVENT_COLUMNS, rows)


def _insert_goal_events(conn, fixture_id, event_id_start, n_goals):
    rows = [
        {"event_id": event_id_start + i, "fixture_id": fixture_id, "type_id": 14, "minute": 10 + i, "participant_id": 1, "player_name": f"scorer{i}"}
        for i in range(n_goals)
    ]
    bulk_insert_rows(conn, "events", EVENT_COLUMNS, rows)


def test_fixture_with_only_aggregate_is_included_as_aggregate_source(tmp_path: Path):
    # `events` NO reliable aca (sin eventos cargados) -- ejercita el
    # fallback a agregado bajo la politica de fuente primaria = events
    # (Paso 7b, reports/12_validacion_tarjetas.md): si events no es
    # confiable para el partido, se usa agregado.
    # home_goals/away_goals != 0 a proposito: con marcador 0-0 y CERO
    # eventos cargados, events_reliable_for_fixture da True de forma
    # trivial (0 goles esperados == 0 eventos de gol encontrados), que no
    # es lo que este test quiere ejercitar (partido sin datos de events).
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1, league_id=1, starting_at=datetime(2020, 1, 1), home_goals=1, away_goals=1)
    _insert_aggregate_cards(conn, 1, home_yellow=2, away_yellow=1, home_red=0, away_red=0)

    rows = build_cards_target(conn)
    conn.close()

    assert len(rows) == 1
    assert rows[0].fixture_id == 1
    assert rows[0].cards_total == 3
    assert rows[0].source == "aggregate"
    assert rows[0].target_uncertain is False


def test_fixture_with_agreeing_events_and_aggregate_uses_events_as_primary_and_is_not_uncertain(tmp_path: Path):
    # Paso 7b: events es la fuente PRIMARIA cuando es confiable (medido:
    # solo 38.0% de los casos "events > agregado" involucran una segunda
    # amarilla -- el grueso es el agregado omitiendo tarjetas reales, no
    # doble conteo). Aca coinciden (1=1), asi que el valor final es el
    # mismo, pero la FUENTE registrada debe ser "events" (es la primaria,
    # no un empate arbitrario).
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1, league_id=1, starting_at=datetime(2020, 1, 1), home_goals=1, away_goals=0)
    _insert_aggregate_cards(conn, 1, home_yellow=1, away_yellow=0, home_red=0, away_red=0)
    _insert_goal_events(conn, 1, 100, n_goals=1)
    _insert_card_events(conn, 1, 200, [(30, "Player A")])  # 1 tarjeta, coincide con agregado (1)

    rows = build_cards_target(conn)
    conn.close()

    assert rows[0].cards_total == 1
    assert rows[0].source == "events"
    assert rows[0].target_uncertain is False


def test_fixture_with_disagreeing_events_and_aggregate_uses_events_as_primary_and_is_uncertain(tmp_path: Path):
    # Paso 7b: cuando discrepan, el target final es el valor de EVENTS (ya
    # no el agregado) -- pero target_uncertain sigue marcando que hubo
    # discrepancia, para el doble reporte de Fase 5.
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1, league_id=1, starting_at=datetime(2020, 1, 1), home_goals=1, away_goals=0)
    _insert_aggregate_cards(conn, 1, home_yellow=1, away_yellow=0, home_red=0, away_red=0)  # agregado = 1
    _insert_goal_events(conn, 1, 100, n_goals=1)
    _insert_card_events(conn, 1, 200, [(30, "Player A"), (60, "Player B")])  # events = 2, discrepa

    rows = build_cards_target(conn)
    conn.close()

    assert rows[0].cards_total == 2  # el target ahora es events, la fuente primaria
    assert rows[0].source == "events"
    assert rows[0].target_uncertain is True


def test_fixture_without_aggregate_but_events_reliable_excluded_when_league_season_not_measured(tmp_path: Path):
    # Sin overlap medible en esa liga-temporada (0 partidos con agregado
    # explicit) -- se excluye por defecto, conservador (Paso 4).
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1, league_id=1, starting_at=datetime(2020, 1, 1), home_goals=1, away_goals=0)
    _insert_goal_events(conn, 1, 100, n_goals=1)
    _insert_card_events(conn, 1, 200, [(30, "Player A")])

    rows = build_cards_target(conn)
    conn.close()

    assert rows == []


def test_fixture_without_aggregate_is_recovered_when_league_season_passes_agreement_threshold(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    fid = 1
    # 2 partidos de overlap (agregado + events) que coinciden EXACTO -> 100% acuerdo, n=2
    for i in range(2):
        _insert_fixture(conn, fid, league_id=1, starting_at=datetime(2020, 1, i + 1), home_goals=1, away_goals=0)
        _insert_aggregate_cards(conn, fid, home_yellow=1, away_yellow=0, home_red=0, away_red=0)
        _insert_goal_events(conn, fid, fid * 100, n_goals=1)
        _insert_card_events(conn, fid, fid * 100 + 50, [(30, "Player A")])
        fid += 1
    # partido nuevo, SOLO events, misma liga/temporada -> deberia recuperarse
    _insert_fixture(conn, fid, league_id=1, starting_at=datetime(2020, 1, 10), home_goals=2, away_goals=0)
    _insert_goal_events(conn, fid, fid * 100, n_goals=2)
    _insert_typed_card_events(conn, fid, fid * 100 + 50, [(19, 15, "Player Z", 1), (20, 70, "Player Y", 1)])

    rows = build_cards_target(conn, min_overlap_sample=2, agreement_threshold=0.90)
    conn.close()

    recovered = [r for r in rows if r.fixture_id == fid]
    assert len(recovered) == 1
    assert recovered[0].source == "events"
    assert recovered[0].cards_total == 2
    assert recovered[0].target_uncertain is False


def test_fixture_without_aggregate_is_excluded_when_league_season_fails_agreement_threshold(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    fid = 1
    # 2 partidos de overlap que DISCREPAN -> 0% acuerdo
    for i in range(2):
        _insert_fixture(conn, fid, league_id=1, starting_at=datetime(2020, 1, i + 1), home_goals=1, away_goals=0)
        _insert_aggregate_cards(conn, fid, home_yellow=1, away_yellow=0, home_red=0, away_red=0)  # agregado=1
        _insert_goal_events(conn, fid, fid * 100, n_goals=1)
        _insert_card_events(conn, fid, fid * 100 + 50, [(15, "Player Z"), (70, "Player Y")])  # events=2
        fid += 1
    _insert_fixture(conn, fid, league_id=1, starting_at=datetime(2020, 1, 10), home_goals=2, away_goals=0)
    _insert_goal_events(conn, fid, fid * 100, n_goals=2)
    _insert_card_events(conn, fid, fid * 100 + 50, [(15, "Player Z")])

    rows = build_cards_target(conn, min_overlap_sample=2, agreement_threshold=0.90)
    conn.close()

    assert [r for r in rows if r.fixture_id == fid] == []


def test_fixture_without_aggregate_recovers_when_aggregate_coverage_collapsed(tmp_path: Path):
    # Conserva el bypass aprobado cuando la cobertura de agregado cae bajo 50%.
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    fid = 1
    # Tres fixtures con agregado y candidatos events-only hacen colapsar cobertura.
    for i in range(3):
        _insert_fixture(conn, fid, league_id=1, starting_at=datetime(2025, 1, i + 1), home_goals=1, away_goals=0)
        _insert_aggregate_cards(conn, fid, home_yellow=1, away_yellow=0, home_red=0, away_red=0)
        _insert_goal_events(conn, fid, fid * 100, n_goals=1)
        _insert_card_events(conn, fid, fid * 100 + 50, [(15, "Player Z")])
        fid += 1
    for i in range(17):
        _insert_fixture(conn, fid, league_id=1, starting_at=datetime(2025, 1, i + 4), home_goals=1, away_goals=0)
        _insert_aggregate_cards(conn, fid, home_yellow=1, away_yellow=0, home_red=0, away_red=0)
        _insert_goal_events(conn, fid, fid * 100, n_goals=1)
        _insert_typed_card_events(conn, fid, fid * 100 + 50, [(19, 30, "Player A", 1), (20, 70, "Player R", 1)])
        fid += 1
    # Los 22 candidates son solo events, con la misma amarilla y una roja.
    recovered_ids = []
    for i in range(22):
        _insert_fixture(conn, fid, league_id=1, starting_at=datetime(2025, 2, i + 1), home_goals=1, away_goals=0)
        _insert_goal_events(conn, fid, fid * 100, n_goals=1)
        _insert_typed_card_events(conn, fid, fid * 100 + 50, [(19, 30, "Player A", 1), (20, 70, "Player R", 1)])
        recovered_ids.append(fid)
        fid += 1

    rows = build_cards_target(conn, min_overlap_sample=20, agreement_threshold=0.90)
    conn.close()

    recovered = {r.fixture_id: r for r in rows if r.fixture_id in recovered_ids}
    assert len(recovered) == 22
    for r in recovered.values():
        assert r.source == "events"
        assert r.cards_total == 2


def test_fixture_without_aggregate_still_excluded_when_league_season_has_few_fixtures_even_if_coverage_is_zero(tmp_path: Path):
    # El bypass por colapso de cobertura exige volumen minimo de partidos en
    # la liga-temporada (>= min_overlap_sample) antes de confiar en el juicio
    # agregado de esa temporada -- con muy pocos partidos se mantiene el
    # default conservador de Paso 4 (excluir sin overlap medible).
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1, league_id=1, starting_at=datetime(2025, 1, 1), home_goals=1, away_goals=0)
    _insert_goal_events(conn, 1, 100, n_goals=1)
    _insert_card_events(conn, 1, 200, [(30, "Player A")])

    rows = build_cards_target(conn, min_overlap_sample=20, agreement_threshold=0.90)
    conn.close()

    assert rows == []


def test_empty_00_events_feed_is_not_a_zero_target(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1, league_id=1, starting_at=datetime(2020, 1, 1), home_goals=0, away_goals=0)
    rows = build_cards_target(conn)
    conn.close()
    assert rows == []


def test_goal_only_feed_falls_back_to_aggregate_but_is_not_recovered_without_it(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1, league_id=1, starting_at=datetime(2020, 1, 1), home_goals=1, away_goals=0)
    _insert_aggregate_cards(conn, 1, home_yellow=1, away_yellow=0, home_red=0, away_red=0)
    _insert_goal_events(conn, 1, 100, n_goals=1)
    _insert_fixture(conn, 2, league_id=1, starting_at=datetime(2020, 1, 2), home_goals=1, away_goals=0)
    _insert_goal_events(conn, 2, 200, n_goals=1)
    rows = build_cards_target(conn)
    conn.close()
    assert [(r.fixture_id, r.source, r.cards_total) for r in rows] == [(1, "aggregate", 1)]


def test_extra_time_fixtures_excluded_even_with_explicit_aggregate(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1, league_id=1, starting_at=datetime(2020, 1, 1), state="AET")
    _insert_aggregate_cards(conn, 1, home_yellow=1, away_yellow=0, home_red=0, away_red=0)

    rows = build_cards_target(conn)
    conn.close()

    assert rows == []


def test_league_id_is_present_on_every_row(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn, league_id=42)
    _insert_fixture(conn, 1, league_id=42, starting_at=datetime(2020, 1, 1), home_goals=0, away_goals=0)
    _insert_aggregate_cards(conn, 1, home_yellow=1, away_yellow=0, home_red=0, away_red=0)

    rows = build_cards_target(conn)
    conn.close()

    assert rows[0].league_id == 42


def test_split_from_aggregate_source_uses_yellow_plus_red_per_side(tmp_path: Path):
    # home_goals/away_goals != 0 a proposito (mismo motivo que el resto del
    # archivo): evita el falso positivo trivial de events_reliable_for_fixture
    # con marcador 0-0 y cero eventos cargados.
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1, league_id=1, starting_at=datetime(2020, 1, 1), home_goals=1, away_goals=1)
    _insert_aggregate_cards(conn, 1, home_yellow=2, away_yellow=1, home_red=1, away_red=0)

    rows = build_cards_target(conn)
    conn.close()

    assert rows[0].source == "aggregate"
    assert rows[0].home_cards == 3  # 2 amarillas + 1 roja
    assert rows[0].away_cards == 1
    assert rows[0].home_cards + rows[0].away_cards == rows[0].cards_total


def test_split_from_events_source_uses_participant_id(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1, league_id=1, starting_at=datetime(2020, 1, 1), home_goals=1, away_goals=0)
    _insert_aggregate_cards(conn, 1, home_yellow=1, away_yellow=1, home_red=0, away_red=0)  # agregado=2, discrepa
    _insert_goal_events(conn, 1, 100, n_goals=1)
    # events = 3 (discrepa con agregado=2) -> primaria events, ganan estos numeros
    _insert_card_events(conn, 1, 200, [(30, "Home Player")], participant_id=1)
    _insert_card_events(conn, 1, 210, [(40, "Away Player A"), (50, "Away Player B")], participant_id=2)

    rows = build_cards_target(conn)
    conn.close()

    assert rows[0].source == "events"
    assert rows[0].cards_total == 3
    assert rows[0].home_cards == 1
    assert rows[0].away_cards == 2


def test_split_is_none_when_events_participant_id_does_not_match_either_team(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1, league_id=1, starting_at=datetime(2020, 1, 1), home_goals=1, away_goals=0)
    _insert_aggregate_cards(conn, 1, home_yellow=1, away_yellow=0, home_red=0, away_red=0)  # agregado=1, coincide
    _insert_goal_events(conn, 1, 100, n_goals=1)
    # participant_id=999 no es ni home_team_id(1) ni away_team_id(2)
    _insert_card_events(conn, 1, 200, [(30, "Mystery Player")], participant_id=999)

    rows = build_cards_target(conn)
    conn.close()

    assert len(rows) == 1
    assert rows[0].source == "events"
    assert rows[0].cards_total == 1
    assert rows[0].home_cards is None
    assert rows[0].away_cards is None


def test_explicit_yellows_missing_red_stat_recovers_events_without_season_gate(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1, league_id=1, starting_at=datetime(2024, 3, 1), home_goals=1, away_goals=0)
    bulk_insert_rows(conn, "fixture_statistics", STAT_COLUMNS, [
        {"fixture_id": 1, "type_id": 84, "location": "home", "value": 2, "value_source": "explicit"},
        {"fixture_id": 1, "type_id": 84, "location": "away", "value": 1, "value_source": "explicit"},
    ])
    _insert_goal_events(conn, 1, 100, n_goals=1)
    _insert_typed_card_events(conn, 1, 200, [
        (19, 30, "A", 1), (19, 40, "B", 2), (21, 70, "C", 1),
    ])
    rows = build_cards_target(conn)
    conn.close()
    assert [(r.fixture_id, r.source, r.cards_total, r.home_cards, r.away_cards) for r in rows] == [
        (1, "events", 4, 3, 1)
    ]


def test_missing_red_stat_does_not_rescue_without_explicit_yellows_or_non_goal_feed(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    for fid in (1, 2):
        _insert_fixture(conn, fid, league_id=1, starting_at=datetime(2024, 3, fid), home_goals=1, away_goals=0)
        _insert_goal_events(conn, fid, fid * 100, n_goals=1)
    _insert_card_events(conn, 1, 300, [(30, "A")])  # feed sano, amarillas no explícitas
    bulk_insert_rows(conn, "fixture_statistics", STAT_COLUMNS, [
        {"fixture_id": 2, "type_id": 84, "location": "home", "value": 1, "value_source": "explicit"},
        {"fixture_id": 2, "type_id": 84, "location": "away", "value": 0, "value_source": "explicit"},
    ])  # amarillas explícitas, feed goal-only
    rows = build_cards_target(conn)
    conn.close()
    assert rows == []
