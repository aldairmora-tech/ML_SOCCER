"""Tests de `features/new_stats.py` (reports/42): resolucion de type_id en
runtime (nunca hardcodeado, reusa `_resolve_type_id` de
`features.tackles_stats`), split home/away, politica de huecos (None, nunca
cero) -- mismo patron que `tests/test_tackles_stats.py`."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import duckdb
import pytest

from features.build_form_features import TeamStatMatchRow
from features.new_stats import (
    build_offsides_stat_rows,
    build_saves_stat_rows,
    build_shots_blocked_stat_rows,
    build_shots_off_target_stat_rows,
)
from ingest.db import bulk_insert_rows, get_connection, upsert_rows

REPO_ROOT = Path(__file__).resolve().parents[1]
DB_PATH = REPO_ROOT / "data" / "football.duckdb"

STAT_COLUMNS = ["fixture_id", "type_id", "location", "value", "value_source"]

DEVELOPER_NAMES = {
    "SHOTS_OFF_TARGET": build_shots_off_target_stat_rows,
    "SAVES": build_saves_stat_rows,
    "OFFSIDES": build_offsides_stat_rows,
    "SHOTS_BLOCKED": build_shots_blocked_stat_rows,
}


def _insert_league(conn, league_id: int = 1):
    upsert_rows(conn, "leagues", ["league_id"], [{"league_id": league_id, "name": "L", "country": "C", "sub_type": "domestic"}])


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


def _insert_type(conn, type_id: int, developer_name: str, model_type: str = "statistic"):
    upsert_rows(conn, "types", ["type_id"], [{"type_id": type_id, "name": developer_name.title(), "developer_name": developer_name, "model_type": model_type}])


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


@pytest.mark.parametrize("developer_name,builder", list(DEVELOPER_NAMES.items()))
def test_explicit_values_are_extracted_with_home_away_split(tmp_path: Path, developer_name, builder):
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1)
    _insert_type(conn, 500, developer_name)
    _insert_stat(conn, 1, 500, 7, "explicit", 3, "explicit")
    rows = builder(conn)
    conn.close()
    row = _by_fixture(rows, 1)
    assert row.home_value == 7.0
    assert row.away_value == 3.0
    assert row.league_id == 1


@pytest.mark.parametrize("developer_name,builder", list(DEVELOPER_NAMES.items()))
def test_missing_source_is_none_not_zero(tmp_path: Path, developer_name, builder):
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1)
    _insert_type(conn, 500, developer_name)
    _insert_stat(conn, 1, 500, None, "missing", 4, "explicit")
    rows = builder(conn)
    conn.close()
    row = _by_fixture(rows, 1)
    assert row.home_value is None
    assert row.away_value == 4.0


@pytest.mark.parametrize("developer_name,builder", list(DEVELOPER_NAMES.items()))
def test_inferred_zero_is_rejected(tmp_path: Path, developer_name, builder):
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1)
    _insert_type(conn, 500, developer_name)
    _insert_stat(conn, 1, 500, 0, "inferred_zero", 4, "explicit")
    rows = builder(conn)
    conn.close()
    row = _by_fixture(rows, 1)
    assert row.home_value is None
    assert row.away_value == 4.0


@pytest.mark.parametrize("developer_name,builder", list(DEVELOPER_NAMES.items()))
def test_fixture_with_no_rows_has_none_both_sides(tmp_path: Path, developer_name, builder):
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_league(conn)
    _insert_fixture(conn, 1)
    _insert_type(conn, 500, developer_name)
    rows = builder(conn)
    conn.close()
    row = _by_fixture(rows, 1)
    assert row.home_value is None
    assert row.away_value is None


@pytest.mark.parametrize("developer_name,builder", list(DEVELOPER_NAMES.items()))
def test_raises_if_type_id_missing_from_types(tmp_path: Path, developer_name, builder):
    conn = get_connection(tmp_path / "test.duckdb")
    with pytest.raises(ValueError, match=developer_name):
        builder(conn)
    conn.close()


# ---------------------------------------------------------------------------
# Contra la base real (solo si esta disponible) -- type_id existen en
# `types`, y la cobertura 2016+ en v1 no colapsa (reports/41/42).
# ---------------------------------------------------------------------------

pytestmark_real_db = pytest.mark.skipif(
    not DB_PATH.exists(), reason="requiere data/football.duckdb (no incluido en el repo, ver .gitignore)"
)

V1_LEAGUE_IDS = [8, 9, 636, 672, 968, 82, 779]


@pytestmark_real_db
@pytest.mark.parametrize("developer_name", list(DEVELOPER_NAMES.keys()))
def test_type_id_exists_in_real_types_table(developer_name):
    conn = duckdb.connect(str(DB_PATH), read_only=True)
    from features.tackles_stats import _resolve_type_id
    type_id = _resolve_type_id(conn, developer_name)
    row = conn.execute("SELECT model_type FROM types WHERE type_id = ?", [type_id]).fetchone()
    conn.close()
    assert row is not None
    assert row[0] == "statistic"


@pytestmark_real_db
def test_coverage_2016_plus_v1_does_not_collapse():
    """Las 4 variables comparten el mismo perfil temporal (reports/42): cerca
    de 0% antes de 2014, >=93% sostenido desde 2016 en las 7 ligas v1."""
    from features.tackles_stats import _resolve_type_id

    conn = duckdb.connect(str(DB_PATH), read_only=True)
    for developer_name in DEVELOPER_NAMES:
        type_id = _resolve_type_id(conn, developer_name)
        rows = conn.execute(
            """
            SELECT year(f.starting_at) yr, COUNT(DISTINCT f.fixture_id) n,
                   COUNT(DISTINCT CASE WHEN s.value_source='explicit' THEN f.fixture_id END) n_ok
            FROM fixtures f
            LEFT JOIN fixture_statistics s ON s.fixture_id=f.fixture_id AND s.type_id=?
            WHERE f.league_id = ANY(?) AND year(f.starting_at) BETWEEN 2016 AND 2025
            GROUP BY 1
            """,
            [type_id, V1_LEAGUE_IDS],
        ).fetchall()
        for yr, n, n_ok in rows:
            pct = 100 * n_ok / n if n else 0.0
            assert pct >= 90.0, f"{developer_name} {yr}: cobertura {pct:.1f}% (esperado >=90%) -- ver si colapso el proveedor"
    conn.close()


@pytestmark_real_db
def test_forma_never_drops_rows_regardless_of_coverage_gaps():
    """Invariante del motor de Forma (arranque en frio) -- agregar estas
    features no reduce el conjunto evaluable de corners/tarjetas."""
    from features.build_form_features import FormConfig, build_form_features

    conn = duckdb.connect(str(DB_PATH), read_only=True)
    conn.execute("PRAGMA disable_progress_bar")
    rows = build_shots_off_target_stat_rows(conn)
    conn.close()
    sample = rows[:2000]
    elo_by_fixture = {r.fixture_id: (1500.0, 1500.0) for r in sample}
    form = build_form_features(sample, elo_by_fixture, FormConfig())
    assert len(form) == 2 * len(sample)
