"""Ronda 2 para La Liga 2 (567): esta liga ES la fuente nativa de las
features de SOT en Corners y tiros bloqueados en Cards (ya usadas en su
propio cards_builder/corners_builder de produccion), asi que esas 2 NO
son "prestadas" aqui. Solo se prueban las 2 features genuinamente
prestadas de otras ligas: crosses en Corners (Argentina/636) y XI en
Cards (Portugal/462), validadas en las 2 ventanas disjuntas grandes
(2021-23, 2023-25).

Uso:
    python scripts/experiment_laliga2_enriched.py
"""

from datetime import datetime

import duckdb

from scripts.backtest_historical_roi_v1 import DB_PATH, backtest_league, summarize
from scripts.train_argentina_production import (
    CORNERS_FEATURE_NAMES as ARG_CORNERS_FEATURE_NAMES,
    build_corners_rows_with_crosses,
)
from scripts.train_portugal_production import (
    CARDS_FEATURE_NAMES as PORTUGAL_CARDS_FEATURE_NAMES,
    build_cards_rows_with_xi,
)

LEAGUE_ID = 567
WINDOWS = [
    ("2021-10-24", "2023-10-24", "W1"),
    ("2023-10-24", "2025-10-24", "W2"),
]

EXPERIMENTS = [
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
                if market == "1X2 (goles)":
                    for side in ("home", "draw", "away"):
                        side_sub = [p for p in sub if p["seleccion"] == side]
                        if side_sub:
                            ss = summarize(side_sub)
                            print(f"         {side:<8} n={ss['n']:>5} roi={ss['roi_pct']:>+7.2f}%")


if __name__ == "__main__":
    main()
