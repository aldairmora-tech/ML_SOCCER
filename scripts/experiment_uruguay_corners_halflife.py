"""Experimento 2026-10-26: barrido de corners_form_half_life_days para
Uruguay (770), la unica liga con senal Corners-Under positiva y mejorando
en las 3 ventanas disjuntas (+1.5%/+7.2%/+13.5%, picks_log/DIAGNOSTICO_URUGUAY_770.md).
Produccion usa 120.0 dias (scripts/predict_per_league.py). Idea del usuario:
pesar mas los partidos recientes -- el mecanismo ya existe (decaimiento
exponencial por half-life), esto prueba si otro valor mejora el edge sin
romper ninguna de las 3 ventanas (regla de oro: no aceptar nada que no sea
consistente en todas).

Uso:
    python scripts/experiment_uruguay_corners_halflife.py
"""

from datetime import datetime

import duckdb

from scripts.backtest_historical_roi_v1 import DB_PATH, backtest_league, summarize
from scripts.train_corners_single_league import CORNERS_FEATURE_NAMES, build_corners_rows

LEAGUE_ID = 770
WINDOWS = [
    ("2019-10-24", "2021-10-24", "W0"),
    ("2021-10-24", "2023-10-24", "W1"),
    ("2023-10-24", "2025-10-24", "W2"),
]
HALF_LIVES = [45.0, 60.0, 90.0, 120.0, 180.0, 250.0]


def main() -> None:
    conn = duckdb.connect(str(DB_PATH), read_only=True)

    for hl in HALF_LIVES:
        print(f"\n{'='*78}\nhalf_life_days = {hl}\n{'='*78}")
        corners_override = (
            lambda conn, rows, lid, vr, _hl=hl: build_corners_rows(
                conn, rows, lid, corners_form_half_life_days=_hl, include_trailing=False, virtual_row=vr,
            ),
            CORNERS_FEATURE_NAMES[:-2],
        )
        for cutoff_str, test_end_str, label in WINDOWS:
            cutoff = datetime.strptime(cutoff_str, "%Y-%m-%d")
            test_end = datetime.strptime(test_end_str, "%Y-%m-%d")
            picks, stats = backtest_league(
                conn, LEAGUE_ID, cutoff, test_end=test_end,
                corners_override=corners_override,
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
