"""Trae cuotas PRE-MATCH en vivo de la API de SportMonks para fixtures NS
puntuales y las persiste en la tabla `odds` (mismo esquema que el resto de
la base). Reemplazo deliberadamente simple del `scripts/ingest_upcoming_odds.py`
original (no incluido en este paquete, ver ALDAIR_README.md): solo trae los
mercados que usa el proyecto (1=1X2, 14=ambos marcan, 67=corners, 80=goles,
255=tarjetas) -- no los ~130 mercados que devuelve la API por partido, para
mantener el insert liviano.

Solo reemplaza los mercados que la API devolvio en esta llamada: el resto de
cuotas del partido se conserva. Hasta el 2026-11-07 borraba todas las cuotas del
partido y guardaba solo 1, 67 y 255, asi que cada corrida diaria borraba goles
y ambos marcan (hueco desde septiembre de 2026). Si la API no devuelve nada o
falla, no se borra nada.

Endpoint verificado empiricamente (no documentado aca de memoria):
    GET football/odds/pre-match/fixtures/{fixture_id}
Devuelve TODOS los mercados de ese fixture en una sola respuesta (sin
paginar, confirmado con fixture_id=19778759: 2099 filas, pagination=None).
El parametro `markets` no filtra server-side (probado, sigue trayendo otros
market_id) -- el filtro se aplica del lado cliente.

`--recuperar-desde` rellena partidos ya empezados a los que les falta algun
mercado: solo inserta los mercados que faltan, nunca toca los que ya estan, y
descarta cotizaciones actualizadas en o despues del inicio (o sin fecha), para
no meter precios en vivo. Se puede repetir sin duplicar.

Los errores de httpx traen la URL con el token: aqui nunca se imprimen.

Uso:
    python scripts/ingest_live_odds.py --fixture-ids 19778759 19635849
    python scripts/ingest_live_odds.py --date 2026-10-23 --league-ids 8 82 564
    python scripts/ingest_live_odds.py --recuperar-desde 2026-09-01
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
RELEVANT_MARKET_IDS = (1, 14, 67, 80, 255)  # 1X2, ambos marcan, corners, goles, tarjetas -- ver docstring
UEFA_LEAGUE_IDS = (2, 5, 2286)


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


def to_records(rows: list[dict]) -> list[tuple]:
    return [
        (
            row["id"], row["fixture_id"], row["bookmaker_id"], row["market_id"],
            row.get("market_description"), row.get("label"), row.get("total"), row.get("handicap"),
            float(row["value"]) if row.get("value") is not None else None,
            _parse_timestamp(row.get("latest_bookmaker_update")),
        )
        for row in rows
    ]


def solo_pre_partido(rows: list[dict], kickoff: datetime) -> list[dict]:
    """Para partidos ya empezados: fuera lo actualizado en o despues del inicio, o sin fecha."""
    salida = []
    for row in rows:
        ts = _parse_timestamp(row.get("latest_bookmaker_update"))
        if ts is not None and ts < kickoff:
            salida.append(row)
    return salida


def guardar_cuotas(conn, fixture_id: int, rows: list[dict], solo_faltantes: bool = False) -> int:
    """Reemplaza solo los mercados que trae `rows`; con solo_faltantes no toca los que ya hay.

    Sin filas no borra nada: un partido sin cuotas en la API conserva las que tenia.
    """
    if solo_faltantes:
        ya = {r[0] for r in conn.execute("SELECT DISTINCT market_id FROM odds WHERE fixture_id = ?", [fixture_id]).fetchall()}
        rows = [r for r in rows if r["market_id"] not in ya]
    mercados = sorted({r["market_id"] for r in rows})
    if not mercados:
        return 0
    records = to_records(rows)
    conn.execute("BEGIN TRANSACTION")
    try:
        conn.execute(
            f"DELETE FROM odds WHERE fixture_id = ? AND market_id IN ({','.join('?' * len(mercados))})",
            [fixture_id, *mercados],
        )
        conn.executemany(
            "INSERT INTO odds (odd_id, fixture_id, bookmaker_id, market_id, market_description, "
            "label, total, handicap, value, latest_bookmaker_update) VALUES (?,?,?,?,?,?,?,?,?,?)",
            records,
        )
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    return len(records)


def ingest_fixtures(fixture_ids: list[int], kickoffs: dict[int, datetime] | None = None) -> dict[int, int]:
    """Con `kickoffs` (modo recuperar) solo rellena mercados faltantes y con precio pre-partido."""
    settings = load_settings()
    conn = duckdb.connect(str(DB_PATH))
    counts: dict[int, int] = {}
    errores = 0
    try:
        for fixture_id in fixture_ids:
            try:
                rows = fetch_odds_for_fixture(settings, fixture_id)
            except httpx.HTTPError as exc:
                errores += 1
                codigo = getattr(getattr(exc, "response", None), "status_code", type(exc).__name__)
                print(f"fixture {fixture_id}: error {codigo}, se conservan sus cuotas", flush=True)
                if codigo == 429:
                    break
                continue
            if kickoffs is not None:
                rows = solo_pre_partido(rows, kickoffs[fixture_id])
            n = guardar_cuotas(conn, fixture_id, rows, solo_faltantes=kickoffs is not None)
            counts[fixture_id] = n
            mercados = sorted({r["market_id"] for r in rows})
            print(f"fixture {fixture_id}: {n} filas guardadas (mercados en la API: {mercados or 'ninguno'})", flush=True)
    finally:
        conn.close()
    if errores:
        print(f"{errores} fixtures con error de API", flush=True)
    return counts


def fixtures_a_recuperar(conn, desde: str, ligas: list[int]) -> dict[int, datetime]:
    """Partidos ya empezados desde `desde` a los que les falta algun mercado del proyecto."""
    mercados = ",".join("?" * len(RELEVANT_MARKET_IDS))
    filas = conn.execute(
        f"""
        SELECT f.fixture_id, f.starting_at
        FROM fixtures f
        LEFT JOIN (SELECT fixture_id, count(DISTINCT market_id) n FROM odds
                   WHERE market_id IN ({mercados}) GROUP BY 1) o USING (fixture_id)
        WHERE f.starting_at >= ? AND f.starting_at < now()::TIMESTAMP
          AND f.league_id IN ({','.join('?' * len(ligas))})
          AND coalesce(o.n, 0) < ?
        ORDER BY f.starting_at
        """,
        [*RELEVANT_MARKET_IDS, desde, *ligas, len(RELEVANT_MARKET_IDS)],
    ).fetchall()
    return {fid: ko for fid, ko in filas}


def main() -> None:
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--fixture-ids", type=int, nargs="+")
    group.add_argument("--date", type=str, help="YYYY-MM-DD, dia de Lima -- todos los NS de ese dia (opcionalmente filtrado por --league-ids)")
    group.add_argument("--recuperar-desde", type=str, help="YYYY-MM-DD: rellena mercados faltantes de partidos ya empezados")
    parser.add_argument("--league-ids", type=int, nargs="*", default=None)
    args = parser.parse_args()

    kickoffs = None
    if args.fixture_ids:
        fixture_ids = args.fixture_ids
    elif args.recuperar_desde:
        from scripts.predict_per_league import LEAGUE_REGISTRY
        ligas = args.league_ids or sorted({*LEAGUE_REGISTRY, *UEFA_LEAGUE_IDS})
        conn = duckdb.connect(str(DB_PATH), read_only=True)
        kickoffs = fixtures_a_recuperar(conn, args.recuperar_desde, ligas)
        conn.close()
        fixture_ids = list(kickoffs)
        print(f"Fixtures empezados desde {args.recuperar_desde} con mercados faltantes: {len(fixture_ids)}", flush=True)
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

    counts = ingest_fixtures(fixture_ids, kickoffs)
    print(f"\nTotal: {sum(counts.values())} filas de cuotas guardadas sobre {len(fixture_ids)} fixtures.")


if __name__ == "__main__":
    main()
