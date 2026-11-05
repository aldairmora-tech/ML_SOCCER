"""Ingiere fixtures NUEVOS para una fecha dada desde /fixtures/between.

No estaba incluido en el paquete original (ver ALDAIR_README.md): a
diferencia del pipeline de produccion (footyml, proyecto separado),
data/football.duckdb de este experimento no se sincroniza solo. Sin este
paso, scripts/generate_picks_per_league.py y scripts/predict_per_league.py
no tienen fixtures de dias futuros para predecir.

Solo inserta (fixture_id, league_id, season_id, starting_at, home_team_id,
away_team_id, state_short_name, referee_id, has_odds) -- ninguna columna de resultado
(goles, stats) tiene sentido para un partido que todavia no se jugo. Hace
upsert de equipos nuevos en `teams` (team_id, name) si faltan. Restringido
a scripts/predict_per_league.SYNCED_LEAGUE_IDS: las ligas con modelos entrenados
mas la Champions.

Uso:
    python scripts/ingest_fixtures_for_date.py --date 2026-10-24
"""

from __future__ import annotations

import argparse
from pathlib import Path

import duckdb
import httpx

from ingest.config import load_settings
from scripts.lima_day import in_lima_day, utc_dates_for_lima_day
from scripts.predict_per_league import SYNCED_LEAGUE_IDS

REPO_ROOT = Path(__file__).resolve().parents[1]
DB_PATH = REPO_ROOT / "data" / "football.duckdb"


def fetch_fixtures_for_date(settings, date_str: str) -> list[dict]:
    fixtures: list[dict] = []
    page = 1
    while True:
        r = httpx.get(
            settings.base_url + f"football/fixtures/between/{date_str}/{date_str}",
            params={
                "api_token": settings.api_token,
                "include": "participants;state;league;referees",
                "per_page": 50,
                "page": page,
            },
            timeout=30,
        )
        r.raise_for_status()
        payload = r.json()
        fixtures += payload.get("data", [])
        pagination = payload.get("pagination") or {}
        if not pagination.get("has_more"):
            break
        page += 1
    return fixtures


# type_id 6 = arbitro principal en `referees` de SportMonks (7/8 = asistentes,
# 9 = cuarto arbitro). Es el mismo id crudo que guarda fixtures.referee_id en
# el historico, asi que predict_per_league.predict_match lo resuelve a su
# canonical_referee_id sin traduccion extra.
MAIN_REFEREE_TYPE_ID = 6


def main_referee_id(fx: dict) -> int | None:
    """None si el arbitro todavia no fue anunciado (se suele publicar 1-3
    dias antes del partido): re-correr este script mas cerca del partido
    lo completa."""
    return next((r["referee_id"] for r in fx.get("referees") or [] if r.get("type_id") == MAIN_REFEREE_TYPE_ID), None)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", required=True, help="Dia de Lima (AAAA-MM-DD)")
    args = parser.parse_args()

    settings = load_settings()
    league_ids = set(SYNCED_LEAGUE_IDS)

    raw_fixtures = [
        fx for utc_date in utc_dates_for_lima_day(args.date)
        for fx in fetch_fixtures_for_date(settings, utc_date)
        if in_lima_day(fx["starting_at"], args.date)
    ]
    print(f"Fixtures en {args.date} hora de Lima (API, todas las ligas del plan): {len(raw_fixtures)}")

    relevant = [f for f in raw_fixtures if f.get("league_id") in league_ids]
    print(f"De esas, en nuestras {len(league_ids)} ligas sincronizadas: {len(relevant)}\n")

    conn = duckdb.connect(str(DB_PATH))
    inserted = 0
    teams_upserted = 0
    missing_referee = 0
    for fx in relevant:
        participants = fx.get("participants") or []
        home = next((p for p in participants if p.get("meta", {}).get("location") == "home"), None)
        away = next((p for p in participants if p.get("meta", {}).get("location") == "away"), None)
        if home is None or away is None or fx.get("placeholder"):
            print(f"  fixture {fx['id']}: sin participantes completos o placeholder, omitido.")
            continue

        for team in (home, away):
            exists = conn.execute("SELECT 1 FROM teams WHERE team_id = ?", [team["id"]]).fetchone()
            if exists is None:
                conn.execute(
                    "INSERT INTO teams (team_id, name, venue_id) VALUES (?, ?, ?)",
                    [team["id"], team.get("name"), team.get("venue_id")],
                )
                teams_upserted += 1

        state_short = ((fx.get("state") or {}).get("short_name")) or "NS"
        referee_id = main_referee_id(fx)
        conn.execute("DELETE FROM fixtures WHERE fixture_id = ?", [fx["id"]])
        conn.execute(
            "INSERT INTO fixtures (fixture_id, league_id, season_id, starting_at, home_team_id, away_team_id, "
            "home_goals, away_goals, state_short_name, referee_id, venue_id, aggregate_id, is_second_leg, "
            "neutral_venue, has_odds) VALUES (?, ?, ?, ?, ?, ?, NULL, NULL, ?, ?, ?, ?, FALSE, FALSE, ?)",
            [
                fx["id"], fx.get("league_id"), fx.get("season_id"), fx.get("starting_at"),
                home["id"], away["id"], state_short, referee_id, fx.get("venue_id"), fx.get("aggregate_id"),
                bool(fx.get("has_odds")),
            ],
        )
        inserted += 1
        if referee_id is None:
            missing_referee += 1
        print(
            f"  fixture {fx['id']:>10} liga {fx.get('league_id'):>5}  {home.get('name'):<28} vs "
            f"{away.get('name'):<28} {fx.get('starting_at')} [{state_short}] "
            f"arbitro={referee_id if referee_id is not None else 'SIN ANUNCIAR'}"
        )

    conn.close()
    print(f"\n{inserted} fixtures insertados/actualizados, {teams_upserted} equipos nuevos agregados.")
    if missing_referee:
        print(
            f"ADVERTENCIA: {missing_referee} fixture(s) sin arbitro anunciado todavia -- sus picks de "
            "tarjetas usaran el valor por defecto (sin arbitro). Re-correr mas cerca del partido."
        )


if __name__ == "__main__":
    main()
