"""Liquida las voletas de una fecha contra el resultado real (API, misma
lectura de 90' que scripts/settle_picks.py) y compara las dos versiones:

  - FINAL (picks_log/voletas_<fecha>.json): las que salieron tras la capa
    cualitativa del skill /voletas;
  - PRELIMINAR (picks_log/voletas_candidatos_<fecha>.json): las que armo el
    script solo con modelo + mercado.

Si con el tiempo la FINAL no le gana a la PRELIMINAR, la capa cualitativa no
aporta y hay que decirlo (regla de oro: nada se da por bueno sin varias
ventanas). El acumulado queda en picks_log/voletas_rendimiento.json.

Uso:
    python -m scripts.settle_voletas --date 2026-11-02
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ingest.config import load_settings
from scripts.settle_picks import fetch_result

REPO_ROOT = Path(__file__).resolve().parents[1]
PICKS_LOG_DIR = REPO_ROOT / "picks_log"
SUMMARY_PATH = PICKS_LOG_DIR / "voletas_rendimiento.json"


def settle_leg(leg: dict, r: dict) -> bool | None:
    mk, sel, line = leg["mercado"], leg["seleccion"], leg["linea"]
    family = "goals" if mk in ("1x2", "dc", "btts") or mk.startswith("goals") else mk.split("_")[0]
    h, a = {"goals": (r["home_goals"], r["away_goals"]),
            "corners": (r["corners_home"], r["corners_away"]),
            "cards": (r["cards_home"], r["cards_away"])}[family]
    if h is None or a is None:
        return None
    if mk in ("1x2", "corners_1x2"):
        return {"home": h > a, "draw": h == a, "away": h < a}[sel]
    if mk == "dc":
        return {"1X": h >= a, "X2": h <= a, "12": h != a}[sel]
    if mk == "btts":
        return (h > 0 and a > 0) == (sel == "yes")
    if mk.endswith("_total"):
        return (h + a > line) == (sel == "over")
    if mk.endswith("_team_home"):
        return (h > line) == (sel == "over")
    if mk.endswith("_team_away"):
        return (a > line) == (sel == "over")
    if mk.endswith("_ah"):
        return (h - a + line > 0) == (sel == "home")
    raise ValueError(mk)


def settle_voletas(voletas: list[dict], legs_lookup, results: dict[int, dict | None]) -> tuple[list[dict], dict]:
    settled, stake_sum, profit_sum, won, pending = [], 0.0, 0.0, 0, 0
    for v in voletas:
        legs = [legs_lookup(x) for x in v["patas"]]
        outcomes = []
        for leg in legs:
            r = results.get(leg["fixture_id"])
            outcomes.append(None if r is None else settle_leg(leg, r))
        out = dict(v, resultado_patas=outcomes)
        if any(o is False for o in outcomes):
            out["gano"] = False
        elif all(o is True for o in outcomes):
            out["gano"] = True
        else:
            out["gano"] = None
            pending += 1
            settled.append(out)
            continue
        won += out["gano"]
        if v.get("cuota_total") is None:
            # voleta registrada sin la cuota real jugada: cuenta como acierto/fallo, no como profit
            out["profit"] = None
            settled.append(out)
            continue
        stake = float(v.get("stake", 1.0))
        cuota = float(v.get("cuota_total"))
        out["profit"] = stake * (cuota - 1) if out["gano"] else -stake
        stake_sum += stake
        profit_sum += out["profit"]
        settled.append(out)
    n = sum(1 for s in settled if s["gano"] is not None)
    return settled, {"liquidadas": n, "ganadas": won, "pendientes": pending, "stake": stake_sum,
                     "profit": round(profit_sum, 3), "roi": round(profit_sum / stake_sum, 4) if stake_sum else None}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", required=True)
    args = parser.parse_args()

    cand_path = PICKS_LOG_DIR / f"voletas_candidatos_{args.date}.json"
    final_path = PICKS_LOG_DIR / f"voletas_{args.date}.json"
    cand = json.loads(cand_path.read_text(encoding="utf-8")) if cand_path.exists() else None
    final = json.loads(final_path.read_text(encoding="utf-8")) if final_path.exists() else None
    if not cand and not final:
        sys.exit(f"No hay voletas para {args.date}")

    fixture_ids = set()
    if cand:
        fixture_ids |= {cand["patas"][i]["fixture_id"] for v in cand["voletas_preliminares"] for i in v["patas"]}
    if final:
        fixture_ids |= {p["fixture_id"] for v in final["voletas"] for p in v["patas"]}
    settings = load_settings()
    results = {fid: fetch_result(settings, fid) for fid in sorted(fixture_ids)}

    report = {"fecha": args.date}
    if cand:
        s, summary = settle_voletas(cand["voletas_preliminares"], lambda i: cand["patas"][i], results)
        report["preliminar"] = {"resumen": summary, "voletas": s}
    if final:
        s, summary = settle_voletas(final["voletas"], lambda p: p, results)
        report["final"] = {"resumen": summary, "voletas": s}

    (PICKS_LOG_DIR / f"voletas_liquidacion_{args.date}.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    history = json.loads(SUMMARY_PATH.read_text(encoding="utf-8")) if SUMMARY_PATH.exists() else {"por_fecha": {}}
    history["por_fecha"][args.date] = {k: report[k]["resumen"] for k in ("preliminar", "final") if k in report}
    for k in ("preliminar", "final"):
        rows = [d[k] for d in history["por_fecha"].values() if k in d]
        stake = sum(r["stake"] for r in rows)
        profit = sum(r["profit"] for r in rows)
        history[f"acumulado_{k}"] = {
            "fechas": len(rows), "voletas": sum(r["liquidadas"] for r in rows), "ganadas": sum(r["ganadas"] for r in rows),
            "stake": stake, "profit": round(profit, 3), "roi": round(profit / stake, 4) if stake else None,
        }
    SUMMARY_PATH.write_text(json.dumps(history, indent=2, ensure_ascii=False), encoding="utf-8")

    for k in ("preliminar", "final"):
        if k in report:
            r = report[k]["resumen"]
            print(f"{k.upper():10s} {r['ganadas']}/{r['liquidadas']} ganadas, {r['pendientes']} pendientes, profit {r['profit']:+.2f}u, ROI {r['roi']}")
        if f"acumulado_{k}" in history:
            print(f"  acumulado: {history[f'acumulado_{k}']}")


if __name__ == "__main__":
    main()
