from datetime import datetime
from pathlib import Path

from features.build_form_features import TeamStatMatchRow
from features.cards_target import CardsTargetRow
from features.team_match_stats import (
    build_cards_stat_rows,
    build_corners_stat_rows,
    build_fouls_stat_rows,
    build_possession_stat_rows,
    build_shots_on_target_stat_rows,
    build_shots_stat_rows,
)
from ingest.db import bulk_insert_rows, get_connection, upsert_rows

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


def _insert_fixture(conn, fixture_id, league_id=1, starting_at=datetime(2020, 1, 1), home_team_id=1, away_team_id=2, season_id=1):
    upsert_rows(
        conn, "fixtures", ["fixture_id"],
        [{
            "fixture_id": fixture_id, "league_id": league_id, "season_id": season_id, "starting_at": starting_at,
            "home_team_id": home_team_id, "away_team_id": away_team_id, "home_goals": 1, "away_goals": 1,
            "state_short_name": "FT", "referee_id": None, "venue_id": None, "aggregate_id": None,
            "is_second_leg": False, "neutral_venue": None, "has_odds": False,
        }],
    )


def _insert_stat(conn, fixture_id, type_id, home_value, home_source, away_value, away_source):
    bulk_insert_rows(
        conn, "fixture_statistics", STAT_COLUMNS,
        [
            {"fixture_id": fixture_id, "type_id": type_id, "location": "home", "value": home_value, "value_source": home_source},
            {"fixture_id": fixture_id, "type_id": type_id, "location": "away", "value": away_value, "value_source": away_source},
        ],
    )


def _by_fixture(rows: list[TeamStatMatchRow], fixture_id: int) -> TeamStatMatchRow:
    return next(r for r in rows if r.fixture_id == fixture_id)


def test_corners_explicit_values_are_used(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1)
    _insert_stat(conn, 1, 34, 6, "explicit", 4, "explicit")
    rows = build_corners_stat_rows(conn)
    conn.close()
    row = _by_fixture(rows, 1)
    assert row.home_value == 6.0
    assert row.away_value == 4.0
    assert row.league_id == 1


def test_corners_inferred_zero_is_rejected(tmp_path: Path):
    # Politica REVERTIDA (Fase 3, reports/15_sesgo_retrospectivo_forma.md):
    # `inferred_zero` es admisible en principio como FEATURE de entrada
    # (features/targets.is_valid_target_source), pero se confirmo con la
    # serie anual real que `resolve_coverage_row` (scripts/phase2_bulk_ingest.py)
    # cae a un promedio de liga calculado solo sobre las "ultimas 5
    # temporadas" medidas en Fase 1, y lo aplica a TODAS las temporadas
    # viejas sin medir -- etiquetando como inferred_zero (cobertura >=50%)
    # temporadas donde la cobertura real explicita era de apenas 1-2%.
    # Confirmado para corners/tarjetas/tiros/tiros-a-puerta/faltas: la
    # serie `explicit` es plana en todo el periodo, la serie
    # `explicit+inferred_zero` salta de ~0 a su nivel real recien hacia
    # 2016-2018 -- un bug de ingesta, no dato real. Se exige `explicit` a
    # secas, igual que posesion.
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1)
    _insert_stat(conn, 1, 34, 0, "inferred_zero", 3, "explicit")
    rows = build_corners_stat_rows(conn)
    conn.close()
    row = _by_fixture(rows, 1)
    assert row.home_value is None
    assert row.away_value == 3.0


def test_corners_missing_source_is_none_not_zero(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1)
    _insert_stat(conn, 1, 34, None, "missing", 3, "explicit")
    rows = build_corners_stat_rows(conn)
    conn.close()
    row = _by_fixture(rows, 1)
    assert row.home_value is None
    assert row.away_value == 3.0


def test_fixture_with_no_corners_rows_at_all_has_none_on_both_sides(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1)
    rows = build_corners_stat_rows(conn)
    conn.close()
    row = _by_fixture(rows, 1)
    assert row.home_value is None
    assert row.away_value is None


def test_cards_sums_yellow_and_red_per_side(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1)
    _insert_stat(conn, 1, 84, 3, "explicit", 2, "explicit")  # yellow
    _insert_stat(conn, 1, 83, 1, "explicit", 0, "explicit")  # red
    rows = build_cards_stat_rows(conn)
    conn.close()
    row = _by_fixture(rows, 1)
    assert row.home_value == 4.0  # 3 + 1
    assert row.away_value == 2.0  # 2 + 0


def test_cards_history_prefers_corrected_target_split_when_available(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1)
    _insert_stat(conn, 1, 84, 1, "explicit", 1, "explicit")
    _insert_stat(conn, 1, 83, 0, "explicit", 0, "explicit")
    target = CardsTargetRow(
        fixture_id=1, league_id=1, starting_at=datetime(2020, 1, 1),
        referee_canonical_id=None, cards_total=5, source="events", target_uncertain=False,
        home_team_id=1, away_team_id=2, home_cards=3, away_cards=2,
    )
    row = _by_fixture(build_cards_stat_rows(conn, [target]), 1)
    conn.close()
    assert (row.home_value, row.away_value) == (3.0, 2.0)


def test_cards_side_is_none_if_either_yellow_or_red_is_missing(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1)
    _insert_stat(conn, 1, 84, 3, "explicit", 2, "explicit")
    _insert_stat(conn, 1, 83, None, "missing", 0, "explicit")
    rows = build_cards_stat_rows(conn)
    conn.close()
    row = _by_fixture(rows, 1)
    assert row.home_value is None  # rojas del local faltan -> no se puede sumar con confianza
    assert row.away_value == 2.0


def test_shots_uses_type_42(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1)
    _insert_stat(conn, 1, 42, 10, "explicit", 8, "explicit")
    rows = build_shots_stat_rows(conn)
    conn.close()
    row = _by_fixture(rows, 1)
    assert row.home_value == 10.0
    assert row.away_value == 8.0


def test_shots_on_target_uses_type_86(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1)
    _insert_stat(conn, 1, 86, 5, "explicit", 3, "explicit")
    rows = build_shots_on_target_stat_rows(conn)
    conn.close()
    row = _by_fixture(rows, 1)
    assert row.home_value == 5.0
    assert row.away_value == 3.0


def test_possession_uses_type_45(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1)
    _insert_stat(conn, 1, 45, 55, "explicit", 45, "explicit")
    rows = build_possession_stat_rows(conn)
    conn.close()
    row = _by_fixture(rows, 1)
    assert row.home_value == 55.0
    assert row.away_value == 45.0


def test_possession_inferred_zero_is_rejected(tmp_path: Path):
    # Posesion tenia esta regla desde antes por un motivo propio (porcentaje
    # que debe sumar ~100 entre ambos lados; inferred_zero es SIEMPRE 0 por
    # construccion y no es complementario al otro lado -- 0% de posesion es
    # implausible). Las otras 5 variables (corners/tarjetas/tiros/tiros a
    # puerta/faltas) llegaron a la MISMA regla ('explicit' a secas) por un
    # motivo distinto y confirmado despues (ver test_corners_inferred_zero_is_rejected):
    # un bug de cobertura en la ingesta, no porque 0 sea implausible para
    # esos conteos.
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1)
    _insert_stat(conn, 1, 45, 0, "inferred_zero", 60, "explicit")
    rows = build_possession_stat_rows(conn)
    conn.close()
    row = _by_fixture(rows, 1)
    assert row.home_value is None
    assert row.away_value == 60.0


def test_fouls_uses_type_56(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1)
    _insert_stat(conn, 1, 56, 12, "explicit", 9, "explicit")
    rows = build_fouls_stat_rows(conn)
    conn.close()
    row = _by_fixture(rows, 1)
    assert row.home_value == 12.0
    assert row.away_value == 9.0


def test_season_id_and_starting_at_are_propagated(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1, season_id=555, starting_at=datetime(2021, 3, 4))
    _insert_stat(conn, 1, 34, 5, "explicit", 5, "explicit")
    rows = build_corners_stat_rows(conn)
    conn.close()
    row = _by_fixture(rows, 1)
    assert row.season_id == 555
    assert row.starting_at == datetime(2021, 3, 4)
