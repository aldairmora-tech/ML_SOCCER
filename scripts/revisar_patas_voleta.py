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
from math import prod
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import duckdb
import httpx

from ingest.config import load_settings
from scripts.build_voletas import (
    DB_PATH, PICKS_LOG_DIR, SINGLE_BOOK_MARKETS, aggregate, fetch_extra_odds, market_prob, normalize_quotes,
)
from features.cards_target import build_cards_target
from scripts.fixture_status import fetch_status
from scripts.predict_per_league import SYNCED_LEAGUE_IDS
from scripts.previa_datos import referee_summary
from scripts.probabilidad_realista import cargar_perfil, probabilidad_realista

GAP_ALERTA = 0.09
MAX_DIAS_SIN_PARTIDO = 21  # solo si la API no responde: mas largo que un paron de selecciones
VENTANA_DIAS = 90
FINAL_STATES = {"FT", "AET", "FTP"}
CUOTA_ALTA = 1.15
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


def tecnico_nuevo(historial: list[int], actual: int | None) -> bool:
    """True si el equipo lleva 3 partidos o menos, contando este, con tecnico distinto al anterior.

    `historial`: ids de sus tecnicos en partidos previos, del mas reciente al mas viejo, sin nulos. Preferencia del
    usuario, no regla validada: en 2021-2026 los debuts no mostraron peor rendimiento.
    """
    if actual is not None:
        # Un suplente de un partido (sancion del titular) no hace nuevo al tecnico que ya estaba antes.
        return any(c != actual for c in historial[:3]) and actual not in historial[3:]
    return len(set(historial[:3])) > 1


def cuota_muy_alta(cuota: float | None, p_ajustada: float) -> bool:
    """La cuota paga 15% o mas sobre la minima. Baja el acierto, no el ROI (scripts/experiment_factores_voleta.py)."""
    return cuota is not None and cuota * p_ajustada >= CUOTA_ALTA


def corners_over_final(leg: dict, ronda: dict | None) -> bool | None:
    """Mas corners en las ultimas 3 rondas. None si no se conoce la ronda."""
    if leg["mercado"] != "corners_total" or leg["seleccion"] != "over":
        return False
    return None if ronda is None else ronda["ronda"] >= ronda["total"] - 2


def cargar_rondas() -> dict[int, dict]:
    path = PICKS_LOG_DIR / "rondas_historicas.json"
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return {int(fid): {"ronda": v[2], "total": v[3]} for s in data["temporadas"].values() for fid, v in s["fixtures"].items()}


def fetch_tecnicos(settings, fixture_id: int) -> dict[int, int]:
    """Tecnico de cada equipo en el partido, segun la API. Vacio si no esta publicado."""
    try:
        r = httpx.get(settings.base_url + f"football/fixtures/{fixture_id}", params={"api_token": settings.api_token, "include": "coaches"}, timeout=40)
        r.raise_for_status()
    except httpx.HTTPError:
        return {}
    return {c["meta"]["participant_id"]: c["id"] for c in r.json().get("data", {}).get("coaches", []) if (c.get("meta") or {}).get("participant_id")}


def historial_tecnicos(conn, team_id: int, kickoff: datetime) -> list[int]:
    rows = conn.execute(
        "SELECT c.coach_id FROM fixture_coaches c JOIN fixtures f USING (fixture_id) "
        "WHERE c.team_id = ? AND f.home_goals IS NOT NULL AND f.starting_at < ? ORDER BY f.starting_at DESC LIMIT 10",
        [team_id, kickoff],
    ).fetchall()
    return [r[0] for r in rows]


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
            # La API filtra por dia: sin el limite inferior, un partido del dia de inicio anterior a esa hora
            # queda fuera de la consulta a la base y sale como faltante.
            in_window = f"{start:%Y-%m-%d %H:%M:%S}" <= fx["starting_at"] < f"{until:%Y-%m-%d %H:%M:%S}"
            if finished and fx.get("league_id") in SYNCED_LEAGUE_IDS and in_window:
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
    statuses = fetch_status(settings, args.date, {p["league_id"] for v in voletas for p in v["patas"]})
    referees = {fid: s["arbitro"] for fid, s in (statuses or {}).items()}
    card_rows = build_cards_target(conn) if any(p["mercado"] == "cards_total" for v in voletas for p in v["patas"]) else None
    teams: dict[int, dict] = {}
    report, n_mercado, n_datos, n_sin = [], 0, 0, 0
    rondas = cargar_rondas()
    perfil = cargar_perfil()
    for voleta in voletas:
        for leg in voleta["patas"]:
            found = conn.execute(
                "SELECT home_team_id, away_team_id, starting_at FROM fixtures WHERE fixture_id = ?", [leg["fixture_id"]]
            ).fetchall()
            market = review_market(leg, fetch_extra_odds(leg["fixture_id"], 1.0) or [])
            arbitro = None
            if leg["mercado"] == "cards_total":
                when = found[0][2] if found else datetime.now()
                arbitro = referee_summary(conn, (referees or {}).get(leg["fixture_id"]), leg.get("league_id"), when, [leg["linea"]], card_rows)
            problems, dt_nuevo = [], []
            if found:
                home, away, kickoff = found[0]
                tecnicos = fetch_tecnicos(settings, leg["fixture_id"])
                dt_nuevo = [t for t in (home, away) if tecnico_nuevo(historial_tecnicos(conn, t, kickoff), tecnicos.get(t))]
                for team_id in (home, away):
                    if team_id not in teams:
                        teams[team_id] = review_team(conn, settings, team_id, kickoff)
                    if teams[team_id]["alerta"]:
                        problems.append(teams[team_id])
            alerta_datos = not found or bool(problems)
            cuota_alta = cuota_muy_alta(market["cuota_mercado"], leg["p_ajustada"])
            corners_final = corners_over_final(leg, rondas.get(leg["fixture_id"]))
            n_mercado += market["alerta"] is True
            n_sin += market["alerta"] is None
            n_datos += alerta_datos
            report.append({"voleta": voleta["id"], "fixture_id": leg["fixture_id"], "partido": leg["partido"],
                           "texto": leg["texto"], "p_ajustada": leg["p_ajustada"], "cuota_minima": leg.get("cuota_minima"),
                           **market, "p_realista": probabilidad_realista(leg["mercado"], leg["seleccion"], leg.get("p_modelo", leg["p_ajustada"]), market["p_mercado"], perfil),
                           "arbitro": arbitro, "alerta_datos": alerta_datos, "equipos_con_problema": problems,
                           "tecnico_nuevo": dt_nuevo, "cuota_alta": cuota_alta, "corners_over_final": corners_final})

            brecha = "   s/d" if market["brecha"] is None else f"{market['brecha'] * 100:+5.1f}p"
            p_mkt = "  s/d" if market["p_mercado"] is None else f"{market['p_mercado'] * 100:4.1f}%"
            cuota = "  s/d" if market["cuota_mercado"] is None else f"{market['cuota_mercado']:5.2f}"
            flags = " ".join(f for f, on in (("MERCADO", market["alerta"]), ("DATOS", alerta_datos),
                                             ("SIN-MERCADO", market["alerta"] is None), ("TECNICO-NUEVO", bool(dt_nuevo)),
                                             ("CUOTA-ALTA", cuota_alta), ("CORNERS-FINAL", corners_final is True),
                                             ("RONDA-SIN-DATO", corners_final is None)) if on)
            print(f"{voleta['id']:8} {leg['partido'][:34]:34} {leg['texto'][:24]:24} aj {leg['p_ajustada'] * 100:4.1f}% "
                  f"mkt {p_mkt} {brecha} cuota {cuota} {flags}")
            if arbitro:
                if not arbitro["anunciado"]:
                    print("    arbitro: sin anunciar o sin consultar")
                else:
                    alto = " ARBITRO-ALTO" if arbitro.get("arbitro_alto") else ""
                    print(f"    arbitro {arbitro['nombre']}: media {arbitro.get('media')} en {arbitro['n']} partidos, liga {arbitro.get('media_liga')}, "
                          f"bajo la linea {arbitro['lineas'].get(str(leg['linea']))}, tasa {arbitro.get('diferencia_tasa')} sobre la liga{alto}")
            for team in problems:
                print(f"    equipo {team['team_id']}: faltan {team['faltantes']} | mayor hueco {team['mayor_hueco_dias']} dias {team['detalle']}")
    conn.close()

    # Lo que la voleta tiene segun el mercado, contra lo que su cuota total necesita para no perder.
    for voleta in voletas:
        filas = [r for r in report if r["voleta"] == voleta["id"]]
        if filas and all(r["p_mercado"] and r["cuota_mercado"] for r in filas):
            p_mercado = float(prod(r["p_mercado"] for r in filas))
            necesita = 1 / float(prod(r["cuota_mercado"] for r in filas))
            realista = float(prod(r["p_realista"] for r in filas)) if all(r["p_realista"] for r in filas) else None
            texto_realista = f" realista {realista * 100:4.1f}%" if realista else ""
            print(f"{voleta['id']:8} mercado {p_mercado * 100:4.1f}%{texto_realista} necesita {necesita * 100:4.1f}%" + (" NO LLEGA" if p_mercado < necesita else ""))

    print(f"\n{len(report)} patas: {n_mercado} con alerta de mercado, {n_datos} con alerta de datos, {n_sin} sin cotizacion para comparar.")
    out = PICKS_LOG_DIR / f"voletas_revision_{args.date}.json"
    out.write_text(json.dumps({"fecha": args.date, "gap_alerta": GAP_ALERTA, "patas": report}, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Guardado en {out}")


if __name__ == "__main__":
    main()
