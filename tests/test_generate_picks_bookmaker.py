"""Tests del modo "casa preferida" de generate_picks_per_league: la cuota sale
de esa casa, el conteo de casas sigue siendo el total del mercado, y sin
casa se mantiene el promedio."""

import duckdb
import pytest

from scripts.generate_picks_per_league import PREFERRED_BOOKMAKER_ID, load_1x2_odds, load_over_under_odds


@pytest.fixture
def conn():
    c = duckdb.connect(":memory:")
    c.execute("CREATE TABLE odds (fixture_id BIGINT, bookmaker_id BIGINT, market_id BIGINT, label VARCHAR, total VARCHAR, value DOUBLE)")
    rows = [
        # corners (67), linea 8.5, 3 casas
        (1, 35, 67, "Under", "8.5", 2.40), (1, 20, 67, "Under", "8.5", 2.10), (1, 23, 67, "Under", "8.5", 2.00),
        (1, 35, 67, "Over", "8.5", 1.60), (1, 20, 67, "Over", "8.5", 1.70), (1, 23, 67, "Over", "8.5", 1.75),
        # linea 9.5: la casa 35 no cotiza
        (1, 20, 67, "Under", "9.5", 1.60), (1, 23, 67, "Under", "9.5", 1.62),
        # 1X2
        (1, 35, 1, "Home", None, 2.20), (1, 20, 1, "Home", None, 2.00),
        (1, 20, 1, "Draw", None, 3.30),
    ]
    c.executemany("INSERT INTO odds VALUES (?, ?, ?, ?, ?, ?)", rows)
    return c


def test_default_preferred_bookmaker_is_1xbet():
    assert PREFERRED_BOOKMAKER_ID == 35


def test_over_under_average_without_bookmaker(conn):
    out = load_over_under_odds(conn, 1, 67, [8.5, 9.5])
    assert out[8.5]["under"]["odds"] == pytest.approx((2.40 + 2.10 + 2.00) / 3)
    assert out[8.5]["under"]["n_bookmakers"] == 3
    assert out[9.5]["under"]["n_bookmakers"] == 2


def test_over_under_uses_bookmaker_price_but_total_count(conn):
    out = load_over_under_odds(conn, 1, 67, [8.5, 9.5], bookmaker_id=35)
    assert out[8.5]["under"] == {"odds": 2.40, "n_bookmakers": 3}
    assert out[8.5]["over"]["odds"] == 1.60
    # linea que esa casa no cotiza: no hay cuota para apostar
    assert 9.5 not in out


def test_1x2_uses_bookmaker_price(conn):
    out = load_1x2_odds(conn, 1, bookmaker_id=35)
    assert out == {"home": {"odds": 2.20, "n_bookmakers": 2}}
    avg = load_1x2_odds(conn, 1)
    assert avg["home"]["odds"] == pytest.approx(2.10)
    assert avg["draw"]["odds"] == 3.30
