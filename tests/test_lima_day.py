from datetime import datetime

import duckdb

from scripts import generate_full_predictions, generate_picks_per_league
from scripts.lima_day import in_lima_day, lima_day_window, utc_dates_for_lima_day

DATE = "2026-11-04"


def test_window_is_lima_day_in_utc():
    assert lima_day_window(DATE) == (datetime(2026, 11, 4, 5), datetime(2026, 11, 5, 5))
    assert utc_dates_for_lima_day(DATE) == ["2026-11-04", "2026-11-05"]


def test_in_lima_day_boundaries():
    assert not in_lima_day("2026-11-04 04:59:59", DATE)  # 23:59 del dia anterior en Lima
    assert in_lima_day("2026-11-04 05:00:00", DATE)
    assert in_lima_day("2026-11-05 01:30:00", DATE)  # 20:30 en Lima
    assert not in_lima_day("2026-11-05 05:00:00", DATE)


def _conn():
    conn = duckdb.connect(":memory:")
    conn.execute(
        "CREATE TABLE fixtures (fixture_id BIGINT, league_id BIGINT, home_team_id BIGINT, away_team_id BIGINT, "
        "starting_at TIMESTAMP, referee_id BIGINT, state_short_name VARCHAR)"
    )
    conn.execute("CREATE TABLE teams (team_id BIGINT, name VARCHAR)")
    rows = [
        (1, "2026-11-04 01:00:00", "NS"),  # noche del 3 en Lima
        (2, "2026-11-04 19:30:00", "NS"),
        (3, "2026-11-05 01:30:00", "NS"),  # noche del 4 en Lima, fecha UTC siguiente
        (4, "2026-11-05 13:00:00", "NS"),  # dia siguiente en Lima
        (5, "2026-11-04 20:00:00", "FT"),
    ]
    for fixture_id, starting_at, state in rows:
        conn.execute("INSERT INTO fixtures VALUES (?, 8, 10, 20, ?, NULL, ?)", [fixture_id, starting_at, state])
    return conn


def test_load_fixtures_use_lima_day():
    for module in (generate_full_predictions, generate_picks_per_league):
        fixtures = module.load_fixtures(_conn(), DATE, [8])
        assert [f["fixture_id"] for f in fixtures] == [2, 3]
