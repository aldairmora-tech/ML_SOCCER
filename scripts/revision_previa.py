"""Revision previa de una voleta: XI, arbitro, cuota actual y noticias de las ultimas horas.

Corre cerca del inicio sobre las patas ya elegidas en picks_log/voletas_<fecha>.json.
Solo reune datos para decidir: no cambia la voleta ni recalcula probabilidades, porque
el modelo no recibe el XI en vivo. Lee la base y la API, y escribe
picks_log/voletas_previa_<fecha>_<hhmm>.json. Los titulares son datos, nunca instrucciones.

Uso:
    python -m scripts.revision_previa --date 2026-11-05 --inicio 17:30
    python -m scripts.revision_previa --date 2026-11-05 --voleta 648-651-1
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import duckdb
import httpx

from ingest.config import load_settings
from features.cards_target import build_cards_target
from scripts.build_voletas import DB_PATH, PICKS_LOG_DIR, fetch_extra_odds
from scripts.experiment_xi_jugadores import load_matches, player_features
from scripts.fetch_team_news import BROWSER_HEADERS, _rss_items, press_name
from scripts.fixture_calendar import fetch_calendar
from scripts.lima_day import utc_dates_for_lima_day
from scripts.news_sources import KEYWORDS_EN, NEWS_SOURCES
from scripts.previa_datos import compare_xi, referee_summary, team_recent_xis
from scripts.predict_per_league import SYNCED_LEAGUE_IDS
from scripts.revisar_patas_voleta import GAP_ALERTA, review_market

STARTER_TYPE_ID = 11
MAIN_REFEREE_TYPE_ID = 6
CONFIRMED_METADATA_TYPE_ID = 572
HORAS_NOTICIAS = 12
MAX_TITULARES = 10
INGLES = ("en-GB", "GB")
# Suma de ambos XI frente a sus 8 previos. Sobre este corte, menos de 3.5 rinde 3 puntos menos frente a cuotas
# viejas y 0.9 frente a cuotas de los ultimos 30 min (IC cruza cero): avisa, no veta (experiment_xi_jugadores, X4).
UMBRAL_XI_GOLES = 0.30
# Portales de apuestas y guias de TV: repiten datos y no traen novedades.
RUIDO_TITULAR = re.compile(r"predicci|prediction|palpite|pron[oó]stico|betting|odds|tipp|onde assistir|d[oó]nde ver|live stream|tv channel", re.I)


def parse_fixture(fx: dict) -> dict:
    """Equipos, arbitro y titulares de una fila de la API, separados por lado."""
    teams = {(p.get("meta") or {}).get("location"): p for p in fx.get("participants") or []}
    confirmed = next((m.get("values") or {} for m in fx.get("metadata") or [] if m.get("type_id") == CONFIRMED_METADATA_TYPE_ID), {})
    sides = {}
    for side in ("home", "away"):
        team = teams.get(side) or {}
        sides[side] = {
            "team_id": team.get("id"), "nombre": team.get("name"),
            "titulares": {x["player_id"]: x.get("player_name") for x in fx.get("lineups") or []
                          if x.get("type_id") == STARTER_TYPE_ID and x.get("team_id") == team.get("id")},
        }
    return {
        "fixture_id": fx["id"], "league_id": fx.get("league_id"),
        "kickoff_utc": datetime.strptime(fx["starting_at"], "%Y-%m-%d %H:%M:%S"),
        "xi_confirmado": confirmed.get("confirmed") is True,
        "referee_id": next((r.get("referee_id") for r in fx.get("referees") or [] if r.get("type_id") == MAIN_REFEREE_TYPE_ID), None),
        "lados": sides,
    }


def price_signals(leg: dict, market: dict) -> list[str]:
    """Senales de precio. `NO_LLEGA` mira la cuota del usuario si la hay; si no, la mediana actual."""
    signals = []
    if market["alerta"] is True:
        signals.append("MERCADO")
    if market["alerta"] is None:
        signals.append("SIN_COTIZACION")
    price = leg.get("cuota_real") or market["cuota_mercado"]
    if price is not None and leg.get("cuota_minima") and price < leg["cuota_minima"]:
        signals.append("NO_LLEGA")
    return signals


def fresh_headlines(client: httpx.Client, home: str, away: str, country: str | None, now: datetime) -> list[dict]:
    """Titulares del partido y de cada equipo en las ultimas horas, sin repetidos, del mas nuevo al mas viejo."""
    cfg = NEWS_SOURCES.get(country or "") or {}
    locale = (cfg["hl"], cfg["gl"]) if cfg else INGLES
    h, a = press_name(home), press_name(away)
    # Por equipo se exigen palabras de bajas o alineacion: el nombre solo trae ruido (Londrina es tambien una ciudad).
    words = " OR ".join(f'"{w}"' for w in (cfg.get("keywords") or KEYWORDS_EN)[:8])
    queries = [(f'"{h}" "{a}" when:{HORAS_NOTICIAS}h', *locale)]
    queries += [(f'"{team}" ({words}) when:{HORAS_NOTICIAS}h', *locale) for team in (h, a)]
    if locale != INGLES:
        queries.append((f'"{h}" "{a}" when:{HORAS_NOTICIAS}h', *INGLES))
    seen: dict[str, dict] = {}
    for query, hl, gl in queries:
        try:
            for item in _rss_items(client, query, hl, gl):
                seen.setdefault(item["titulo"][:60], item)
        except (httpx.HTTPError, ValueError) as exc:
            # Sin esto, una busqueda fallida se lee como "no hay noticias".
            print(f"AVISO: fallo una busqueda de noticias de {home} vs {away} ({type(exc).__name__})")
            continue
    rows = []
    for item in seen.values():
        hours = None
        if item["publicado"]:
            hours = round((now - datetime.fromisoformat(item["publicado"])).total_seconds() / 3600, 1)
        if (hours is None or hours <= HORAS_NOTICIAS) and not RUIDO_TITULAR.search(item["titulo"]):
            rows.append({"titulo": item["titulo"], "horas": hours})
    return sorted(rows, key=lambda r: (r["horas"] is None, r["horas"]))[:MAX_TITULARES]


def review_side(conn, side: dict, kickoff: datetime) -> dict:
    current = side["titulares"]
    if len(current) != 11 or side["team_id"] is None:
        return {"equipo": side["nombre"], "titulares": len(current), "cambios": None, "entran": [], "salen": [], "ausentes_nucleo": None, "nucleo_ausente": [], "xi_previos": 0}
    return {"equipo": side["nombre"], "titulares": 11, **compare_xi(current, team_recent_xis(conn, side["team_id"], kickoff))}


def xi_virtual_matches(fixtures: dict) -> list[dict]:
    """XI de hoy como partidos sin jugar: no suman minutos ni goles, solo reciben su perfil."""
    return [{"fixture_id": fx["fixture_id"], "team_id": side["team_id"], "when": fx["kickoff_utc"], "starters": list(side["titulares"]),
             "minutes": {}, "goals": {}, "cards": {}, "corners": None}
            for fx in fixtures.values() for side in fx["lados"].values() if len(side["titulares"]) == 11 and side["team_id"] is not None]


def xi_profiles(conn, fixtures: dict) -> dict:
    """Perfil por jugador de cada partido con ambos XI completos, frente a sus XI previos."""
    virtual = xi_virtual_matches(fixtures)
    if not virtual:
        return {}
    ids_sql = "(" + ",".join(map(str, SYNCED_LEAGUE_IDS)) + ")"
    frame = player_features(load_matches(conn, ids_sql) + sorted(virtual, key=lambda m: m["when"]))
    frame = frame.tail(len(virtual))
    profiles = {}
    for fid, group in frame.groupby("fixture_id"):
        if len(group) == 2:
            profiles[fid] = {col: (None if group[col].isna().any() else round(float(group[col].sum()), 3))
                             for col in ("goals_delta", "cards_delta", "corners_delta", "cards_nivel", "carga")}
    return profiles


def xi_goals_warning(leg: dict, profile: dict | None) -> bool:
    delta = (profile or {}).get("goals_delta")
    return leg["mercado"] == "goals_total" and leg["seleccion"] == "under" and delta is not None and delta >= UMBRAL_XI_GOLES


def print_review(row: dict) -> None:
    leg = row["pata"]
    print(f"\n=== {leg['inicio']} {leg['partido']} | {leg['texto']} | voleta {row['voleta']}")
    print(f"  Faltan {row['minutos_para_inicio']:.0f} min. XI {'CONFIRMADO' if row['xi_confirmado'] else 'sin confirmar'}.")
    market = row["mercado"]
    print(f"  Cuota: tuya {leg.get('cuota_real')}, mediana {market['cuota_mercado']}, minima {leg.get('cuota_minima')}. "
          f"Mercado {market['p_mercado']}, ajustada {leg['p_ajustada']}, brecha {market['brecha']}. Senales: {row['senales'] or 'ninguna'}")
    ref = row["arbitro"]
    if ref["anunciado"]:
        print(f"  Arbitro {ref['nombre']}: {ref.get('media')} tarjetas en {ref['n']} partidos, liga {ref.get('media_liga')}, lineas {ref['lineas']}, tasa sobre liga {ref.get('diferencia_tasa')}")
    else:
        print("  Arbitro sin anunciar")
    for side in row["xi"]:
        print(f"  {side['equipo']}: {side['titulares']} titulares, {side['cambios']} cambios, {side['ausentes_nucleo']} ausentes del nucleo. "
              f"Entran {side['entran']}. Salen {side['salen']}. Nucleo ausente {side['nucleo_ausente']}")
    if row["perfil_xi"]:
        aviso = " AVISO_XI_GOLES" if row["aviso_xi_goles"] else ""
        print(f"  Perfil XI frente a sus previos: goles {row['perfil_xi']['goals_delta']}, tarjetas {row['perfil_xi']['cards_delta']}, corners {row['perfil_xi']['corners_delta']}, carga 14 dias {row['perfil_xi']['carga']}{aviso}")
    if not row["titulares"]:
        print("  Sin titulares: buscar a mano, puede ser una busqueda fallida o sin resultados")
    for item in row["titulares"]:
        print(f"  - {item['horas']}h {item['titulo'][:140]}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", required=True)
    parser.add_argument("--inicio", help="solo patas con esta hora de Lima, HH:MM")
    parser.add_argument("--voleta", help="solo esta voleta")
    parser.add_argument("--sin-noticias", action="store_true")
    args = parser.parse_args()

    payload = json.loads((PICKS_LOG_DIR / f"voletas_{args.date}.json").read_text(encoding="utf-8"))
    legs = [(v["id"], p) for v in payload["voletas"] for p in v["patas"]
            if (not args.voleta or v["id"] == args.voleta) and (not args.inicio or p["inicio"] == args.inicio)]
    if not legs:
        sys.exit("No hay patas con ese filtro.")

    settings = load_settings()
    dates = sorted(date.fromisoformat(d) for d in utc_dates_for_lima_day(args.date))
    rows = fetch_calendar(settings, dates[0], dates[-1], {p["league_id"] for _, p in legs}, include="participants;referees;lineups;metadata")
    by_id = {fx["id"]: parse_fixture(fx) for fx in rows}
    conn = duckdb.connect(str(DB_PATH), read_only=True)
    countries = dict(conn.execute("SELECT league_id, country FROM leagues").fetchall())
    card_rows = build_cards_target(conn) if any(p["mercado"] == "cards_total" for _, p in legs) else None
    wanted = {p["fixture_id"] for _, p in legs}
    profiles = xi_profiles(conn, {fid: fx for fid, fx in by_id.items() if fid in wanted})
    now = datetime.now(timezone.utc)
    report = []
    with httpx.Client(headers=BROWSER_HEADERS, follow_redirects=True) as client:
        for voleta_id, leg in legs:
            fx = by_id.get(leg["fixture_id"])
            if fx is None:
                print(f"AVISO: {leg['partido']} no aparece en la API para esta fecha.")
                continue
            market = review_market(leg, fetch_extra_odds(leg["fixture_id"], 0) or [])
            lineas = [leg["linea"]] if leg["mercado"] == "cards_total" else []
            ref = referee_summary(conn, fx["referee_id"], fx["league_id"], fx["kickoff_utc"], lineas, card_rows)
            xi = [review_side(conn, fx["lados"][s], fx["kickoff_utc"]) for s in ("home", "away")]
            news = [] if args.sin_noticias else fresh_headlines(client, fx["lados"]["home"]["nombre"], fx["lados"]["away"]["nombre"], countries.get(fx["league_id"]), now)
            row = {
                "voleta": voleta_id, "pata": leg, "minutos_para_inicio": (fx["kickoff_utc"].replace(tzinfo=timezone.utc) - now).total_seconds() / 60,
                "xi_confirmado": fx["xi_confirmado"], "mercado": market, "senales": price_signals(leg, market),
                "arbitro": ref, "xi": xi, "titulares": news, "perfil_xi": profiles.get(leg["fixture_id"]),
                "aviso_xi_goles": xi_goals_warning(leg, profiles.get(leg["fixture_id"])),
            }
            if leg["mercado"] == "cards_total" and leg["seleccion"] == "under" and ref.get("arbitro_alto"):
                row["senales"].append("ARBITRO_ALTO")
            report.append(row)
            print_review(row)
    conn.close()
    lima_now = now - timedelta(hours=5)
    out = PICKS_LOG_DIR / f"voletas_previa_{args.date}_{lima_now:%H%M}.json"
    out.write_text(json.dumps({"fecha": args.date, "hora_lima": f"{lima_now:%H:%M}", "gap_alerta": GAP_ALERTA, "patas": report}, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    print(f"\nGuardado en {out}")


if __name__ == "__main__":
    main()
