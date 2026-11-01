"""Acumula TODOS los picks_log/settlement_<fecha>.json disponibles y mide el
ROI real de este sistema desglosado por mercado, lado elegido (home/draw/away
u over/under) y liga -- la base de datos para decidir, con evidencia
acumulada en el tiempo, si hay que ajustar el filtro de seleccion o
recalibrar un modelo. Un solo dia de muestra NO es suficiente para concluir
nada (ver advertencia impresa abajo); este script existe para que la
decision se tome cuando la muestra acumulada lo justifique, no antes.

Uso:
    python scripts/analyze_settlement_history.py
    python scripts/analyze_settlement_history.py --min-n 20   # solo buckets con muestra >= 20
"""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
PICKS_LOG_DIR = REPO_ROOT / "picks_log"

MIN_N_FOR_SIGNAL = 30  # por debajo de esto, la racha puede ser puro azar


def normalize_side(market: str, seleccion: str) -> str:
    if market == "1X2 (goles)":
        return seleccion  # home / draw / away
    return "Over" if seleccion.startswith("Over") else "Under"


def load_all_settled_picks() -> list[dict]:
    all_picks = []
    for settlement_path in sorted(PICKS_LOG_DIR.glob("settlement_*.json")):
        date = settlement_path.stem.removeprefix("settlement_")
        picks_path = PICKS_LOG_DIR / f"picks_{date}.json"
        fixture_league = {}
        if picks_path.exists():
            picks_data = json.loads(picks_path.read_text(encoding="utf-8"))
            fixture_league = {f["fixture_id"]: f["league_id"] for f in picks_data["fixtures_evaluated"]}

        settlement = json.loads(settlement_path.read_text(encoding="utf-8"))
        for pick in settlement["settled_picks"]:
            pick["date"] = date
            pick["league_id"] = fixture_league.get(pick["fixture_id"])
            all_picks.append(pick)
    return all_picks


def summarize(picks: list[dict]) -> dict:
    n = len(picks)
    wins = sum(1 for p in picks if p["gano"])
    stake = sum(p.get("stake", 1.0) for p in picks)
    profit = sum(p["profit"] for p in picks)
    roi = (profit / stake * 100.0) if stake else 0.0
    return {"n": n, "wins": wins, "losses": n - wins, "stake": stake, "profit": profit, "roi_pct": roi}


def print_table(title: str, groups: dict[str, list[dict]], min_n: int) -> None:
    print(f"\n{title}")
    print(f"{'grupo':<30} {'n':>5} {'G/P':>9} {'stake':>8} {'profit':>9} {'ROI':>9}  flag")
    for key in sorted(groups, key=lambda k: -summarize(groups[k])["n"]):
        s = summarize(groups[key])
        flag = "" if s["n"] >= MIN_N_FOR_SIGNAL else "(muestra chica, no concluir)"
        if s["n"] < min_n:
            continue
        print(
            f"{key:<30} {s['n']:>5} {s['wins']:>3}/{s['losses']:<3} {s['stake']:>7.1f}u "
            f"{s['profit']:>+8.2f}u {s['roi_pct']:>+8.2f}%  {flag}"
        )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--min-n", type=int, default=1, help="Ocultar grupos con menos de N picks")
    args = parser.parse_args()

    picks = load_all_settled_picks()
    if not picks:
        print("No hay settlement_*.json en picks_log/ todavia.")
        return

    dates = sorted({p["date"] for p in picks})
    overall = summarize(picks)
    print("=" * 78)
    print(f"Historial acumulado: {len(dates)} dia(s) -- {dates[0]} a {dates[-1]} -- {overall['n']} picks liquidados")
    print("=" * 78)
    print(
        f"TOTAL: {overall['wins']}/{overall['losses']} (G/P) | stake {overall['stake']:.1f}u | "
        f"profit {overall['profit']:+.2f}u | ROI {overall['roi_pct']:+.2f}%"
    )
    if overall["n"] < MIN_N_FOR_SIGNAL:
        print(
            f"\nADVERTENCIA: n={overall['n']} < {MIN_N_FOR_SIGNAL}. Con esta muestra, cualquier racha "
            "puede ser azar. No recalibrar ni retocar modelos todavia -- seguir acumulando dias."
        )

    by_market: dict[str, list[dict]] = defaultdict(list)
    by_market_side: dict[str, list[dict]] = defaultdict(list)
    by_league: dict[str, list[dict]] = defaultdict(list)
    for p in picks:
        by_market[p["market"]].append(p)
        side = normalize_side(p["market"], p["seleccion"])
        by_market_side[f"{p['market']} / {side}"].append(p)
        by_league[f"liga {p['league_id']}"].append(p)

    print_table("Por mercado:", by_market, args.min_n)
    print_table("Por mercado + lado elegido:", by_market_side, args.min_n)
    print_table("Por liga:", by_league, args.min_n)

    summary_path = PICKS_LOG_DIR / "performance_summary.json"
    summary_path.write_text(
        json.dumps(
            {
                "dates": dates,
                "overall": overall,
                "by_market": {k: summarize(v) for k, v in by_market.items()},
                "by_market_side": {k: summarize(v) for k, v in by_market_side.items()},
                "by_league": {k: summarize(v) for k, v in by_league.items()},
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"\nResumen guardado en {summary_path} (se recalcula completo en cada corrida).")


if __name__ == "__main__":
    main()
