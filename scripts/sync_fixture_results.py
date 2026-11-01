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

    home_goals = regulation[("home", "1ST_HALF")] + regulation[("home", "2ND_HALF")]
    away_goals = regulation[("away", "1ST_HALF")] + regulation[("away", "2ND_HALF")]

    stats = data.get("statistics", [])
    stat_rows = []  # (type_id, location, value)
    for type_id in (CORNERS_TYPE_ID, REDCARDS_TYPE_ID, YELLOWCARDS_TYPE_ID):
        for location in ("home", "away"):
            match = [s for s in stats if s["type_id"] == type_id and s["location"] == location]
            if match and match[0]["data"].get("value") is not None:
                stat_rows.append((type_id, location, match[0]["data"]["value"]))

    return {
        "home_goals": home_goals, "away_goals": away_goals,
        "state_short_name": state_short, "stats": stat_rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    settings = load_settings()
    league_ids = tuple(LEAGUE_REGISTRY.keys())
    placeholders = ",".join("?" * len(league_ids))

    conn = duckdb.connect(str(DB_PATH), read_only=False)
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
