"""Trae cuotas PRE-MATCH en vivo de la API de SportMonks para fixtures NS
puntuales y las persiste en la tabla `odds` (mismo esquema que el resto de
la base). Reemplazo deliberadamente simple del `scripts/ingest_upcoming_odds.py`
original (no incluido en este paquete, ver ALDAIR_README.md): solo trae los
3 market_id con metodologia de pick ya definida en scripts/generate_picks.py
(1=1X2/Fulltime Result, 67=Corners Over/Under, 255=Cards Over/Under) -- no
los ~130 mercados que devuelve la API por partido, para mantener el insert
liviano.

Endpoint verificado empiricamente (no documentado aca de memoria):
    GET football/odds/pre-match/fixtures/{fixture_id}
Devuelve TODOS los mercados de ese fixture en una sola respuesta (sin
paginar, confirmado con fixture_id=19778759: 2099 filas, pagination=None).
El parametro `markets` no filtra server-side (probado, sigue trayendo otros
market_id) -- el filtro se aplica del lado cliente.

Uso:
    python scripts/ingest_live_odds.py --fixture-ids 19778759 19635849
    python scripts/ingest_live_odds.py --date 2026-10-23 --league-ids 8 82 564
"""

import argparse
from datetime import datetime
from pathlib import Path

import duckdb
import httpx

from ingest.config import load_settings
from scripts.lima_day import lima_day_window

REPO_ROOT = Path(__file__).resolve().parents[1]
DB_PATH = REPO_ROOT / "data" / "football.duckdb"
RELEVANT_MARKET_IDS = (1, 67, 255)  # 1X2, Corners O/U, Cards O/U -- ver docstring


def fetch_odds_for_fixture(settings, fixture_id: int) -> list[dict]:
    r = httpx.get(
        settings.base_url + f"football/odds/pre-match/fixtures/{fixture_id}",
        params={"api_token": settings.api_token},
        timeout=30,
    )
    r.raise_for_status()
    data = r.json().get("data", [])
    return [row for row in data if row.get("market_id") in RELEVANT_MARKET_IDS]


def _parse_timestamp(s: str | None) -> datetime | None:
    if not s:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S.%fZ"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    return None


def ingest_fixtures(fixture_ids: list[int]) -> dict[int, int]:
    settings = load_settings()
    conn = duckdb.connect(str(DB_PATH))
    counts: dict[int, int] = {}
    for fixture_id in fixture_ids:
        rows = fetch_odds_for_fixture(settings, fixture_id)
        conn.execute("DELETE FROM odds WHERE fixture_id = ?", [fixture_id])
        records = [
            (
                row["id"], row["fixture_id"], row["bookmaker_id"], row["market_id"],
                row["market_description"], row["label"], row.get("total"), row.get("handicap"),
                float(row["value"]) if row.get("value") is not None else None,
                _parse_timestamp(row.get("latest_bookmaker_update")),
            )
            for row in rows
        ]
        if records:
            conn.executemany(
                "INSERT INTO odds (odd_id, fixture_id, bookmaker_id, market_id, market_description, "
                "label, total, handicap, value, latest_bookmaker_update) VALUES (?,?,?,?,?,?,?,?,?,?)",
                records,
            )
        counts[fixture_id] = len(records)
        print(f"fixture {fixture_id}: {len(records)} filas de cuotas (1X2/corners/tarjetas)", flush=True)
    conn.close()
    return counts


def main() -> None:
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--fixture-ids", type=int, nargs="+")
    group.add_argument("--date", type=str, help="YYYY-MM-DD, dia de Lima -- todos los NS de ese dia (opcionalmente filtrado por --league-ids)")
    parser.add_argument("--league-ids", type=int, nargs="*", default=None)
    args = parser.parse_args()

    if args.fixture_ids:
        fixture_ids = args.fixture_ids
    else:
        conn = duckdb.connect(str(DB_PATH), read_only=True)
        query = "SELECT fixture_id FROM fixtures WHERE starting_at >= ? AND starting_at < ? AND state_short_name = 'NS'"
        params = [*lima_day_window(args.date)]
        if args.league_ids:
            placeholders = ",".join("?" * len(args.league_ids))
            query += f" AND league_id IN ({placeholders})"
            params += args.league_ids
        fixture_ids = [r[0] for r in conn.execute(query, params).fetchall()]
        conn.close()
        print(f"Fixtures NS encontrados para {args.date}: {len(fixture_ids)}", flush=True)

    counts = ingest_fixtures(fixture_ids)
    print(f"\nTotal: {sum(counts.values())} filas de cuotas ingeridas sobre {len(fixture_ids)} fixtures.")


if __name__ == "__main__":
    main()
