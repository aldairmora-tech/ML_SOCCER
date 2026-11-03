from datetime import datetime
from pathlib import Path

import pytest

from features.build_market_features import build_market_features
from ingest.db import bulk_insert_rows, get_connection, upsert_rows

ODDS_COLUMNS = ["odd_id", "fixture_id", "bookmaker_id", "market_id", "market_description", "label", "total", "handicap", "value", "latest_bookmaker_update"]


def _insert_league(conn, league_id: int = 1):
    upsert_rows(conn, "leagues", ["league_id"], [{"league_id": league_id, "name": "L", "country": "C", "sub_type": "domestic"}])


def _insert_fixture(conn, fixture_id, league_id=1, home_team_id=1, away_team_id=2, starting_at=datetime(2020, 1, 1, 20, 0)):
    upsert_rows(
        conn, "fixtures", ["fixture_id"],
        [{
            "fixture_id": fixture_id, "league_id": league_id, "season_id": 1, "starting_at": starting_at,
            "home_team_id": home_team_id, "away_team_id": away_team_id, "home_goals": 1, "away_goals": 0,
            "state_short_name": "FT", "referee_id": None, "venue_id": None, "aggregate_id": None,
            "is_second_leg": False, "neutral_venue": None, "has_odds": True,
        }],
    )


def _insert_odd(conn, odd_id, fixture_id, bookmaker_id, label, value, updated_at=datetime(2020, 1, 1, 8, 0)):
    bulk_insert_rows(
        conn, "odds", ODDS_COLUMNS,
        [{
            "odd_id": odd_id, "fixture_id": fixture_id, "bookmaker_id": bookmaker_id, "market_id": 1,
            "market_description": "Fulltime Result", "label": label, "total": None, "handicap": None,
            "value": value, "latest_bookmaker_update": updated_at,
        }],
    )


def _by_fixture(rows, fixture_id):
    return next(r for r in rows if r.fixture_id == fixture_id)


def test_fixture_without_any_odds_row_is_excluded(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1)
    rows = build_market_features(conn)
    conn.close()
    assert rows == []


def test_basic_devig_from_one_bookmaker(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1)
    _insert_odd(conn, 1, 1, 10, "Home", 1.9)
    _insert_odd(conn, 2, 1, 10, "Draw", 3.5)
    _insert_odd(conn, 3, 1, 10, "Away", 4.2)
    rows = build_market_features(conn)
    conn.close()
    row = _by_fixture(rows, 1)
    assert row.home_odds == 1.9
    assert row.draw_odds == 3.5
    assert row.away_odds == 4.2
    assert row.home_prob_multiplicative + row.draw_prob_multiplicative + row.away_prob_multiplicative == pytest.approx(1.0)
    assert row.home_prob_multiplicative > row.draw_prob_multiplicative > row.away_prob_multiplicative


def test_labels_1x2_and_localized_are_normalized(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1)
    _insert_odd(conn, 1, 1, 10, "1", 1.9)
    _insert_odd(conn, 2, 1, 10, "X", 3.5)
    _insert_odd(conn, 3, 1, 10, "2", 4.2)
    rows = build_market_features(conn)
    conn.close()
    row = _by_fixture(rows, 1)
    assert row.home_odds == 1.9
    assert row.draw_odds == 3.5
    assert row.away_odds == 4.2


def test_odds_are_averaged_across_bookmakers(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1)
    _insert_odd(conn, 1, 1, 10, "Home", 1.8)
    _insert_odd(conn, 2, 1, 10, "Draw", 3.4)
    _insert_odd(conn, 3, 1, 10, "Away", 4.0)
    _insert_odd(conn, 4, 1, 11, "Home", 2.0)
    _insert_odd(conn, 5, 1, 11, "Draw", 3.6)
    _insert_odd(conn, 6, 1, 11, "Away", 4.4)
    rows = build_market_features(conn)
    conn.close()
    row = _by_fixture(rows, 1)
    assert row.home_odds == pytest.approx(1.9)
    assert row.draw_odds == pytest.approx(3.5)
    assert row.away_odds == pytest.approx(4.2)


def test_only_the_latest_update_per_bookmaker_and_label_is_used(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1)
    _insert_odd(conn, 1, 1, 10, "Home", 2.5, updated_at=datetime(2020, 1, 1, 8, 0))   # linea vieja (apertura)
    _insert_odd(conn, 2, 1, 10, "Home", 1.9, updated_at=datetime(2020, 1, 1, 18, 0))  # linea de cierre
    _insert_odd(conn, 3, 1, 10, "Draw", 3.5, updated_at=datetime(2020, 1, 1, 18, 0))
    _insert_odd(conn, 4, 1, 10, "Away", 4.2, updated_at=datetime(2020, 1, 1, 18, 0))
    rows = build_market_features(conn)
    conn.close()
    row = _by_fixture(rows, 1)
    assert row.home_odds == 1.9  # la linea de cierre, no la de apertura


def test_update_after_kickoff_is_ignored_in_favor_of_last_pre_kickoff_update(tmp_path: Path):
    # Hallazgo 2026-11-02: sin filtrar por starting_at, una actualizacion
    # in-play/post-cierre "gana" por ser la mas reciente y contamina la
    # feature de pre-partido con movimiento posterior al arranque.
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1, starting_at=datetime(2020, 1, 1, 20, 0))
    _insert_odd(conn, 1, 1, 10, "Home", 1.9, updated_at=datetime(2020, 1, 1, 18, 0))   # pre-cierre, valida
    _insert_odd(conn, 2, 1, 10, "Home", 1.1, updated_at=datetime(2020, 1, 1, 20, 30))  # in-play, debe ignorarse
    _insert_odd(conn, 3, 1, 10, "Draw", 3.5, updated_at=datetime(2020, 1, 1, 18, 0))
    _insert_odd(conn, 4, 1, 10, "Away", 4.2, updated_at=datetime(2020, 1, 1, 18, 0))
    rows = build_market_features(conn)
    conn.close()
    row = _by_fixture(rows, 1)
    assert row.home_odds == pytest.approx(1.9)


def test_fixture_with_only_post_kickoff_updates_is_excluded(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1, starting_at=datetime(2020, 1, 1, 20, 0))
    _insert_odd(conn, 1, 1, 10, "Home", 1.1, updated_at=datetime(2020, 1, 1, 20, 30))
    _insert_odd(conn, 2, 1, 10, "Draw", 3.5, updated_at=datetime(2020, 1, 1, 20, 30))
    _insert_odd(conn, 3, 1, 10, "Away", 4.2, updated_at=datetime(2020, 1, 1, 20, 30))
    rows = build_market_features(conn)
    conn.close()
    assert rows == []


def test_unrecognized_labels_are_ignored(tmp_path: Path):
    # ej. un bookmaker que etiqueta con el nombre del equipo en vez de Home/Away
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1)
    _insert_odd(conn, 1, 1, 10, "Home", 1.9)
    _insert_odd(conn, 2, 1, 10, "Draw", 3.5)
    _insert_odd(conn, 3, 1, 10, "Away", 4.2)
    _insert_odd(conn, 4, 1, 11, "Some Team FC", 2.0)  # etiqueta no reconocida, un solo lado -- se descarta ese bookmaker para el fixture
    rows = build_market_features(conn)
    conn.close()
    row = _by_fixture(rows, 1)
    assert row.home_odds == 1.9  # no contaminado por el bookmaker con etiqueta rara


def test_league_id_present_explicitly(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn, league_id=7)
    _insert_fixture(conn, 1, league_id=7)
    _insert_odd(conn, 1, 1, 10, "Home", 1.9)
    _insert_odd(conn, 2, 1, 10, "Draw", 3.5)
    _insert_odd(conn, 3, 1, 10, "Away", 4.2)
    rows = build_market_features(conn)
    conn.close()
    assert rows[0].league_id == 7


def test_n_bookmakers_matches_actual_count(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1)
    _insert_odd(conn, 1, 1, 10, "Home", 1.8)
    _insert_odd(conn, 2, 1, 10, "Draw", 3.4)
    _insert_odd(conn, 3, 1, 10, "Away", 4.0)
    _insert_odd(conn, 4, 1, 11, "Home", 2.0)
    _insert_odd(conn, 5, 1, 11, "Draw", 3.6)
    _insert_odd(conn, 6, 1, 11, "Away", 4.4)
    rows = build_market_features(conn)
    conn.close()
    row = _by_fixture(rows, 1)
    assert row.n_bookmakers == 2


def test_n_bookmakers_excludes_bookmaker_with_unrecognized_label(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1)
    _insert_odd(conn, 1, 1, 10, "Home", 1.9)
    _insert_odd(conn, 2, 1, 10, "Draw", 3.5)
    _insert_odd(conn, 3, 1, 10, "Away", 4.2)
    _insert_odd(conn, 4, 1, 11, "Some Team FC", 2.0)
    rows = build_market_features(conn)
    conn.close()
    row = _by_fixture(rows, 1)
    assert row.n_bookmakers == 1


def test_all_three_devig_methods_are_exposed(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1)
    _insert_odd(conn, 1, 1, 10, "Home", 1.9)
    _insert_odd(conn, 2, 1, 10, "Draw", 3.5)
    _insert_odd(conn, 3, 1, 10, "Away", 4.2)
    rows = build_market_features(conn)
    conn.close()
    row = rows[0]
    for method in ("multiplicative", "shin", "power"):
        total = getattr(row, f"home_prob_{method}") + getattr(row, f"draw_prob_{method}") + getattr(row, f"away_prob_{method}")
        assert total == pytest.approx(1.0, abs=1e-6)
