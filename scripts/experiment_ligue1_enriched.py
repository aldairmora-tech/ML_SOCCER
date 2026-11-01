"""Ronda 2 para Ligue 1 / Francia (301): probar las 4 features
"prestadas" de otras ligas (SOT y tiros bloqueados de La Liga 2/567,
crosses de Argentina/636, XI de Portugal/462), validadas en las 2
ventanas disjuntas grandes (2021-23, 2023-25). Mismo patron que
scripts/experiment_premier_enriched.py.

Nota: esta liga ya usa nativamente una feature de "passes" en su
corners_builder de produccion (build_corners_rows_with_passes), distinta
de SOT/crosses -- las 4 features siguen siendo "prestadas" aqui.

Uso:
    python scripts/experiment_ligue1_enriched.py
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

LEAGUE_ID = 301
WINDOWS = [
    ("2021-10-24", "2023-10-24", "W1"),
    ("2023-10-24", "2025-10-24", "W2"),
]

EXPERIMENTS = [
    ("SOT en Corners (prestada de La Liga 2/567)", (build_corners_rows_with_sot, LALIGA2_CORNERS_FEATURE_NAMES), None),
    ("Tiros bloqueados en Cards (prestada de La Liga 2/567)", None, (build_cards_rows_with_blocked, LALIGA2_CARDS_FEATURE_NAMES)),
    ("Crosses precisos en Corners (prestada de Argentina/636)", (build_corners_rows_with_crosses, ARG_CORNERS_FEATURE_NAMES), None),
    ("XI/alineacion en Cards (prestada de Portugal/462)", None, (build_cards_rows_with_xi, PORTUGAL_CARDS_FEATURE_NAMES)),
]


def main() -> None:
    conn = duckdb.connect(str(DB_PATH), read_only=True)

    for name, corners_override, cards_override in EXPERIMENTS:
        print(f"\n{'=' * 78}\n{name}\n{'=' * 78}")
        for cutoff_str, test_end_str, label in WINDOWS:
            cutoff = datetime.strptime(cutoff_str, "%Y-%m-%d")
            test_end = datetime.strptime(test_end_str, "%Y-%m-%d")
            picks, stats = backtest_league(
                conn, LEAGUE_ID, cutoff, test_end=test_end,
                corners_override=corners_override, cards_override=cards_override,
            )
            overall = summarize(picks)
            print(f"\n-- {label}: {cutoff_str} -> {test_end_str} -- train={stats['n_train']} test={stats['n_test']}")
            print(f"   TOTAL: {overall['wins']}/{overall['losses']} profit={overall['profit']:+.2f}u roi={overall['roi_pct']:+.2f}% (n={overall['n']})")
            for market in ("Corners Over/Under", "Cards Over/Under", "1X2 (goles)"):
                sub = [p for p in picks if p["market"] == market]
                if not sub:
                    continue
                s = summarize(sub)
                print(f"     {market:<20} n={s['n']:>5} roi={s['roi_pct']:>+7.2f}%")
                if market == "Corners Over/Under":
                    for side in ("Over", "Under"):
                        side_sub = [p for p in sub if p["seleccion"].startswith(side)]
                        if side_sub:
                            ss = summarize(side_sub)
                            print(f"         {side:<8} n={ss['n']:>5} roi={ss['roi_pct']:>+7.2f}%")
                if market == "Cards Over/Under":
                    for side in ("Over", "Under"):
                        side_sub = [p for p in sub if p["seleccion"].startswith(side)]
                        if side_sub:
                            ss = summarize(side_sub)
                            print(f"         {side:<8} n={ss['n']:>5} roi={ss['roi_pct']:>+7.2f}%")
                if market == "1X2 (goles)":
                    for side in ("home", "draw", "away"):
                        side_sub = [p for p in sub if p["seleccion"] == side]
                        if side_sub:
                            ss = summarize(side_sub)
                            print(f"         {side:<8} n={ss['n']:>5} roi={ss['roi_pct']:>+7.2f}%")


if __name__ == "__main__":
    main()
