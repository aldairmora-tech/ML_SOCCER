"""Escaneo 2026-10-30: reglas de linea especifica (lado + linea) en Corners y
Cards sobre los backtests con re-entreno anual
(scripts/experiment_la_liga_annual_refit.py --league-id <id> --run).

Estandar mas exigente que el de las reglas originales (3 ventanas de 2
anios): 5 temporadas anuales 2021-22 .. 2025-26, incluyendo los partidos
jugados de temporadas en curso. Un candidato necesita:
  - positivo en TODAS las temporadas con n >= --min-n (y al menos 4 de ellas);
  - IC95% bootstrap por partido del pooled > 0.
Tambien lista los "casi" (todas positivas salvo una) para contexto.

Uso:
    python -m scripts.scan_annual_refit_lines --league-ids 663,672,345
"""

from __future__ import annotations

import argparse

import scripts.experiment_la_liga_annual_refit as refit
from scripts.backtest_double_chance import bootstrap_ci

MARKET_LINES = {
    "Corners Over/Under": [6.5, 7.5, 8.5, 9.5, 10.5, 11.5, 12.5, 13.5],
    "Cards Over/Under": [1.5, 2.5, 3.5, 4.5, 5.5, 6.5],
}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--league-ids", required=True)
    parser.add_argument("--min-n", type=int, default=20)
    parser.add_argument("--min-ev", type=float, default=0.0)
    args = parser.parse_args()

    tested = 0
    for lg in (int(x) for x in args.league_ids.split(",")):
        refit.set_league(lg)
        data = refit.load("prod")
        if not data:
            print(f"{lg}: sin corridas")
            continue
        for market, lines in MARKET_LINES.items():
            for side in ("Over", "Under"):
                for line in lines:
                    sel = {s: [p for p in ps if p["market"] == market and p["seleccion"] == f"{side} {line}" and p["ev"] > args.min_ev]
                           for s, ps in data.items()}
                    usable = {s: q for s, q in sel.items() if len(q) >= args.min_n}
                    if len(usable) < 4:
                        continue
                    tested += 1
                    neg = sum(sum(p["profit"] for p in q) <= 0 for q in usable.values())
                    if neg > 1:
                        continue
                    pooled = [p for q in sel.values() for p in q]
                    lo, hi = bootstrap_ci(pooled, 3000)
                    roi = sum(p["profit"] for p in pooled) / len(pooled)
                    tag = "CANDIDATO" if neg == 0 and lo > 0 else ("todas+" if neg == 0 else "casi")
                    per = "  ".join(f"{s[2:]}:{sum(p['profit'] for p in q) / len(q) * 100:+.1f}({len(q)})" if q else f"{s[2:]}: -"
                                    for s, q in sel.items())
                    print(f"{lg:>5} {market[:7]} {side:<5} {line:>4}  n={len(pooled):>4} roi={roi * 100:+6.2f}% "
                          f"CI[{lo * 100:+.1f},{hi * 100:+.1f}]  {per}  {tag}")
    print(f"\ncombinaciones evaluables: {tested}")


if __name__ == "__main__":
    main()
