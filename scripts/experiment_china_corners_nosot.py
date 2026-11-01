"""Experimento 2026-10-27: con half_life=120 (ya confirmado mejor que el
30 de produccion para China/989), probar si quitar el SOT nativo (dejar
el builder generico, sin esa feature) ayuda o empeora el pequeno edge ya
encontrado (Under en linea 10.5 sola: +0.61%/+1.05%/+2.43%). SOT es
nativo de China, nunca se habia probado "sin" esa feature.

Uso:
    python scripts/experiment_china_corners_nosot.py
"""

from datetime import datetime

import duckdb

from scripts.backtest_historical_roi_v1 import DB_PATH, backtest_league, summarize
from scripts.train_corners_single_league import CORNERS_FEATURE_NAMES, build_corners_rows

LEAGUE_ID = 989
WINDOWS = [
    ("2019-10-24", "2021-10-24", "W0"),
    ("2021-10-24", "2023-10-24", "W1"),
    ("2023-10-24", "2025-10-24", "W2"),
]
HALF_LIFE = 120.0


def main() -> None:
    conn = duckdb.connect(str(DB_PATH), read_only=True)
    corners_override = (
        lambda conn, rows, lid, vr: build_corners_rows(
            conn, rows, lid, corners_form_half_life_days=HALF_LIFE, include_trailing=False, virtual_row=vr,
        ),
        CORNERS_FEATURE_NAMES[:-2],
    )
    import json
    from pathlib import Path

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
        Path("picks_log").joinpath(f"backtest_historico_china_nosot120_{label}.json").write_text(
            json.dumps({"picks": picks}, default=str), encoding="utf-8",
        )


if __name__ == "__main__":
    main()
