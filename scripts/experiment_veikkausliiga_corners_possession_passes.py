"""Experimento 2026-10-27: las ultimas 2 features de Corners nunca
probadas en Veikkausliiga (292) -- possession (de Arabia Saudita/944) y
passes (de Ligue1/301) -- cada una con barrido de half-life (ya se
probaron SOT y crosses en scripts/experiment_veikkausliiga_corners_sot_halflife.py
sin exito). Guarda picks crudos para combo search de linea despues.

Uso:
    python scripts/experiment_veikkausliiga_corners_possession_passes.py
"""

import json
from datetime import datetime
from pathlib import Path

import duckdb

from scripts.backtest_historical_roi_v1 import DB_PATH, backtest_league, summarize
from scripts.train_saudi_production import build_saudi_corners_rows_with_possession
from scripts.train_saudi_production import CORNERS_FEATURE_NAMES as SAUDI_CORNERS_FEATURE_NAMES
from scripts.train_ligue1_production import build_corners_rows_with_passes
from scripts.train_ligue1_production import CORNERS_FEATURE_NAMES as LIGUE1_CORNERS_FEATURE_NAMES

LEAGUE_ID = 292
WINDOWS = [
    ("2019-10-24", "2021-10-24", "W0"),
    ("2021-10-24", "2023-10-24", "W1"),
    ("2023-10-24", "2025-10-24", "W2"),
]
HALF_LIVES = [20.0, 30.0, 45.0, 60.0, 90.0, 120.0, 180.0, 250.0]

VARIANTS = {
    "possession": (build_saudi_corners_rows_with_possession, SAUDI_CORNERS_FEATURE_NAMES),
    "passes": (build_corners_rows_with_passes, LIGUE1_CORNERS_FEATURE_NAMES),
}


def main() -> None:
    conn = duckdb.connect(str(DB_PATH), read_only=True)

    for feat_name, (builder_fn, feat_names) in VARIANTS.items():
        for hl in HALF_LIVES:
            print(f"\n{'='*78}\n{feat_name} half_life_days={hl}\n{'='*78}")
            corners_override = (
                lambda conn, rows, lid, vr, _b=builder_fn, _hl=hl: _b(conn, rows, lid, virtual_row=vr, corners_form_half_life_days=_hl),
                feat_names,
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
                tag = f"veikkausliiga_{feat_name}_hl{int(hl)}_{label}"
                Path("picks_log").joinpath(f"backtest_historico_{tag}.json").write_text(
                    json.dumps({"picks": picks}, default=str), encoding="utf-8",
                )


if __name__ == "__main__":
    main()
