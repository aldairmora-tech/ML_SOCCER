"""Agrupa los picks de Cards de una liga por (lado, linea) en cada JSON de
backtest ya guardado (scripts/backtest_historical_roi_v1.py), para buscar
una linea especifica rentable -- el mismo angulo que dio
`corners_lines_allowed` en Corners.

Cada JSON se reporta con el rango real de fechas de sus picks (sale de la
tabla fixtures), para poder elegir ventanas DISJUNTAS a ojo: la regla de
oro del proyecto exige que un hallazgo sea positivo en todas ellas.

Uso:
    python scripts/analyze_cards_lines_by_league.py --league-id 82 \
        --files cross29_w1_2023-10-24 cards_check_sub2_2024-10-24 cross13_w3_2025-10-24
    (sin --files: escanea todos los picks_log/backtest_historico_*.json)
"""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

import duckdb

REPO_ROOT = Path(__file__).resolve().parents[1]
PICKS_LOG_DIR = REPO_ROOT / "picks_log"
DB_PATH = REPO_ROOT / "data" / "football.duckdb"


def group_by_line(picks: list[dict]) -> dict[tuple[str, float], tuple[int, float]]:
    """(lado, linea) -> (n, roi). Lado = "Over"/"Under"."""
    agg: dict[tuple[str, float], list[float]] = defaultdict(lambda: [0, 0.0])
    for p in picks:
        key = (p["seleccion"].split()[0], p["linea"])
        agg[key][0] += 1
        agg[key][1] += p["profit"]
    return {k: (n, profit / n) for k, (n, profit) in agg.items()}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--league-id", type=int, required=True)
    parser.add_argument("--files", nargs="*", default=None, help="Sufijos de picks_log/backtest_historico_<x>.json")
    args = parser.parse_args()

    if args.files:
        paths = [PICKS_LOG_DIR / f"backtest_historico_{f}.json" for f in args.files]
    else:
        paths = sorted(PICKS_LOG_DIR.glob("backtest_historico_*.json"))

    conn = duckdb.connect(str(DB_PATH), read_only=True)
    dates = dict(conn.execute("SELECT fixture_id, starting_at FROM fixtures WHERE league_id = ?", [args.league_id]).fetchall())

    for path in paths:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict) or "picks" not in data:
            continue
        picks = [p for p in data["picks"] if p.get("league_id") == args.league_id and str(p.get("market", "")).startswith("Cards")]
        if not picks:
            continue
        ds = [dates[p["fixture_id"]] for p in picks if p["fixture_id"] in dates]
        span = f"{min(ds):%Y-%m-%d} -> {max(ds):%Y-%m-%d}" if ds else "?"
        print(f"\n{path.name}  ({span}, n={len(picks)})")
        for (side, line), (n, roi) in sorted(group_by_line(picks).items()):
            print(f"    {side:<5} {line:>4}  n={n:>4}  roi={roi * 100:>+7.2f}%")


if __name__ == "__main__":
    main()
