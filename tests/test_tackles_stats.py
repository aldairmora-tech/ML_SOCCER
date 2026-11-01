"""Tests de `features/tackles_stats.py`: resolucion de type_id en runtime
(nunca hardcodeado), split home/away, politica de huecos (None, nunca
cero), y -- contra la base real, si esta disponible -- que los type_id
existen en `types` con `model_type='statistic'` y que la cobertura 2018+
en las 7 ligas v1 no colapsa para los stats que se usan de verdad."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import duckdb
import pytest

from features.build_form_features import TeamStatMatchRow
from features.tackles_stats import (
    _resolve_type_id,
    build_attacks_stat_rows,
    build_dangerous_attacks_stat_rows,
    build_dribble_attempts_stat_rows,
    build_duels_won_stat_rows,
    build_interceptions_stat_rows,
    build_successful_dribbles_stat_rows,
    build_tackles_stat_rows,
    build_throwins_stat_rows,
    dribble_success_rate,
)
from ingest.db import bulk_insert_rows, get_connection, upsert_rows

REPO_ROOT = Path(__file__).resolve().parents[1]
DB_PATH = REPO_ROOT / "data" / "football.duckdb"

STAT_COLUMNS = ["fixture_id", "type_id", "location", "value", "value_source"]

# developer_name real por stat -- usado tanto para armar la base sintetica
# de test (necesita una fila en `types`) como para resolver el type_id
# real contra la base de produccion en los tests de cobertura.
DEVELOPER_NAMES = {
    "TACKLES": build_tackles_stat_rows,
    "DUELS_WON": build_duels_won_stat_rows,
    "SUCCESSFUL_DRIBBLES": build_successful_dribbles_stat_rows,
    "DRIBBLED_ATTEMPTS": build_dribble_attempts_stat_rows,
    "INTERCEPTIONS": build_interceptions_stat_rows,
    "THROWINS": build_throwins_stat_rows,
    "ATTACKS": build_attacks_stat_rows,
    "DANGEROUS_ATTACKS": build_dangerous_attacks_stat_rows,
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


# ---------------------------------------------------------------------------
# Resolucion de type_id (runtime, nunca hardcodeado)
# ---------------------------------------------------------------------------

def test_resolve_type_id_finds_real_row(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_type(conn, 999, "TACKLES")
    assert _resolve_type_id(conn, "TACKLES") == 999
    conn.close()


def test_resolve_type_id_raises_if_missing(tmp_path: Path):
    conn = get_connection(tmp_path / "test.duckdb")
    with pytest.raises(ValueError, match="TACKLES"):
        _resolve_type_id(conn, "TACKLES")
    conn.close()


def test_resolve_type_id_ignores_non_statistic_model_type(tmp_path: Path):
    # un type_id con el mismo developer_name pero otro model_type (ej. un
    # sub_event o una posicion) no debe resolverse -- error explicito, no
    # un match incorrecto silencioso.
    conn = get_connection(tmp_path / "test.duckdb")
    _insert_type(conn, 1, "TACKLES", model_type="sub_event")
    with pytest.raises(ValueError):
        _resolve_type_id(conn, "TACKLES")
    conn.close()


# ---------------------------------------------------------------------------
# Extraccion: split home/away, huecos como None (nunca cero)
# ---------------------------------------------------------------------------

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
    # mismo criterio que team_match_stats.py: se exige 'explicit' a secas,
    # 'inferred_zero' NUNCA se cuenta como observacion valida.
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


# ---------------------------------------------------------------------------
# Ratio de efectividad de dribbles
# ---------------------------------------------------------------------------

def test_dribble_success_rate_is_ratio_of_rates():
    assert dribble_success_rate(successful_rate=3.0, attempts_rate=6.0) == pytest.approx(0.5)


def test_dribble_success_rate_zero_attempts_is_zero_not_division_error():
    assert dribble_success_rate(successful_rate=0.0, attempts_rate=0.0) == 0.0


# ---------------------------------------------------------------------------
# Contra la base real (solo si esta disponible) -- type_id existen en
# `types`, y la cobertura 2018+ en v1 no colapsa para los stats usados.
# ---------------------------------------------------------------------------

pytestmark_real_db = pytest.mark.skipif(
    not DB_PATH.exists(), reason="requiere data/football.duckdb (no incluido en el repo, ver .gitignore)"
)

V1_LEAGUE_IDS = [8, 9, 636, 672, 968, 82, 779]
# cobertura minima defendible medida contra la base real (no 99.7% parejo
# como corners -- estos stats tienen anios de rampa/anomalias documentados
# en el docstring del modulo; el piso de 85% cubre 2018-2025 salvo Duels Won
# (2024: 57.9%) y Throwins (pre-2022), que son las excepciones ya conocidas
# y se excluyen deliberadamente de este chequeo, no forzadas a pasar.
REAL_DB_DEVELOPER_NAMES = [
    "TACKLES", "DUELS_WON", "SUCCESSFUL_DRIBBLES", "DRIBBLED_ATTEMPTS",
    "INTERCEPTIONS", "THROWINS", "ATTACKS", "DANGEROUS_ATTACKS",
]


@pytestmark_real_db
@pytest.mark.parametrize("developer_name", REAL_DB_DEVELOPER_NAMES)
def test_type_id_exists_in_real_types_table(developer_name):
    conn = duckdb.connect(str(DB_PATH), read_only=True)
    type_id = _resolve_type_id(conn, developer_name)
    row = conn.execute("SELECT model_type FROM types WHERE type_id = ?", [type_id]).fetchone()
    conn.close()
    assert row is not None
    assert row[0] == "statistic"


@pytestmark_real_db
def test_coverage_2018_plus_v1_does_not_collapse_for_stable_stats():
    """Tackles/SuccessfulDribbles/DribbleAttempts/Interceptions/Attacks/
    DangerousAttacks tienen cobertura solida (>=85%) todos los anios
    2018-2025 en v1 -- si esto deja de cumplirse, algo cambio en la
    ingesta/proveedor y merece investigarse (mismo espiritu que
    reports/23, sin repetir su tabla completa aca)."""
    conn = duckdb.connect(str(DB_PATH), read_only=True)
    stable = ["TACKLES", "SUCCESSFUL_DRIBBLES", "DRIBBLED_ATTEMPTS", "INTERCEPTIONS", "ATTACKS", "DANGEROUS_ATTACKS"]
    for developer_name in stable:
        type_id = _resolve_type_id(conn, developer_name)
        rows = conn.execute(
            """
            SELECT year(f.starting_at) yr, COUNT(DISTINCT f.fixture_id) n,
                   COUNT(DISTINCT CASE WHEN h.value_source='explicit' AND a.value_source='explicit' THEN f.fixture_id END) n_ok
            FROM fixtures f
            LEFT JOIN fixture_statistics h ON h.fixture_id=f.fixture_id AND h.type_id=? AND h.location='home'
            LEFT JOIN fixture_statistics a ON a.fixture_id=f.fixture_id AND a.type_id=? AND a.location='away'
            WHERE f.league_id = ANY(?) AND year(f.starting_at) BETWEEN 2018 AND 2025
            GROUP BY 1
            """,
            [type_id, type_id, V1_LEAGUE_IDS],
        ).fetchall()
        for yr, n, n_ok in rows:
            pct = 100 * n_ok / n if n else 0.0
            assert pct >= 85.0, f"{developer_name} {yr}: cobertura {pct:.1f}% (esperado >=85%) -- ver si colapso el proveedor"
    conn.close()


@pytestmark_real_db
def test_forma_never_drops_rows_regardless_of_coverage_gaps():
    """El motor de Forma nunca descarta un partido por falta de historia --
    usa el prior de arranque en frio. Esto es lo que garantiza que agregar
    estas features NO reduce el conjunto evaluable de corners/tarjetas
    (huecos de cobertura bajan la señal, nunca el n)."""
    from features.build_form_features import FormConfig, build_form_features

    conn = duckdb.connect(str(DB_PATH), read_only=True)
    conn.execute("PRAGMA disable_progress_bar")
    rows = build_tackles_stat_rows(conn)
    conn.close()
    # limitar a una muestra chica para que el test sea rapido -- alcanza
    # para verificar la invariante "misma cantidad de filas de entrada y
    # de salida", no hace falta procesar el historico completo.
    sample = rows[:2000]
    elo_by_fixture = {r.fixture_id: (1500.0, 1500.0) for r in sample}
    form = build_form_features(sample, elo_by_fixture, FormConfig())
    # 2 filas de output (home + away) por cada fila de entrada
    assert len(form) == 2 * len(sample)
