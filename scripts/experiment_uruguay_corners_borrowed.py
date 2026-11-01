"""Experimento 2026-10-26 (Ronda 2 para Uruguay/770, saltada originalmente
porque la seleccion sola ya resolvia todo limpio -- ahora se prueba para
ver si alguna de las 2 features de corners prestadas disponibles (SOT de
La Liga 2/567, crosses de Argentina/636) ESTIRA el edge ya validado de
Corners-Under (+1.5%/+7.2%/+13.5% en las 3 ventanas disjuntas con el
half-life de produccion, 120 dias -- ver
scripts/experiment_uruguay_corners_halflife.py). Blocked-shots y XI no
aplican aca porque son features de CARDS, y Cards no tiene cuotas
suficientes en Uruguay (21 fixtures en toda la base, ver diagnostico
2026-10-26 en picks_log/DIAGNOSTICO_URUGUAY_770.md).

Uso:
    python scripts/experiment_uruguay_corners_borrowed.py
"""

from datetime import datetime

import duckdb

from scripts.backtest_historical_roi_v1 import DB_PATH, backtest_league, summarize
from scripts.train_la_liga2_production import (
    CORNERS_FEATURE_NAMES as LALIGA2_CORNERS_FEATURE_NAMES,
    build_corners_rows_with_sot,
)
from scripts.train_argentina_production import (
    CORNERS_FEATURE_NAMES as ARG_CORNERS_FEATURE_NAMES,
    build_corners_rows_with_crosses,
)

LEAGUE_ID = 770
WINDOWS = [
    ("2019-10-24", "2021-10-24", "W0"),
    ("2021-10-24", "2023-10-24", "W1"),
    ("2023-10-24", "2025-10-24", "W2"),
]

VARIANTS = {
    "baseline (produccion, generico)": None,
    "SOT (prestada de La Liga 2/567)": (build_corners_rows_with_sot, LALIGA2_CORNERS_FEATURE_NAMES),
    "crosses (prestada de Argentina/636)": (build_corners_rows_with_crosses, ARG_CORNERS_FEATURE_NAMES),
}


def main() -> None:
    conn = duckdb.connect(str(DB_PATH), read_only=True)

    for name, override in VARIANTS.items():
        print(f"\n{'='*78}\n{name}\n{'='*78}")
        for cutoff_str, test_end_str, label in WINDOWS:
            cutoff = datetime.strptime(cutoff_str, "%Y-%m-%d")
            test_end = datetime.strptime(test_end_str, "%Y-%m-%d")
            picks, stats = backtest_league(
                conn, LEAGUE_ID, cutoff, test_end=test_end,
                corners_override=override,
            )
            under = [p for p in picks if p["market"] == "Corners Over/Under" and p["seleccion"].startswith("Under")]
            over = [p for p in picks if p["market"] == "Corners Over/Under" and p["seleccion"].startswith("Over")]
            su = summarize(under) if under else {"n": 0, "roi_pct": None}
            so = summarize(over) if over else {"n": 0, "roi_pct": None}
            ru = f"{su['roi_pct']:+.2f}%" if su["n"] else "   -   "
            ro = f"{so['roi_pct']:+.2f}%" if so["n"] else "   -   "
            print(f"  {label} ({cutoff_str}->{test_end_str}): Under n={su['n']:>4} roi={ru:>9}   Over n={so['n']:>4} roi={ro:>9}")


if __name__ == "__main__":
    main()
