"""Allsvenskan/573: Ronda 2 nunca se corrio para Corners (la seleccion ya
resolvio el sesgo de lado), asi que SOT/blocked/crosses/possession/passes
estan 100% sin probar. "Over" (el lado activo) se invierte entre
ventanas y W2 es negativo en absolutamente todas las lineas -- barre
half-life + las 2 features de corners nunca probadas en el proyecto para
esta liga (possession, passes) a ver si estabiliza "Over".

Uso:
    python scripts/experiment_sweden_corners_halflife_and_features.py
"""

import json
from datetime import datetime
from pathlib import Path

import duckdb

from scripts.backtest_historical_roi_v1 import DB_PATH, backtest_league, summarize
from scripts.train_corners_single_league import build_corners_rows
from scripts.train_sweden_production import CORNERS_FEATURE_NAMES as GENERIC_CORNERS_FEATURE_NAMES
from scripts.train_saudi_production import build_saudi_corners_rows_with_possession
from scripts.train_saudi_production import CORNERS_FEATURE_NAMES as SAUDI_CORNERS_FEATURE_NAMES
from scripts.train_ligue1_production import build_corners_rows_with_passes
from scripts.train_ligue1_production import CORNERS_FEATURE_NAMES as LIGUE1_CORNERS_FEATURE_NAMES

LEAGUE_ID = 573
WINDOWS = [
    ("2019-10-24", "2021-10-24", "W0"),
    ("2021-10-24", "2023-10-24", "W1"),
    ("2023-10-24", "2025-10-24", "W2"),
]
HALF_LIVES = [20.0, 30.0, 45.0, 60.0, 90.0, 120.0, 180.0, 250.0]


def generic_builder(conn, rows, lid, vr, vref=None, *, hl):
    return build_corners_rows(conn, rows, lid, corners_form_half_life_days=hl, include_trailing=False, virtual_row=vr)


VARIANTS = {
    "generic": (generic_builder, GENERIC_CORNERS_FEATURE_NAMES, True),
    "possession": (build_saudi_corners_rows_with_possession, SAUDI_CORNERS_FEATURE_NAMES, False),
    "passes": (build_corners_rows_with_passes, LIGUE1_CORNERS_FEATURE_NAMES, False),
}


def main() -> None:
    conn = duckdb.connect(str(DB_PATH), read_only=True)

    for feat_name, (builder_fn, feat_names, is_generic) in VARIANTS.items():
        for hl in HALF_LIVES:
            print(f"\n{'='*78}\n{feat_name} half_life_days={hl}\n{'='*78}")
            if is_generic:
                corners_override = (
                    lambda conn, rows, lid, vr, vref=None, _hl=hl: generic_builder(conn, rows, lid, vr, vref, hl=_hl),
                    feat_names,
                )
            else:
                corners_override = (
                    lambda conn, rows, lid, vr, vref=None, _b=builder_fn, _hl=hl: _b(conn, rows, lid, virtual_row=vr, corners_form_half_life_days=_hl),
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
                tag = f"sweden_corners_{feat_name}_hl{int(hl)}_{label}"
                Path("picks_log").joinpath(f"backtest_historico_{tag}.json").write_text(
                    json.dumps({"picks": picks}, default=str), encoding="utf-8",
                )


if __name__ == "__main__":
    main()
