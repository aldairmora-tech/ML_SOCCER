from datetime import datetime
from pathlib import Path

import pytest

from features.count_market import build_over_under_market_lines
from ingest.db import bulk_insert_rows, get_connection, upsert_rows

ODDS_COLUMNS = [
    "odd_id", "fixture_id", "bookmaker_id", "market_id", "market_description",
    "label", "total", "handicap", "value", "latest_bookmaker_update",
]


def _insert_league(conn, league_id: int = 1):
    upsert_rows(conn, "leagues", ["league_id"], [{"league_id": league_id, "name": "L", "country": "C", "sub_type": "domestic"}])


def _insert_fixture(conn, fixture_id, league_id, starting_at, has_odds=True):
    upsert_rows(
        conn, "fixtures", ["fixture_id"],
        [{
            "fixture_id": fixture_id, "league_id": league_id, "season_id": None, "starting_at": starting_at,
            "home_team_id": 1, "away_team_id": 2, "home_goals": 1, "away_goals": 1,
            "state_short_name": "FT", "referee_id": None, "venue_id": None, "aggregate_id": None,
            "is_second_leg": False, "neutral_venue": None, "has_odds": has_odds,
        }],
    )


def _insert_odds(conn, rows):
    full_rows = []
    for i, r in enumerate(rows):
        full_rows.append({
            "odd_id": r.get("odd_id", 1000 + i),
            "fixture_id": r["fixture_id"], "bookmaker_id": r["bookmaker_id"],
            "market_id": r["market_id"], "market_description": r["market_description"],
            "label": r["label"], "total": r.get("total"), "handicap": r.get("handicap"),
            "value": r["value"], "latest_bookmaker_update": r["latest_bookmaker_update"],
        })
    bulk_insert_rows(conn, "odds", ODDS_COLUMNS, full_rows)


def test_devigs_over_under_line_and_averages_across_bookmakers(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1, league_id=1, starting_at=datetime(2020, 1, 1))
    _insert_odds(conn, [
        {"fixture_id": 1, "bookmaker_id": 2, "market_id": 67, "market_description": "Corners Over Under",
         "label": "Over", "total": "9.5", "value": 1.90, "latest_bookmaker_update": datetime(2020, 1, 1, 11, 0)},
        {"fixture_id": 1, "bookmaker_id": 2, "market_id": 67, "market_description": "Corners Over Under",
         "label": "Under", "total": "9.5", "value": 1.90, "latest_bookmaker_update": datetime(2020, 1, 1, 11, 0)},
        {"fixture_id": 1, "bookmaker_id": 3, "market_id": 67, "market_description": "Corners Over Under",
         "label": "Over", "total": "9.5", "value": 2.00, "latest_bookmaker_update": datetime(2020, 1, 1, 11, 0)},
        {"fixture_id": 1, "bookmaker_id": 3, "market_id": 67, "market_description": "Corners Over Under",
         "label": "Under", "total": "9.5", "value": 1.80, "latest_bookmaker_update": datetime(2020, 1, 1, 11, 0)},
    ])

    rows = build_over_under_market_lines(conn, market_id=67, market_description="Corners Over Under", standard_lines=[9.5])
    conn.close()

    assert len(rows) == 1
    r = rows[0]
    assert r.fixture_id == 1
    assert r.league_id == 1
    assert r.line == 9.5
    # bookmaker 2 (simetrico): p_over=0.5. bookmaker 3: raw over=0.5, raw
    # under=0.5556, normalizado over=0.5/(0.5+0.5556)=0.4737
    assert 0.48 < r.p_over < 0.49


def test_uses_closing_line_not_earlier_update(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1, league_id=1, starting_at=datetime(2020, 1, 1))
    _insert_odds(conn, [
        {"fixture_id": 1, "bookmaker_id": 2, "market_id": 67, "market_description": "Corners Over Under",
         "label": "Over", "total": "9.5", "value": 5.00, "latest_bookmaker_update": datetime(2020, 1, 1, 8, 0)},  # vieja
        {"fixture_id": 1, "bookmaker_id": 2, "market_id": 67, "market_description": "Corners Over Under",
         "label": "Under", "total": "9.5", "value": 1.10, "latest_bookmaker_update": datetime(2020, 1, 1, 8, 0)},  # vieja
        {"fixture_id": 1, "bookmaker_id": 2, "market_id": 67, "market_description": "Corners Over Under",
         "label": "Over", "total": "9.5", "value": 2.00, "latest_bookmaker_update": datetime(2020, 1, 1, 11, 0)},  # cierre
        {"fixture_id": 1, "bookmaker_id": 2, "market_id": 67, "market_description": "Corners Over Under",
         "label": "Under", "total": "9.5", "value": 2.00, "latest_bookmaker_update": datetime(2020, 1, 1, 11, 0)},  # cierre
    ])

    rows = build_over_under_market_lines(conn, market_id=67, market_description="Corners Over Under", standard_lines=[9.5])
    conn.close()

    assert rows[0].p_over == pytest.approx(0.5, abs=1e-9)


def test_only_returns_requested_standard_lines(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1, league_id=1, starting_at=datetime(2020, 1, 1))
    _insert_odds(conn, [
        {"fixture_id": 1, "bookmaker_id": 2, "market_id": 67, "market_description": "Corners Over Under",
         "label": "Over", "total": "9.5", "value": 2.00, "latest_bookmaker_update": datetime(2020, 1, 1, 11, 0)},
        {"fixture_id": 1, "bookmaker_id": 2, "market_id": 67, "market_description": "Corners Over Under",
         "label": "Under", "total": "9.5", "value": 2.00, "latest_bookmaker_update": datetime(2020, 1, 1, 11, 0)},
        {"fixture_id": 1, "bookmaker_id": 2, "market_id": 67, "market_description": "Corners Over Under",
         "label": "Over", "total": "4.75", "value": 1.50, "latest_bookmaker_update": datetime(2020, 1, 1, 11, 0)},
        {"fixture_id": 1, "bookmaker_id": 2, "market_id": 67, "market_description": "Corners Over Under",
         "label": "Under", "total": "4.75", "value": 2.50, "latest_bookmaker_update": datetime(2020, 1, 1, 11, 0)},
    ])

    rows = build_over_under_market_lines(conn, market_id=67, market_description="Corners Over Under", standard_lines=[9.5])
    conn.close()

    assert {r.line for r in rows} == {9.5}


def test_ignores_fixtures_without_verified_odds(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1, league_id=1, starting_at=datetime(2020, 1, 1), has_odds=False)
    # sin filas en odds -- fixtures_with_verified_odds requiere presencia real

    rows = build_over_under_market_lines(conn, market_id=67, market_description="Corners Over Under", standard_lines=[9.5])
    conn.close()

    assert rows == []


def test_bookmaker_only_giving_one_side_is_excluded(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1, league_id=1, starting_at=datetime(2020, 1, 1))
    _insert_odds(conn, [
        {"fixture_id": 1, "bookmaker_id": 2, "market_id": 67, "market_description": "Corners Over Under",
         "label": "Over", "total": "9.5", "value": 2.00, "latest_bookmaker_update": datetime(2020, 1, 1, 11, 0)},
        # sin Under para bookmaker 2
    ])

    rows = build_over_under_market_lines(conn, market_id=67, market_description="Corners Over Under", standard_lines=[9.5])
    conn.close()

    assert rows == []


def test_n_bookmakers_matches_actual_count(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1, league_id=1, starting_at=datetime(2020, 1, 1))
    _insert_odds(conn, [
        {"fixture_id": 1, "bookmaker_id": 2, "market_id": 67, "market_description": "Corners Over Under",
         "label": "Over", "total": "9.5", "value": 1.90, "latest_bookmaker_update": datetime(2020, 1, 1, 11, 0)},
        {"fixture_id": 1, "bookmaker_id": 2, "market_id": 67, "market_description": "Corners Over Under",
         "label": "Under", "total": "9.5", "value": 1.90, "latest_bookmaker_update": datetime(2020, 1, 1, 11, 0)},
        {"fixture_id": 1, "bookmaker_id": 3, "market_id": 67, "market_description": "Corners Over Under",
         "label": "Over", "total": "9.5", "value": 2.00, "latest_bookmaker_update": datetime(2020, 1, 1, 11, 0)},
        {"fixture_id": 1, "bookmaker_id": 3, "market_id": 67, "market_description": "Corners Over Under",
         "label": "Under", "total": "9.5", "value": 1.80, "latest_bookmaker_update": datetime(2020, 1, 1, 11, 0)},
    ])

    rows = build_over_under_market_lines(conn, market_id=67, market_description="Corners Over Under", standard_lines=[9.5])
    conn.close()

    assert rows[0].n_bookmakers == 2


def test_relaxed_false_requires_market_description(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    with pytest.raises(ValueError):
        build_over_under_market_lines(conn, market_id=67, standard_lines=[9.5])
    conn.close()


def test_relaxed_false_ignores_other_market_description(tmp_path: Path):
    """Comportamiento historico preservado por default: un bookmaker que
    cotiza el MISMO market_id con otra descripcion (`'Corners'` en vez de
    `'Corners Over Under'`, verificado contra la base real -- reports/28/29)
    queda AFUERA del promedio salvo que se pida relaxed=True."""
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1, league_id=1, starting_at=datetime(2020, 1, 1))
    _insert_odds(conn, [
        {"fixture_id": 1, "bookmaker_id": 2, "market_id": 67, "market_description": "Corners Over Under",
         "label": "Over", "total": "9.5", "value": 2.00, "latest_bookmaker_update": datetime(2020, 1, 1, 11, 0)},
        {"fixture_id": 1, "bookmaker_id": 2, "market_id": 67, "market_description": "Corners Over Under",
         "label": "Under", "total": "9.5", "value": 2.00, "latest_bookmaker_update": datetime(2020, 1, 1, 11, 0)},
        {"fixture_id": 1, "bookmaker_id": 5, "market_id": 67, "market_description": "Corners",
         "label": "Over", "total": "9.5", "value": 1.95, "latest_bookmaker_update": datetime(2020, 1, 1, 11, 0)},
        {"fixture_id": 1, "bookmaker_id": 5, "market_id": 67, "market_description": "Corners",
         "label": "Under", "total": "9.5", "value": 1.95, "latest_bookmaker_update": datetime(2020, 1, 1, 11, 0)},
    ])

    rows = build_over_under_market_lines(conn, market_id=67, market_description="Corners Over Under", standard_lines=[9.5], relaxed=False)
    conn.close()

    assert len(rows) == 1
    assert rows[0].n_bookmakers == 1
    assert rows[0].over_odds == pytest.approx(2.00)


def test_relaxed_true_includes_other_market_description_and_multilang_labels(tmp_path: Path):
    """`relaxed=True`: mismo criterio amplio que 1X2 -- no filtra
    market_description, y normaliza `label` en varios idiomas
    (`normalize_over_under_label`, verificado contra los labels reales de
    la base: 'Corners'/'Mais de'/'Menos de' -- reports/29 seccion 1)."""
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1, league_id=1, starting_at=datetime(2020, 1, 1))
    _insert_odds(conn, [
        {"fixture_id": 1, "bookmaker_id": 2, "market_id": 67, "market_description": "Corners Over Under",
         "label": "Over", "total": "9.5", "value": 2.00, "latest_bookmaker_update": datetime(2020, 1, 1, 11, 0)},
        {"fixture_id": 1, "bookmaker_id": 2, "market_id": 67, "market_description": "Corners Over Under",
         "label": "Under", "total": "9.5", "value": 2.00, "latest_bookmaker_update": datetime(2020, 1, 1, 11, 0)},
        # otra descripcion, mismo market_id, labels Over/Under normales
        {"fixture_id": 1, "bookmaker_id": 5, "market_id": 67, "market_description": "Corners",
         "label": "Over", "total": "9.5", "value": 1.95, "latest_bookmaker_update": datetime(2020, 1, 1, 11, 0)},
        {"fixture_id": 1, "bookmaker_id": 5, "market_id": 67, "market_description": "Corners",
         "label": "Under", "total": "9.5", "value": 1.95, "latest_bookmaker_update": datetime(2020, 1, 1, 11, 0)},
        # bookmaker portugues -- labels 'Mais de'/'Menos de' en vez de Over/Under
        {"fixture_id": 1, "bookmaker_id": 9, "market_id": 67, "market_description": "Escanteios",
         "label": "Mais de", "total": "9.5", "value": 2.05, "latest_bookmaker_update": datetime(2020, 1, 1, 11, 0)},
        {"fixture_id": 1, "bookmaker_id": 9, "market_id": 67, "market_description": "Escanteios",
         "label": "Menos de", "total": "9.5", "value": 1.85, "latest_bookmaker_update": datetime(2020, 1, 1, 11, 0)},
    ])

    rows = build_over_under_market_lines(conn, market_id=67, standard_lines=[9.5], relaxed=True)
    conn.close()

    assert len(rows) == 1
    assert rows[0].n_bookmakers == 3
    assert rows[0].over_odds == pytest.approx((2.00 + 1.95 + 2.05) / 3)
    assert rows[0].under_odds == pytest.approx((2.00 + 1.95 + 1.85) / 3)


def test_relaxed_true_does_not_match_line_in_label_convention(tmp_path: Path):
    """Deliberadamente fuera de alcance (ver docstring de
    `normalize_over_under_label`): labels que codifican la linea adentro
    del label mismo ('Over 9.5' en vez de label='Over' + total='9.5') no
    se reconocen -- es una convencion de mercado distinta, no un simple
    problema de idioma."""
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1, league_id=1, starting_at=datetime(2020, 1, 1))
    _insert_odds(conn, [
        {"fixture_id": 1, "bookmaker_id": 2, "market_id": 67, "market_description": "Corners",
         "label": "Over 9.5", "total": None, "value": 2.00, "latest_bookmaker_update": datetime(2020, 1, 1, 11, 0)},
        {"fixture_id": 1, "bookmaker_id": 2, "market_id": 67, "market_description": "Corners",
         "label": "Under 9.5", "total": None, "value": 1.80, "latest_bookmaker_update": datetime(2020, 1, 1, 11, 0)},
    ])

    rows = build_over_under_market_lines(conn, market_id=67, standard_lines=[9.5], relaxed=True)
    conn.close()

    assert rows == []
