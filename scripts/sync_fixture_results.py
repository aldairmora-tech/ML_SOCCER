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
fixture_statistics (todos los type_id que trae la API) por separado para que
features/corners_target.py y features/targets.py (que exigen
value_source='explicit' por tipo) los acepten como validos, mas alineaciones,
eventos, arbitro y DTs.

Uso:
    python scripts/sync_fixture_results.py [--limit N] [--dry-run]
    python -m scripts.sync_fixture_results --repair-details-since 2026-09-01 --dry-run

Antes de sincronizar compara el calendario de la API con la base y agrega los
partidos terminados que falten. ingest_fixtures_for_date solo carga los dias en
que se corre: asi faltaron 1,076 partidos del 5-sep al 27-oct de 2026 sin ningun
error (hallazgo 2026-11-05). Nunca pisa una fila existente. Si el proceso estuvo
parado mas de CATCHUP_DAYS, usa --catchup-days con los dias necesarios.
"""

import argparse
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import duckdb
import httpx

from features.targets import regulation_goals
from ingest.config import load_settings
from ingest.normalize import deduplicate_event_rows
from scripts.fixture_calendar import fetch_calendar, partidos_ausentes
from scripts.predict_per_league import SYNCED_LEAGUE_IDS
from scripts.settle_picks import FINAL_STATES

REPO_ROOT = Path(__file__).resolve().parents[1]
DB_PATH = REPO_ROOT / "data" / "football.duckdb"

CATCHUP_DAYS = 45
CATCHUP_INCLUDE = "state;participants;referees;season"

CORNERS_TYPE_ID = 34
REDCARDS_TYPE_ID = 83
YELLOWCARDS_TYPE_ID = 84
MINUTES_PLAYED_TYPE_ID = 119
MAIN_REFEREE_TYPE_ID = 6  # igual que scripts/ingest_fixtures_for_date.py

FETCH_INCLUDE = "state;scores;statistics;lineups.details;events;referees.referee;coaches"


def parse_details(data: dict, fixture_id: int) -> dict:
    """Alineaciones, eventos, arbitro y DTs de la respuesta de la API.

    Hallazgo 2026-11-04: este script solo pedia marcador y estadisticas, asi
    que desde septiembre 2026 los partidos sincronizados por este camino
    quedaron sin esos datos (eventos 0%, alineaciones 8%, arbitro 44% en
    octubre), aunque la API si los trae. Faltar no da error: las features de
    XI y de arbitro caen a su valor por defecto.
    """
    lineups = []
    for row in data.get("lineups") or []:
        minutes = next((d["data"].get("value") for d in row.get("details") or [] if d.get("type_id") == MINUTES_PLAYED_TYPE_ID), None)
        lineups.append((row["id"], fixture_id, row.get("team_id"), row.get("player_id"), row.get("player_name"),
                        row.get("formation_position"), row.get("type_id"), minutes))
    events = deduplicate_event_rows([
        {"event_id": e["id"], "fixture_id": fixture_id, "type_id": e.get("type_id"), "minute": e.get("minute"),
         "participant_id": e.get("participant_id"), "player_name": e.get("player_name")}
        for e in data.get("events") or []
    ])
    main_referee = next((r for r in data.get("referees") or [] if r.get("type_id") == MAIN_REFEREE_TYPE_ID), None)
    coaches = [(fixture_id, (c.get("meta") or {}).get("participant_id"), c.get("id"), c.get("name")) for c in data.get("coaches") or []]
    return {"lineups": lineups, "events": events, "referee": main_referee, "coaches": coaches}


def save_details(conn, fixture_id: int, details: dict, dry_run: bool = False) -> dict:
    """Guarda solo lo que falta y nunca pisa lo existente -- repetible. Devuelve
    cuanto agregaria o agrego de cada fuente."""
    added = {"lineups": 0, "events": 0, "referee": 0, "coaches": 0}

    def _empty(table: str) -> bool:
        return conn.execute(f"SELECT 1 FROM {table} WHERE fixture_id = ? LIMIT 1", [fixture_id]).fetchone() is None

    if details["lineups"] and _empty("lineups"):
        added["lineups"] = len(details["lineups"])
        if not dry_run:
            conn.executemany(
                "INSERT INTO lineups (lineup_id, fixture_id, team_id, player_id, player_name, formation_position, type_id, minutes_played) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                details["lineups"],
            )
    if details["events"] and _empty("events"):
        added["events"] = len(details["events"])
        if not dry_run:
            conn.executemany(
                "INSERT INTO events (event_id, fixture_id, type_id, minute, participant_id, player_name) VALUES (?, ?, ?, ?, ?, ?)",
                [[e["event_id"], e["fixture_id"], e["type_id"], e["minute"], e["participant_id"], e["player_name"]] for e in details["events"]],
            )
    if details["coaches"] and _empty("fixture_coaches"):
        added["coaches"] = len(details["coaches"])
        if not dry_run:
            conn.executemany("INSERT INTO fixture_coaches (fixture_id, team_id, coach_id, coach_name) VALUES (?, ?, ?, ?)", details["coaches"])

    referee = details["referee"]
    current = conn.execute("SELECT referee_id FROM fixtures WHERE fixture_id = ?", [fixture_id]).fetchone()
    if referee and current and current[0] is None:
        added["referee"] = 1
        if not dry_run:
            conn.execute("UPDATE fixtures SET referee_id = ? WHERE fixture_id = ?", [referee["referee_id"], fixture_id])
            # Sin fila en `referees` la feature no encuentra su canonical y lo
            # trataria como arbitro desconocido.
            if conn.execute("SELECT 1 FROM referees WHERE referee_id = ?", [referee["referee_id"]]).fetchone() is None:
                info = referee.get("referee") or {}
                conn.execute(
                    "INSERT INTO referees (referee_id, name, country_id, canonical_referee_id) VALUES (?, ?, ?, ?)",
                    [referee["referee_id"], info.get("name"), info.get("country_id"), referee["referee_id"]],
                )
    return added


def fetch_result(settings, fixture_id: int) -> dict | None:
    r = httpx.get(
        settings.base_url + f"football/fixtures/{fixture_id}",
        params={"api_token": settings.api_token, "include": FETCH_INCLUDE},
        timeout=30,
    )
    r.raise_for_status()
    data = r.json().get("data", {})
    state_short = (data.get("state") or {}).get("short_name")
    if state_short not in FINAL_STATES:
        return None  # en juego/POST: su marcador parcial no debe quedar guardado como final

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
        "details": parse_details(data, fixture_id),
    }


def repair_goals(conn, settings, league_ids: tuple, since: str, limit: int | None, dry_run: bool) -> None:
    placeholders = ",".join("?" * len(league_ids))
    rows = conn.execute(
        f"""
        SELECT fixture_id, home_goals, away_goals FROM fixtures
        WHERE league_id IN ({placeholders}) AND home_goals IS NOT NULL AND starting_at >= ? AND starting_at < (now() AT TIME ZONE 'UTC')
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
        WHERE league_id IN ({placeholders}) AND home_goals IS NOT NULL AND starting_at >= ? AND starting_at < (now() AT TIME ZONE 'UTC')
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


def repair_details(conn, settings, league_ids: tuple, since: str, limit: int | None, dry_run: bool) -> None:
    """Rellena alineaciones, eventos, arbitro y DTs de partidos YA finalizados
    a los que les falte alguno (hallazgo 2026-11-04, ver parse_details). Nunca
    pisa lo existente -- repetible."""
    placeholders = ",".join("?" * len(league_ids))
    rows = conn.execute(
        f"""
        SELECT fixture_id FROM fixtures f
        WHERE league_id IN ({placeholders}) AND state_short_name IN ('FT', 'FTP', 'AET') AND starting_at >= ? AND starting_at < (now() AT TIME ZONE 'UTC')
          AND (referee_id IS NULL
               OR NOT EXISTS (SELECT 1 FROM lineups l WHERE l.fixture_id = f.fixture_id)
               OR NOT EXISTS (SELECT 1 FROM events e WHERE e.fixture_id = f.fixture_id)
               OR NOT EXISTS (SELECT 1 FROM fixture_coaches c WHERE c.fixture_id = f.fixture_id))
        ORDER BY starting_at
        """,
        list(league_ids) + [since],
    ).fetchall()
    fixture_ids = [r[0] for r in rows]
    if limit:
        fixture_ids = fixture_ids[:limit]
    print(f"Partidos a revisar desde {since}: {len(fixture_ids)}{' (dry-run)' if dry_run else ''}")
    totals = {"lineups": 0, "events": 0, "referee": 0, "coaches": 0}
    n_error = 0
    for i, fixture_id in enumerate(fixture_ids, 1):
        try:
            result = fetch_result(settings, fixture_id)
        except Exception as exc:  # noqa: BLE001 -- loguear y seguir con el resto
            print(f"  fixture {fixture_id}: ERROR {type(exc).__name__}")
            n_error += 1
            continue
        if result is not None:
            for source, n in save_details(conn, fixture_id, result["details"], dry_run).items():
                totals[source] += n
        if i % 100 == 0 or i == len(fixture_ids):
            print(f"  [{i}/{len(fixture_ids)}] agregados={totals} error={n_error}", flush=True)
        time.sleep(0.05)
    print(f"\nTotal: agregados={totals} error={n_error}")


def insert_missing_fixture(conn, fx: dict) -> bool:
    """Agrega un partido terminado con goles NULL, para que el sync lo complete.
    False si la API no trae los dos equipos. Registra equipo y temporada nuevos:
    load_clean_fixtures hace JOIN con seasons y sin la fila lo descartaria sin avisar."""
    participants = fx.get("participants") or []
    home = next((p for p in participants if (p.get("meta") or {}).get("location") == "home"), None)
    away = next((p for p in participants if (p.get("meta") or {}).get("location") == "away"), None)
    if home is None or away is None or fx.get("placeholder"):
        return False
    for team in (home, away):
        if not conn.execute("SELECT 1 FROM teams WHERE team_id = ?", [team["id"]]).fetchone():
            conn.execute("INSERT INTO teams (team_id, name, venue_id) VALUES (?, ?, ?)",
                         [team["id"], team.get("name"), team.get("venue_id")])
    season = fx.get("season") or {}
    if season and not conn.execute("SELECT 1 FROM seasons WHERE season_id = ?", [fx.get("season_id")]).fetchone():
        conn.execute("INSERT INTO seasons (season_id, league_id, name, starting_at, ending_at, finished) VALUES (?, ?, ?, ?, ?, ?)",
                     [fx.get("season_id"), fx.get("league_id"), season.get("name"), season.get("starting_at"),
                      season.get("ending_at"), season.get("finished")])
    referee_id = next((r["referee_id"] for r in fx.get("referees") or [] if r.get("type_id") == MAIN_REFEREE_TYPE_ID), None)
    conn.execute(
        "INSERT INTO fixtures (fixture_id, league_id, season_id, starting_at, home_team_id, away_team_id, "
        "home_goals, away_goals, state_short_name, referee_id, venue_id, aggregate_id, is_second_leg, "
        "neutral_venue, has_odds) VALUES (?, ?, ?, ?, ?, ?, NULL, NULL, ?, ?, ?, ?, FALSE, FALSE, ?)",
        [fx["id"], fx.get("league_id"), fx.get("season_id"), fx.get("starting_at"), home["id"], away["id"],
         fx["state"]["short_name"], referee_id, fx.get("venue_id"), fx.get("aggregate_id"), bool(fx.get("has_odds"))],
    )
    return True


def catch_up_missing_fixtures(conn, settings, league_ids: tuple, days: int, dry_run: bool) -> int:
    """Carga los partidos terminados de los ultimos `days` dias que la base no
    tiene. Un fallo de la API no frena el sync: lo avisa y sigue."""
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    since = now - timedelta(days=days)
    try:
        rows = fetch_calendar(settings, since.date(), now.date(), league_ids, include=CATCHUP_INCLUDE)
    except (httpx.HTTPError, ValueError) as exc:
        print(f"ADVERTENCIA: no se pudo revisar el calendario ({type(exc).__name__}); pueden faltar partidos.")
        return 0
    # Toda la tabla, sin filtrar por fecha: un partido reprogramado sigue en la base con su fecha vieja.
    known = {r[0] for r in conn.execute("SELECT fixture_id FROM fixtures").fetchall()}
    missing = partidos_ausentes(rows, known, set(league_ids), now)
    print(f"Calendario de {days} dias: {len(rows)} partidos en la API, {len(missing)} terminados que faltan en la base"
          f"{' (dry-run)' if dry_run else ''}")
    if dry_run or not missing:
        return len(missing)
    added = sum(insert_missing_fixture(conn, fx) for fx in missing)
    if added < len(missing):
        print(f"ADVERTENCIA: {len(missing) - added} partidos sin equipos en la API, omitidos.")
    return added


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--catchup-days", type=int, default=CATCHUP_DAYS,
                        help="dias de calendario a comparar con la API antes de sincronizar (0 lo desactiva)")
    parser.add_argument("--repair-goals-since", metavar="AAAA-MM-DD",
                        help="re-descarga partidos YA sincronizados desde esa fecha y corrige solo los goles "
                             "(formato nuevo de `scores`, ver features.targets.regulation_goals)")
    parser.add_argument("--repair-stats-since", metavar="AAAA-MM-DD",
                        help="re-descarga partidos YA sincronizados desde esa fecha y agrega las filas de "
                             "fixture_statistics que falten (type_id distinto de corners/tarjetas, ver "
                             "hallazgo 2026-11-02 -- este script solo guardaba esas dos familias)")
    parser.add_argument("--repair-details-since", metavar="AAAA-MM-DD",
                        help="re-descarga partidos YA finalizados desde esa fecha y agrega las alineaciones, "
                             "eventos, arbitro y DTs que falten (hallazgo 2026-11-04)")
    args = parser.parse_args()

    settings = load_settings()
    league_ids = SYNCED_LEAGUE_IDS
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
    if args.repair_details_since:
        repair_details(conn, settings, league_ids, args.repair_details_since, args.limit, args.dry_run)
        conn.close()
        return
    if args.catchup_days > 0:
        catch_up_missing_fixtures(conn, settings, league_ids, args.catchup_days, args.dry_run)
    pending = conn.execute(
        f"""
        SELECT fixture_id FROM fixtures
        WHERE league_id IN ({placeholders}) AND home_goals IS NULL AND starting_at < (now() AT TIME ZONE 'UTC')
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
            print(f"  [{i}/{len(pending_ids)}] fixture {fixture_id}: ERROR {type(exc).__name__}")  # el mensaje trae la URL con el token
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
            save_details(conn, fixture_id, result["details"])
        n_synced += 1
        if i % 50 == 0 or i == len(pending_ids):
            print(f"  [{i}/{len(pending_ids)}] sincronizados={n_synced} sin_marcador_aun={n_skipped_no_score} error={n_error}")
        time.sleep(0.05)  # cortesia, no hay rate limiter dedicado en este script

    conn.close()
    print(f"\nTotal: sincronizados={n_synced} sin_marcador_aun={n_skipped_no_score} error={n_error}")


if __name__ == "__main__":
    main()
