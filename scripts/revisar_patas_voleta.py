"""Revisa las patas de picks_log/voletas_<fecha>.json antes de publicarlas.

Da dos alertas que el modelo no se puede dar a si mismo:

  - mercado: la probabilidad ajustada supera por GAP_ALERTA o mas a la del
    mercado sin margen. En 24,041 patas de goles (27 ligas, 2021-2026) el
    resultado real siguio al mercado, no al modelo: con mas de 16 puntos de
    distancia, modelo 72%, mercado 52%, real 51%. Quitar esas patas sube el
    acierto, pero no mejora el ROI (dif -0.28 puntos, IC 95% -2.3 a +1.8).
  - datos: la API tiene partidos ya jugados de un equipo que no estan en la
    base. Asi el modelo dio 74% a un under 3.5 de Cardiff-West Ham que con los
    datos completos era 55.6% (hallazgo 2026-11-05: 1,076 partidos ausentes).

Solo lee la base; escribe picks_log/voletas_revision_<fecha>.json.

Uso:
    python -m scripts.revisar_patas_voleta --date 2026-11-05
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import duckdb
import httpx

from ingest.config import load_settings
from scripts.build_voletas import (
    DB_PATH, PICKS_LOG_DIR, SINGLE_BOOK_MARKETS, aggregate, fetch_extra_odds, market_prob, normalize_quotes,
)
from scripts.predict_per_league import SYNCED_LEAGUE_IDS

GAP_ALERTA = 0.09
MAX_DIAS_SIN_PARTIDO = 21  # solo si la API no responde: mas largo que un paron de selecciones
VENTANA_DIAS = 90
FINAL_STATES = {"FT", "AET", "FTP"}
MIN_CASAS = 2


def review_market(leg: dict, rows: list[dict]) -> dict:
    """Compara la pata con el mercado. Sin cotizacion, alerta=None: no se sabe,
    que no es lo mismo que pasar la revision."""
    key = (leg["mercado"], leg["seleccion"], leg.get("linea"))
    agg = {k: a for k, q in normalize_quotes(rows).items()
           if (a := aggregate(q, 1 if k[0] in SINGLE_BOOK_MARKETS else MIN_CASAS))}
    quote = agg.get(key)
    has_base = leg["mercado"] == "dc" and all(("1x2", s, None) in agg for s in ("home", "draw", "away"))
    if quote is None and not has_base:
        return {"p_mercado": None, "cuota_mercado": None, "n_casas": 0, "exacta": False, "brecha": None, "alerta": None}
    p, exacta = market_prob(key, agg)
    brecha = leg["p_ajustada"] - p
    return {
        "p_mercado": round(p, 4), "cuota_mercado": quote["mediana"] if quote else None,
        "n_casas": quote["n_casas"] if quote else None, "exacta": exacta,
        "brecha": round(brecha, 4), "alerta": brecha >= GAP_ALERTA,
    }


def longest_gap_days(dates: list[datetime], until: datetime) -> int:
    """Mayor tramo sin partidos dentro de la ventana, contando hasta `until`."""
    start = until - timedelta(days=VENTANA_DIAS)
    points = [start, *sorted(d for d in dates if start <= d < until), until]
    return max((b - a).days for a, b in zip(points, points[1:]))


def fetch_team_finished(settings, team_id: int, start: datetime, until: datetime) -> dict[int, str]:
    """Partidos terminados del equipo segun la API, en las ligas que sincronizamos."""
    found: dict[int, str] = {}
    page = 1
    while True:
        r = httpx.get(
            settings.base_url + f"football/fixtures/between/{start:%Y-%m-%d}/{until:%Y-%m-%d}/{team_id}",
            params={"api_token": settings.api_token, "include": "state", "per_page": 50, "page": page},
            timeout=40,
        )
        r.raise_for_status()
        payload = r.json()
        for fx in payload.get("data", []):
            finished = (fx.get("state") or {}).get("short_name") in FINAL_STATES
            if finished and fx.get("league_id") in SYNCED_LEAGUE_IDS and fx["starting_at"] < f"{until:%Y-%m-%d %H:%M:%S}":
                found[fx["id"]] = f"{fx['starting_at'][:10]} {fx.get('name', '')}"
        if not (payload.get("pagination") or {}).get("has_more"):
            return found
        page += 1


def review_team(conn, settings, team_id: int, kickoff: datetime) -> dict:
    start = kickoff - timedelta(days=VENTANA_DIAS)
    rows = conn.execute(
        "SELECT fixture_id, starting_at FROM fixtures WHERE (home_team_id = ? OR away_team_id = ?) "
        "AND home_goals IS NOT NULL AND starting_at >= ? AND starting_at < ?",
        [team_id, team_id, start, kickoff],
    ).fetchall()
    gap = longest_gap_days([r[1] for r in rows], kickoff)
    try:
        api = fetch_team_finished(settings, team_id, start, kickoff)
    except httpx.HTTPError as exc:
        return {"team_id": team_id, "faltantes": None, "mayor_hueco_dias": gap, "alerta": gap > MAX_DIAS_SIN_PARTIDO,
                "detalle": f"API no disponible ({type(exc).__name__})"}
    in_db = {r[0] for r in rows}
    missing = [name for fid, name in sorted(api.items(), key=lambda kv: kv[1]) if fid not in in_db]
    return {"team_id": team_id, "faltantes": missing, "mayor_hueco_dias": gap, "alerta": bool(missing), "detalle": ""}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", required=True)
    parser.add_argument("--db", default=str(DB_PATH), help="base a revisar (por defecto la de produccion)")
    args = parser.parse_args()

    path = PICKS_LOG_DIR / f"voletas_{args.date}.json"
    if not path.exists():
        sys.exit(f"No existe {path}")
    voletas = json.loads(path.read_text(encoding="utf-8"))["voletas"]

    settings = load_settings()
    conn = duckdb.connect(args.db, read_only=True)
    teams: dict[int, dict] = {}
    report, n_mercado, n_datos, n_sin = [], 0, 0, 0
    for voleta in voletas:
        for leg in voleta["patas"]:
            found = conn.execute(
                "SELECT home_team_id, away_team_id, starting_at FROM fixtures WHERE fixture_id = ?", [leg["fixture_id"]]
            ).fetchall()
            market = review_market(leg, fetch_extra_odds(leg["fixture_id"], 1.0) or [])
            problems = []
            if found:
                home, away, kickoff = found[0]
                for team_id in (home, away):
                    if team_id not in teams:
                        teams[team_id] = review_team(conn, settings, team_id, kickoff)
                    if teams[team_id]["alerta"]:
                        problems.append(teams[team_id])
            alerta_datos = not found or bool(problems)
            n_mercado += market["alerta"] is True
            n_sin += market["alerta"] is None
            n_datos += alerta_datos
            report.append({"voleta": voleta["id"], "fixture_id": leg["fixture_id"], "partido": leg["partido"],
                           "texto": leg["texto"], "p_ajustada": leg["p_ajustada"], "cuota_minima": leg.get("cuota_minima"),
                           **market, "alerta_datos": alerta_datos, "equipos_con_problema": problems})

            brecha = "   s/d" if market["brecha"] is None else f"{market['brecha'] * 100:+5.1f}p"
            p_mkt = "  s/d" if market["p_mercado"] is None else f"{market['p_mercado'] * 100:4.1f}%"
            cuota = "  s/d" if market["cuota_mercado"] is None else f"{market['cuota_mercado']:5.2f}"
            flags = " ".join(f for f, on in (("MERCADO", market["alerta"]), ("DATOS", alerta_datos),
                                             ("SIN-MERCADO", market["alerta"] is None)) if on)
            print(f"{voleta['id']:8} {leg['partido'][:34]:34} {leg['texto'][:24]:24} aj {leg['p_ajustada'] * 100:4.1f}% "
                  f"mkt {p_mkt} {brecha} cuota {cuota} {flags}")
            for team in problems:
                print(f"    equipo {team['team_id']}: faltan {team['faltantes']} | mayor hueco {team['mayor_hueco_dias']} dias {team['detalle']}")
    conn.close()

    print(f"\n{len(report)} patas: {n_mercado} con alerta de mercado, {n_datos} con alerta de datos, {n_sin} sin cotizacion para comparar.")
    out = PICKS_LOG_DIR / f"voletas_revision_{args.date}.json"
    out.write_text(json.dumps({"fecha": args.date, "gap_alerta": GAP_ALERTA, "patas": report}, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Guardado en {out}")


if __name__ == "__main__":
    main()
