"""Experimento: aplicarle a La Liga (564) las features enriquecidas que ya
usa La Liga 2 (567) -- SOT para corners, tiros bloqueados para tarjetas --
para ver si agregan señal real (no solo ajuste de reglas de selección, que
ya se agotó para esta liga). Reusa el harness de
scripts/backtest_historical_roi_v1.py y valida en 3 ventanas disjuntas.

Uso:
    python scripts/experiment_la_liga_enriched.py
"""

from datetime import datetime

import duckdb

from scripts.backtest_historical_roi_v1 import DB_PATH, backtest_league, summarize
from scripts.train_la_liga2_production import (
    CARDS_FEATURE_NAMES as LALIGA2_CARDS_FEATURE_NAMES,
    CORNERS_FEATURE_NAMES as LALIGA2_CORNERS_FEATURE_NAMES,
    build_cards_rows_with_blocked,
    build_corners_rows_with_sot,
)
from scripts.train_argentina_production import (
    CORNERS_FEATURE_NAMES as ARG_CORNERS_FEATURE_NAMES,
    build_corners_rows_with_crosses,
)
from scripts.train_portugal_production import (
    CARDS_FEATURE_NAMES as PORTUGAL_CARDS_FEATURE_NAMES,
    build_cards_rows_with_xi,
)

LEAGUE_ID = 564
WINDOWS = [
    ("2021-10-24", "2023-10-24", "W1"),
    ("2023-10-24", "2025-10-24", "W2"),
]


def main() -> None:
    conn = duckdb.connect(str(DB_PATH), read_only=True)
    corners_override = None
    cards_override = (build_cards_rows_with_xi, PORTUGAL_CARDS_FEATURE_NAMES)

    for cutoff_str, test_end_str, label in WINDOWS:
        cutoff = datetime.strptime(cutoff_str, "%Y-%m-%d")
        test_end = datetime.strptime(test_end_str, "%Y-%m-%d")
        print(f"\n=== {label}: {cutoff_str} -> {test_end_str} (features enriquecidas: SOT/blocked) ===")
        picks, stats = backtest_league(
            conn, LEAGUE_ID, cutoff, test_end=test_end,
            corners_override=corners_override, cards_override=cards_override,
        )
        print(f"train={stats['n_train']} test={stats['n_test']} -> {len(picks)} picks")
        overall = summarize(picks)
        print(f"TOTAL: {overall['wins']}/{overall['losses']} profit={overall['profit']:+.2f}u roi={overall['roi_pct']:+.2f}% (n={overall['n']})")
        for market in ("Corners Over/Under", "Cards Over/Under", "1X2 (goles)"):
            sub = [p for p in picks if p["market"] == market]
            if not sub:
                continue
            s = summarize(sub)
            print(f"  {market:<20} n={s['n']:>5} roi={s['roi_pct']:>+7.2f}%")


if __name__ == "__main__":
    main()
