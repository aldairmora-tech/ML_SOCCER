"""Sincroniza resultados (goles + corners/tarjetas) de partidos YA JUGADOS
que quedaron con home_goals=NULL en data/football.duckdb.

Este proyecto experimental nunca tuvo un script que llene resultados hacia
atras -- scripts/ingest_fixtures_for_date.py solo carga el calendario (por
diseno, nunca toca columnas de resultado) y scripts/settle_picks.py
consulta la API en vivo pero solo escribe en picks_log/, nunca en la base.
Hallazgo 2026-10-26: 573 partidos en las 28 ligas activas quedaron sin
sincronizar desde 2026-09-05.

Reusa el mismo criterio de settle_picks.py (90' sin prorroga: suma
1ST_HALF + 2ND_HALF de `scores`, nunca 'CURRENT') y ademas escribe
fixture_statistics (type_id 34 corners, 83 rojas, 84 amarillas) por
separado para que features/corners_target.py y features/targets.py (que
exigen value_source='explicit' por tipo) los acepten como validos.

Uso:
    python scripts/sync_fixture_results.py [--limit N] [--dry-run]
"""

import argparse
import time
from pathlib import Path

import duckdb
import httpx

from features.targets import regulation_goals
from ingest.config import load_settings
from scripts.predict_per_league import LEAGUE_REGISTRY

REPO_ROOT = Path(__file__).resolve().parents[1]
DB_PATH = REPO_ROOT / "data" / "football.duckdb"

CORNERS_TYPE_ID = 34
REDCARDS_TYPE_ID = 83
YELLOWCARDS_TYPE_ID = 84


def fetch_result(settings, fixture_id: int) -> dict | None:
    r = httpx.get(
        settings.base_url + f"football/fixtures/{fixture_id}",
        params={"api_token": settings.api_token, "include": "state;scores;statistics"},
        timeout=30,
    )
    r.raise_for_status()
    data = r.json().get("data", {})
    state_short = (data.get("state") or {}).get("short_name")

    scores = data.get("scores", [])
    regulation = {("home", "1ST_HALF"): None, ("away", "1ST_HALF"): None, ("home", "2ND_HALF"): None, ("away", "2ND_HALF"): None}
    for s in scores:
        key = (s["score"]["participant"], s["description"])
        if key in regulation:
            regulation[key] = s["score"]["goals"]
    if any(v is None for v in regulation.values()):
        return None  # sin marcador regulation completo -- no sincronizar todavia

    home_goals = regulation_goals(scores, "home")
    away_goals = regulation_goals(scores, "away")

    # Hallazgo 2026-11-02: este script solo guardaba type_id 34/83/84,
    # aunque la API devuelve decenas mas (tiros, posesion, pases, etc. --
    # verificado en vivo, fixture 19609886 trae 41 type_id distintos). Eso
    # colapso la cobertura de esas familias a 0% desde septiembre 2026 para
    # TODO fixture sincronizado por este camino (no es un limite del
    # proveedor). Ahora se guarda cualquier type_id/location presente con
    # valor no nulo, igual que la ingesta original.
    stats = data.get("statistics", [])
    stat_rows = []  # (type_id, location, value)
    for s in stats:
        location = s.get("location")
        value = s.get("data", {}).get("value")
        if location in ("home", "away") and value is not None:
            stat_rows.append((s["type_id"], location, value))

    return {
        "home_goals": home_goals, "away_goals": away_goals,
        "state_short_name": state_short, "stats": stat_rows,
    }


def repair_goals(conn, settings, league_ids: tuple, since: str, limit: int | None, dry_run: bool) -> None:
    placeholders = ",".join("?" * len(league_ids))
    rows = conn.execute(
        f"""
        SELECT fixture_id, home_goals, away_goals FROM fixtures
        WHERE league_id IN ({placeholders}) AND home_goals IS NOT NULL AND starting_at >= ? AND starting_at < now()
        ORDER BY starting_at
        """,
        list(league_ids) + [since],
    ).fetchall()
    if limit:
        rows = rows[:limit]
    print(f"Partidos a revisar desde {since}: {len(rows)}{' (dry-run)' if dry_run else ''}")
    n_fixed = n_same = n_skip = n_error = 0
    for i, (fixture_id, old_h, old_a) in enumerate(rows, 1):
        try:
            result = fetch_result(settings, fixture_id)
        except Exception as exc:  # noqa: BLE001 -- loguear y seguir con el resto
            print(f"  fixture {fixture_id}: ERROR {exc}")
            n_error += 1
            continue
        if result is None:
            n_skip += 1
        elif (result["home_goals"], result["away_goals"]) == (old_h, old_a):
            n_same += 1
        else:
            n_fixed += 1
            if n_fixed <= 10:
                print(f"  fixture {fixture_id}: {old_h}-{old_a} -> {result['home_goals']}-{result['away_goals']}")
            if not dry_run:
                conn.execute("UPDATE fixtures SET home_goals = ?, away_goals = ? WHERE fixture_id = ?",
                             [result["home_goals"], result["away_goals"], fixture_id])
        if i % 100 == 0 or i == len(rows):
            print(f"  [{i}/{len(rows)}] corregidos={n_fixed} iguales={n_same} sin_marcador={n_skip} error={n_error}", flush=True)
        time.sleep(0.05)
    print(f"\nTotal: corregidos={n_fixed} iguales={n_same} sin_marcador={n_skip} error={n_error}")


def repair_stats(conn, settings, league_ids: tuple, since: str, limit: int | None, dry_run: bool) -> None:
    """Rellena, para partidos YA sincronizados, cualquier fila de
    fixture_statistics que la corrida original de este script se haya
    perdido (hallazgo 2026-11-02: solo guardaba corners/tarjetas). Nunca
    pisa una fila existente, solo agrega las que falten -- repetible."""
    placeholders = ",".join("?" * len(league_ids))
    rows = conn.execute(
        f"""
        SELECT fixture_id FROM fixtures
        WHERE league_id IN ({placeholders}) AND home_goals IS NOT NULL AND starting_at >= ? AND starting_at < now()
        ORDER BY starting_at
        """,
        list(league_ids) + [since],
    ).fetchall()
    fixture_ids = [r[0] for r in rows]
    if limit:
        fixture_ids = fixture_ids[:limit]
    print(f"Partidos a revisar desde {since}: {len(fixture_ids)}{' (dry-run)' if dry_run else ''}")
    n_added = n_error = 0
    for i, fixture_id in enumerate(fixture_ids, 1):
        try:
            result = fetch_result(settings, fixture_id)
        except Exception as exc:  # noqa: BLE001 -- loguear y seguir con el resto
            print(f"  fixture {fixture_id}: ERROR {exc}")
            n_error += 1
            continue
        if result is None:
            continue
        for type_id, location, value in result["stats"]:
            exists = conn.execute(
                "SELECT 1 FROM fixture_statistics WHERE fixture_id=? AND type_id=? AND location=?",
                [fixture_id, type_id, location],
            ).fetchone()
            if not exists:
                n_added += 1
                if not dry_run:
                    conn.execute(
                        "INSERT INTO fixture_statistics (fixture_id, type_id, location, value, value_source) VALUES (?, ?, ?, ?, 'explicit')",
                        [fixture_id, type_id, location, value],
                    )
        if i % 100 == 0 or i == len(fixture_ids):
            print(f"  [{i}/{len(fixture_ids)}] filas_agregadas={n_added} error={n_error}", flush=True)
        time.sleep(0.05)
    print(f"\nTotal: filas_agregadas={n_added} error={n_error}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--repair-goals-since", metavar="AAAA-MM-DD",
                        help="re-descarga partidos YA sincronizados desde esa fecha y corrige solo los goles "
                             "(formato nuevo de `scores`, ver features.targets.regulation_goals)")
    parser.add_argument("--repair-stats-since", metavar="AAAA-MM-DD",
                        help="re-descarga partidos YA sincronizados desde esa fecha y agrega las filas de "
                             "fixture_statistics que falten (type_id distinto de corners/tarjetas, ver "
                             "hallazgo 2026-11-02 -- este script solo guardaba esas dos familias)")
    args = parser.parse_args()

    settings = load_settings()
    league_ids = tuple(LEAGUE_REGISTRY.keys())
    placeholders = ",".join("?" * len(league_ids))

    conn = duckdb.connect(str(DB_PATH), read_only=False)
    if args.repair_goals_since:
        repair_goals(conn, settings, league_ids, args.repair_goals_since, args.limit, args.dry_run)
        conn.close()
        return
    if args.repair_stats_since:
        repair_stats(conn, settings, league_ids, args.repair_stats_since, args.limit, args.dry_run)
        conn.close()
        return
    pending = conn.execute(
        f"""
        SELECT fixture_id FROM fixtures
        WHERE league_id IN ({placeholders}) AND home_goals IS NULL AND starting_at < now()
        ORDER BY starting_at
        """,
        list(league_ids),
    ).fetchall()
    pending_ids = [r[0] for r in pending]
    if args.limit:
        pending_ids = pending_ids[: args.limit]

    print(f"Partidos pendientes de sincronizar: {len(pending_ids)}")

    n_synced, n_skipped_no_score, n_error = 0, 0, 0
    for i, fixture_id in enumerate(pending_ids, 1):
        try:
            result = fetch_result(settings, fixture_id)
        except Exception as exc:  # noqa: BLE001 -- loguear y seguir con el resto
            print(f"  [{i}/{len(pending_ids)}] fixture {fixture_id}: ERROR {exc}")
            n_error += 1
            continue
        if result is None:
            n_skipped_no_score += 1
            continue

        if not args.dry_run:
            conn.execute(
                "UPDATE fixtures SET home_goals = ?, away_goals = ?, state_short_name = ? WHERE fixture_id = ?",
                [result["home_goals"], result["away_goals"], result["state_short_name"], fixture_id],
            )
            for type_id, location, value in result["stats"]:
                exists = conn.execute(
                    "SELECT 1 FROM fixture_statistics WHERE fixture_id=? AND type_id=? AND location=?",
                    [fixture_id, type_id, location],
                ).fetchone()
                if not exists:
                    conn.execute(
                        "INSERT INTO fixture_statistics (fixture_id, type_id, location, value, value_source) VALUES (?, ?, ?, ?, 'explicit')",
                        [fixture_id, type_id, location, value],
                    )
        n_synced += 1
        if i % 50 == 0 or i == len(pending_ids):
            print(f"  [{i}/{len(pending_ids)}] sincronizados={n_synced} sin_marcador_aun={n_skipped_no_score} error={n_error}")
        time.sleep(0.05)  # cortesia, no hay rate limiter dedicado en este script

    conn.close()
    print(f"\nTotal: sincronizados={n_synced} sin_marcador_aun={n_skipped_no_score} error={n_error}")


if __name__ == "__main__":
    main()
