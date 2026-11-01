from __future__ import annotations

from pathlib import Path
from typing import Any

import duckdb

SCHEMA_STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS leagues (
        league_id BIGINT PRIMARY KEY,
        name VARCHAR,
        country VARCHAR,
        sub_type VARCHAR
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS seasons (
        season_id BIGINT PRIMARY KEY,
        league_id BIGINT,
        name VARCHAR,
        starting_at DATE,
        ending_at DATE,
        finished BOOLEAN
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS teams (
        team_id BIGINT PRIMARY KEY,
        name VARCHAR,
        venue_id BIGINT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS venues (
        venue_id BIGINT PRIMARY KEY,
        name VARCHAR,
        city VARCHAR
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS referees (
        referee_id BIGINT PRIMARY KEY,
        name VARCHAR
    )
    """,
    # country_id se agrego en Fase 3 (no se persistio en Fase 2) para poder
    # fusionar arbitros duplicados por nombre+pais -- ver
    # scripts/phase3_referee_merge.py y reports/09_cobertura_arbitro_por_temporada.md.
    "ALTER TABLE referees ADD COLUMN IF NOT EXISTS country_id BIGINT",
    "ALTER TABLE referees ADD COLUMN IF NOT EXISTS canonical_referee_id BIGINT",
    """
    CREATE TABLE IF NOT EXISTS fixtures (
        fixture_id BIGINT PRIMARY KEY,
        league_id BIGINT,
        season_id BIGINT,
        starting_at TIMESTAMP,
        home_team_id BIGINT,
        away_team_id BIGINT,
        home_goals INTEGER,
        away_goals INTEGER,
        state_short_name VARCHAR,
        referee_id BIGINT,
        venue_id BIGINT,
        aggregate_id BIGINT,
        is_second_leg BOOLEAN,
        neutral_venue BOOLEAN,
        has_odds BOOLEAN
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS fixture_statistics (
        fixture_id BIGINT,
        type_id BIGINT,
        location VARCHAR,
        value INTEGER,
        value_source VARCHAR
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS events (
        event_id BIGINT,
        fixture_id BIGINT,
        type_id BIGINT,
        minute INTEGER,
        participant_id BIGINT,
        player_name VARCHAR
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS lineups (
        lineup_id BIGINT,
        fixture_id BIGINT,
        team_id BIGINT,
        player_id BIGINT,
        player_name VARCHAR,
        formation_position INTEGER,
        type_id INTEGER,
        minutes_played INTEGER
    )
    """,
    "ALTER TABLE lineups ADD COLUMN IF NOT EXISTS type_id INTEGER",
    "ALTER TABLE lineups ADD COLUMN IF NOT EXISTS minutes_played INTEGER",
    """
    CREATE OR REPLACE VIEW lineup_quality AS
    WITH sides AS (
        SELECT fixture_id, home_team_id AS team_id FROM fixtures WHERE home_team_id IS NOT NULL
        UNION ALL
        SELECT fixture_id, away_team_id AS team_id FROM fixtures WHERE away_team_id IS NOT NULL
    ), counts AS (
        SELECT fixture_id, team_id,
               COUNT(*) FILTER (WHERE type_id = 11) AS n_starters,
               COUNT(DISTINCT player_id) FILTER (WHERE type_id = 11) AS n_distinct_starters,
               COUNT(*) FILTER (WHERE type_id = 11 AND minutes_played IS NOT NULL) AS n_starters_with_minutes
        FROM lineups GROUP BY fixture_id, team_id
    )
    SELECT s.fixture_id, s.team_id,
           COALESCE(c.n_starters, 0) AS n_starters,
           COALESCE(c.n_distinct_starters, 0) AS n_distinct_starters,
           COALESCE(c.n_starters_with_minutes, 0) AS n_starters_with_minutes,
           (COALESCE(c.n_starters, 0) = 11 AND COALESCE(c.n_distinct_starters, 0) = 11) AS lineup_confirmed_valid
    FROM sides s LEFT JOIN counts c USING (fixture_id, team_id)
    """,
    """
    CREATE TABLE IF NOT EXISTS fixture_coaches (
        fixture_id BIGINT,
        team_id BIGINT,
        coach_id BIGINT,
        coach_name VARCHAR
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS fixture_lineup_confirmations (
        fixture_id BIGINT PRIMARY KEY,
        confirmed_at TIMESTAMP
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS odds (
        odd_id BIGINT,
        fixture_id BIGINT,
        bookmaker_id BIGINT,
        market_id BIGINT,
        market_description VARCHAR,
        label VARCHAR,
        total VARCHAR,
        handicap VARCHAR,
        value DOUBLE,
        latest_bookmaker_update TIMESTAMP
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS types (
        type_id BIGINT PRIMARY KEY,
        name VARCHAR,
        developer_name VARCHAR,
        model_type VARCHAR
    )
    """,
    # El flag `has_odds` de la API no es confiable (confirmado en Fase 2 y en
    # la auditoria post-ingesta: miles de fixtures lo tienen en true sin una
    # sola fila real en `odds`). Esta vista es la UNICA fuente de verdad para
    # "tiene cuotas": se basa en la existencia real de filas, nunca en el flag.
    """
    CREATE OR REPLACE VIEW fixtures_with_verified_odds AS
    SELECT f.*, (ov.fixture_id IS NOT NULL) AS has_verified_odds
    FROM fixtures f
    LEFT JOIN (SELECT DISTINCT fixture_id FROM odds) ov ON f.fixture_id = ov.fixture_id
    """,
]


def get_connection(db_path: Path) -> duckdb.DuckDBPyConnection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = duckdb.connect(str(db_path))
    for statement in SCHEMA_STATEMENTS:
        conn.execute(statement)
    return conn


def upsert_rows(
    conn: duckdb.DuckDBPyConnection,
    table: str,
    key_columns: list[str],
    rows: list[dict[str, Any]],
) -> None:
    """Reemplaza filas por clave primaria (delete + insert en una transaccion)."""
    if not rows:
        return
    columns = list(rows[0].keys())
    placeholders = ", ".join(["?"] * len(columns))
    conn.execute("BEGIN TRANSACTION")
    try:
        for row in rows:
            key_filter = " AND ".join(f"{col} = ?" for col in key_columns)
            conn.execute(f"DELETE FROM {table} WHERE {key_filter}", [row[col] for col in key_columns])
            conn.execute(
                f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({placeholders})",
                [row[col] for col in columns],
            )
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise


def delete_by_column_values(
    conn: duckdb.DuckDBPyConnection,
    table: str,
    column: str,
    values: list[Any],
) -> None:
    """Borra todas las filas de `table` cuyo `column` este en `values`.

    Usado antes de un `bulk_insert_rows` para que reprocesar un lote de
    fixtures (por un corte y retomada de la ingesta) sea idempotente, sin
    pagar el costo de un DELETE+INSERT fila por fila en tablas de decenas o
    cientos de millones de filas (fixture_statistics, events, lineups, odds).
    """
    if not values:
        return
    placeholders = ", ".join(["?"] * len(values))
    conn.execute(f"DELETE FROM {table} WHERE {column} IN ({placeholders})", values)


def bulk_insert_rows(
    conn: duckdb.DuckDBPyConnection,
    table: str,
    columns: list[str],
    rows: list[dict[str, Any]],
) -> None:
    """Insercion masiva via la Appender API de DuckDB (`conn.append`), para
    las tablas de hechos de alto volumen. No hace upsert: llamar primero a
    `delete_by_column_values` si el lote puede haberse insertado antes.

    Historia de esta funcion (dos intentos fallidos antes de este):
    1. Un DataFrame de polars registrado: mas rapido en teoria, pero la
       inferencia de esquema de polars rompe con `ComputeError` cuando una
       columna mezcla `None` con strings en el mismo lote (paso en
       produccion con `total`/`handicap` de odds).
    2. `executemany` con placeholders `?`: evita el crash de tipos, pero es
       catastroficamente lento a este volumen -- un lote real de odds
       (~37500 filas) tardo mas de 180s (no llego a terminar) y colgo la
       ingesta completa sin ningun error visible.
    3. `pandas.DataFrame` (dtype `object`, que acepta `None`/str mezclados
       sin inferencia estricta) + `conn.append()` (Appender nativo de
       DuckDB): el mismo lote de ~37500 filas tarda ~0.5s. Es la combinacion
       que de verdad hace viable procesar 208k partidos.
    """
    if not rows:
        return
    import pandas as pd

    df = pd.DataFrame([{col: row.get(col) for col in columns} for row in rows])
    conn.append(table, df)
