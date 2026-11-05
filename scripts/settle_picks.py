"""Liquida los picks de un picks_log/picks_<fecha>.json contra el
resultado REAL (consultado en vivo a la API de SportMonks, no al
historico local -- los partidos de hoy todavia no estan sincronizados en
`data/football.duckdb`). Calcula el ROI real hacia adelante de ESTE
sistema (29 modelos por liga), que es un numero DISTINTO del ROI negativo
del pipeline original (ver advertencia en scripts/generate_picks_per_league.py):
ese backtest midio un modelo COMPARTIDO entre 32 ligas (un solo booster
pooled), no modelos calibrados por separado por liga como este. No hay
evidencia todavia de que el resultado se repita o no aca -- por eso este
script existe, para medirlo en vez de asumirlo.

Resultado de 90' (sin prorroga, mismo criterio que features/goals_target.py):
suma 1ST_HALF + 2ND_HALF de la respuesta `scores`, NUNCA 'CURRENT' (incluye
prorroga en partidos AET/FTP). Corners = type_id 34, tarjetas = type_id 83
(rojas) + 84 (amarillas), ambos de `statistics`, sumados por `location`.

Un fixture se considera LIQUIDABLE si tiene los 4 registros de marcador
regulares (1ST_HALF + 2ND_HALF, home + away) -- no se asume por state_id
(no disponible en este plan via core/states, ver nota en el codigo). Si
faltan, el fixture se deja pendiente para la proxima corrida.

Un partido jugado mas de MAX_HORAS_APLAZADO despues de la hora que tenia al
generar el pick se anula: queda en void_fixtures, fuera del ROI. Ya no es el
partido que analizo el modelo, y las casas consultadas anulan esas apuestas
en plazos de 12 a 48 horas (fixture 19726038: previsto el 23-oct, jugado el 4-nov).

Uso:
    python scripts/settle_picks.py --date 2026-10-23
"""

import argparse
import json
from datetime import datetime, timedelta
from pathlib import Path

import httpx

from features.targets import regulation_goals
from ingest.config import load_settings

REPO_ROOT = Path(__file__).resolve().parents[1]
PICKS_LOG_DIR = REPO_ROOT / "picks_log"

CORNERS_TYPE_ID = 34
REDCARDS_TYPE_ID = 83
YELLOWCARDS_TYPE_ID = 84

# Estados finales reales (90'+prorroga ya jugados). Un partido POSTPONED o
# suspendido puede traer un marcador 0-0 "de calendario" con los 4 registros
# de scores completos -- sin este chequeo se liquidaba como resultado real
# (hallazgo 2026-11-xx, fixture 19726038: POST 0-0 liquidado como derrota de
# un pick "home" el 23-10-2026).
FINAL_STATES = {"FT", "FTP", "AET"}
MAX_HORAS_APLAZADO = 48


def was_postponed(scheduled: str | None, played: str | None, max_hours: int = MAX_HORAS_APLAZADO) -> bool:
    """True si se jugo mas de max_hours despues de lo previsto. Sin alguna de
    las dos fechas no se puede saber, y el pick se liquida como siempre."""
    if not scheduled or not played:
        return False
    return datetime.fromisoformat(played) - datetime.fromisoformat(scheduled) > timedelta(hours=max_hours)


def fetch_result(settings, fixture_id: int) -> dict | None:
    r = httpx.get(
        settings.base_url + f"football/fixtures/{fixture_id}",
        params={"api_token": settings.api_token, "include": "state;scores;statistics"},
        timeout=30,
    )
    r.raise_for_status()
    data = r.json().get("data", {})

    state_short = (data.get("state") or {}).get("short_name")
    if state_short not in FINAL_STATES:
        return None  # no finalizado (NS/POST/suspendido/en curso) -- no liquidar

    scores = data.get("scores", [])
    regulation = {("home", "1ST_HALF"): None, ("away", "1ST_HALF"): None, ("home", "2ND_HALF"): None, ("away", "2ND_HALF"): None}
    for s in scores:
        key = (s["score"]["participant"], s["description"])
        if key in regulation:
            regulation[key] = s["score"]["goals"]
    if any(v is None for v in regulation.values()):
        return None  # partido todavia no tiene marcador regulation completo -- no liquidar

    home_goals = regulation_goals(scores, "home")
    away_goals = regulation_goals(scores, "away")

    stats = data.get("statistics", [])

    def _sum_stat(type_id: int, location: str) -> int:
        return sum(s["data"]["value"] for s in stats if s["type_id"] == type_id and s["location"] == location and s["data"].get("value") is not None)

    corners_home = _sum_stat(CORNERS_TYPE_ID, "home")
    corners_away = _sum_stat(CORNERS_TYPE_ID, "away")
    cards_home = _sum_stat(REDCARDS_TYPE_ID, "home") + _sum_stat(YELLOWCARDS_TYPE_ID, "home")
    cards_away = _sum_stat(REDCARDS_TYPE_ID, "away") + _sum_stat(YELLOWCARDS_TYPE_ID, "away")
    has_corners = any(s["type_id"] == CORNERS_TYPE_ID for s in stats)
    has_cards = any(s["type_id"] in (REDCARDS_TYPE_ID, YELLOWCARDS_TYPE_ID) for s in stats)

    return {
        "home_goals": home_goals, "away_goals": away_goals,
        "corners_home": corners_home if has_corners else None, "corners_away": corners_away if has_corners else None,
        "cards_home": cards_home if has_cards else None, "cards_away": cards_away if has_cards else None,
        "starting_at": data.get("starting_at"),
    }


def settle_pick(pick: dict, result: dict) -> dict | None:
    """Devuelve el pick con 'ganó'/'profit' agregados, o None si el
    resultado no permite liquidar este pick puntual (ej. sin stats de
    corners/tarjetas todavia, aunque el marcador de goles ya este)."""
    market, seleccion, linea, cuota, stake = pick["market"], pick["seleccion"], pick["linea"], pick["cuota"], pick["stake"] if "stake" in pick else 1.0

    if market == "1X2 (goles)":
        if result["home_goals"] > result["away_goals"]:
            actual = "home"
        elif result["home_goals"] < result["away_goals"]:
            actual = "away"
        else:
            actual = "draw"
        gano = seleccion == actual
    elif market == "Corners Over/Under":
        if result["corners_home"] is None:
            return None
        total = result["corners_home"] + result["corners_away"]
        gano = (total > linea) if seleccion.startswith("Over") else (total < linea)
    elif market == "Cards Over/Under":
        if result["cards_home"] is None:
            return None
        total = result["cards_home"] + result["cards_away"]
        gano = (total > linea) if seleccion.startswith("Over") else (total < linea)
    else:
        return None

    profit = stake * (cuota - 1.0) if gano else -stake
    out = dict(pick)
    out["gano"] = gano
    out["profit"] = profit
    out["resultado_real"] = result
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", required=True)
    args = parser.parse_args()

    log_path = PICKS_LOG_DIR / f"picks_{args.date}.json"
    if not log_path.exists():
        print(f"No existe {log_path}")
        return
    log = json.loads(log_path.read_text(encoding="utf-8"))

    settings = load_settings()
    fixture_ids = sorted({p["fixture_id"] for p in log["picks"]})

    scheduled = {f["fixture_id"]: f.get("starting_at") for f in log.get("fixtures_evaluated", [])}

    settled_picks = []
    pending_fixtures = []
    void_fixtures = []
    for fixture_id in fixture_ids:
        result = fetch_result(settings, fixture_id)
        if result is None:
            pending_fixtures.append(fixture_id)
            continue
        if was_postponed(scheduled.get(fixture_id), result["starting_at"]):
            void_fixtures.append({
                "fixture_id": fixture_id, "picks": sum(p["fixture_id"] == fixture_id for p in log["picks"]),
                "fecha_original": scheduled[fixture_id], "fecha_jugado": result["starting_at"],
                "motivo": f"Jugado mas de {MAX_HORAS_APLAZADO} horas despues de lo previsto: pick anulado, fuera del ROI.",
            })
            continue
        for pick in log["picks"]:
            if pick["fixture_id"] != fixture_id:
                continue
            settled = settle_pick(pick, result)
            if settled is not None:
                settled_picks.append(settled)

    n_total = len(log["picks"])
    n_settled = len(settled_picks)
    total_stake = sum(p.get("stake", 1.0) for p in settled_picks)
    total_profit = sum(p["profit"] for p in settled_picks)
    roi = (total_profit / total_stake * 100.0) if total_stake > 0 else 0.0
    n_wins = sum(1 for p in settled_picks if p["gano"])

    print("=" * 78)
    print(f"Liquidacion de picks -- {args.date}")
    print("=" * 78)
    print(f"Picks totales en el log: {n_total}")
    print(f"Liquidados ahora: {n_settled} ({n_wins} ganados, {n_settled - n_wins} perdidos)")
    print(f"Fixtures todavia sin marcador completo: {len(pending_fixtures)} {pending_fixtures}")
    if void_fixtures:
        print(f"Fixtures aplazados, picks anulados: {[(v['fixture_id'], v['picks']) for v in void_fixtures]}")
    print()
    if n_settled > 0:
        print(f"Stake total: {total_stake:.1f}u | Profit: {total_profit:+.2f}u | ROI REAL (este sistema): {roi:+.2f}%")
        print()
        print("Nota: esto mide EL ROI DE ESTE SISTEMA (29 modelos por liga), no el del pipeline")
        print("original (modelo compartido de 32 ligas, -12.6%/-4.9%/-2.5-3.0% ROI backtest).")
        print("Son arquitecturas distintas -- este numero recien empieza a acumular evidencia propia.")
        print()
        print(f"{'fixture':>10} {'mercado':>20} {'linea':>6} {'lado':>8} {'cuota':>7} {'result':>8} {'profit':>8}")
        for p in sorted(settled_picks, key=lambda x: -x["profit"]):
            linea = "-" if p["linea"] is None else f"{p['linea']:g}"
            r = "GANO" if p["gano"] else "perdio"
            print(f"{p['fixture_id']:>10} {p['market']:>20} {linea:>6} {p['seleccion']:>8} {p['cuota']:>7.2f} {r:>8} {p['profit']:>+7.2f}u")

    # Persistir liquidacion acumulada (no pisa corridas previas del mismo dia)
    settlement_path = PICKS_LOG_DIR / f"settlement_{args.date}.json"
    settlement_path.write_text(
        json.dumps({
            "date": args.date, "n_total": n_total, "n_settled": n_settled, "n_wins": n_wins,
            "total_stake": total_stake, "total_profit": total_profit, "roi_pct": roi,
            "pending_fixtures": pending_fixtures, "void_fixtures": void_fixtures, "settled_picks": settled_picks,
        }, indent=2, default=str),
        encoding="utf-8",
    )
    print(f"\nLiquidacion guardada en {settlement_path}")


if __name__ == "__main__":
    main()
