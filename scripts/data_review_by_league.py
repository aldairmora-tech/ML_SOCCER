"""Revision de calidad de datos por liga, como insumo para decidir
cutoffs y cobertura antes de entrenar un modelo independiente por liga.

Uso:
    python scripts/data_review_by_league.py
    python scripts/data_review_by_league.py --out data/processed/league_review.csv
"""

import argparse
from pathlib import Path

import duckdb

DB_PATH = Path(__file__).resolve().parents[1] / "data" / "football.duckdb"

USABLE_STATES = ("FT", "AET", "FTP")

QUERY = f"""
WITH usable AS (
    SELECT *
    FROM fixtures
    WHERE state_short_name IN {USABLE_STATES}
      AND home_goals IS NOT NULL
      AND away_goals IS NOT NULL
),
stats_cov AS (
    SELECT DISTINCT fixture_id FROM fixture_statistics
),
lineup_cov AS (
    SELECT DISTINCT fixture_id FROM lineups
),
events_cov AS (
    SELECT DISTINCT fixture_id FROM events
)
SELECT
    l.league_id,
    l.name AS league_name,
    l.country,
    count(f.fixture_id) AS n_fixtures_total,
    count(u.fixture_id) AS n_fixtures_usable,
    min(u.starting_at)::DATE AS desde,
    max(u.starting_at)::DATE AS hasta,
    round(100.0 * sum(CASE WHEN u.referee_id IS NOT NULL THEN 1 ELSE 0 END) / count(u.fixture_id), 1) AS pct_con_referee,
    round(100.0 * sum(CASE WHEN u.venue_id IS NOT NULL THEN 1 ELSE 0 END) / count(u.fixture_id), 1) AS pct_con_venue,
    round(100.0 * count(sc.fixture_id) / count(u.fixture_id), 1) AS pct_con_stats,
    round(100.0 * count(lc.fixture_id) / count(u.fixture_id), 1) AS pct_con_lineup,
    round(100.0 * count(ec.fixture_id) / count(u.fixture_id), 1) AS pct_con_events
FROM leagues l
LEFT JOIN fixtures f ON f.league_id = l.league_id
LEFT JOIN usable u ON u.fixture_id = f.fixture_id
LEFT JOIN stats_cov sc ON sc.fixture_id = u.fixture_id
LEFT JOIN lineup_cov lc ON lc.fixture_id = u.fixture_id
LEFT JOIN events_cov ec ON ec.fixture_id = u.fixture_id
GROUP BY 1, 2, 3
ORDER BY n_fixtures_usable DESC
"""


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=None, help="Ruta CSV de salida (opcional)")
    args = parser.parse_args()

    db = duckdb.connect(str(DB_PATH), read_only=True)
    df = db.sql(QUERY).df()

    print(df.to_string(index=False))

    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        df.to_csv(out_path, index=False)
        print(f"\nGuardado en {out_path}")


if __name__ == "__main__":
    main()
