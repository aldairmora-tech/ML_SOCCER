"""Genera predicciones COMPLETAS (todas las lineas: goles/1X2, corners O/U,
tarjetas O/U) para los fixtures NS de una fecha, en las 29 ligas entrenadas
-- a diferencia de scripts/generate_picks_per_league.py, que solo guarda
los candidatos EV>0, este script guarda la prediccion entera de cada
partido (para un entregable tipo "lineas del dia", no solo los picks).

Uso:
    python scripts/generate_full_predictions.py --date 2026-10-24
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path

import duckdb

from scripts.lima_day import lima_day_window
from scripts.predict_per_league import LEAGUE_REGISTRY, predict_match

REPO_ROOT = Path(__file__).resolve().parents[1]
DB_PATH = REPO_ROOT / "data" / "football.duckdb"
PICKS_LOG_DIR = REPO_ROOT / "picks_log"


def load_fixtures(conn, date_str: str, league_ids: list[int]) -> list[dict]:
    placeholders = ",".join("?" * len(league_ids))
    rows = conn.execute(
        f"""
        SELECT f.fixture_id, f.league_id, f.home_team_id, f.away_team_id, f.starting_at,
               th.name, ta.name, f.referee_id
        FROM fixtures f
        LEFT JOIN teams th ON th.team_id = f.home_team_id
        LEFT JOIN teams ta ON ta.team_id = f.away_team_id
        WHERE f.starting_at >= ? AND f.starting_at < ? AND f.state_short_name = 'NS' AND f.league_id IN ({placeholders})
        ORDER BY f.starting_at
        """,
        [*lima_day_window(date_str)] + league_ids,
    ).fetchall()
    return [
        {
            "fixture_id": r[0], "league_id": r[1], "home_team_id": r[2], "away_team_id": r[3],
            "starting_at": r[4], "home_name": r[5] or f"Equipo {r[2]}", "away_name": r[6] or f"Equipo {r[3]}",
            "referee_id": r[7],
        }
        for r in rows
    ]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", required=True, help="Dia de Lima (AAAA-MM-DD)")
    parser.add_argument("--fixture-ids", type=int, nargs="+", default=None,
                        help="Recalcula solo estos partidos y los mezcla en el archivo existente, sin borrar los demas.")
    args = parser.parse_args()

    out_path = PICKS_LOG_DIR / f"predictions_{args.date}.json"
    if args.fixture_ids and not out_path.exists():
        raise SystemExit(f"--fixture-ids requiere un {out_path} ya generado para mezclar.")

    conn = duckdb.connect(str(DB_PATH), read_only=True)
    fixtures = load_fixtures(conn, args.date, sorted(LEAGUE_REGISTRY))
    if args.fixture_ids:
        fixtures = [fx for fx in fixtures if fx["fixture_id"] in set(args.fixture_ids)]
    print(f"Fixtures NS para {args.date}: {len(fixtures)}\n")

    out = []
    for fx in fixtures:
        try:
            pred = predict_match(
                fx["league_id"], fx["home_team_id"], fx["away_team_id"],
                match_date=fx["starting_at"], referee_id=fx["referee_id"],
            )
        except Exception as e:
            print(f"[fixture {fx['fixture_id']}] ERROR al predecir: {str(e)[:200]}")
            continue
        out.append({
            "fixture_id": fx["fixture_id"],
            "league_id": fx["league_id"],
            "starting_at": str(fx["starting_at"]),
            "home_name": fx["home_name"],
            "away_name": fx["away_name"],
            "referee_id": fx["referee_id"],
            "pred": pred,
        })
        print(f"[fixture {fx['fixture_id']}, liga {fx['league_id']}] {fx['home_name']} vs {fx['away_name']} -- OK", flush=True)

    PICKS_LOG_DIR.mkdir(exist_ok=True)
    if args.fixture_ids:
        new_ids = {m["fixture_id"] for m in out}
        out += [m for m in json.loads(out_path.read_text(encoding="utf-8")) if m["fixture_id"] not in new_ids]
    out_path.write_text(json.dumps(out, indent=2, default=str), encoding="utf-8")
    print(f"\n{len(out)} predicciones guardadas en {out_path}")


if __name__ == "__main__":
    main()
