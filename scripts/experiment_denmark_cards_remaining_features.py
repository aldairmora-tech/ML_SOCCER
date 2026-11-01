"""Ultimas 2 features de Cards sin probar para Dinamarca/271: off-target
(Uruguay/770) y saves (Belgica/208). Solo hay 2 ventanas anuales con
cuota utilizable (Y2324, Y2425, n=14-19 cada una -- muestra muy chica,
ya documentado), asi que esto es solo para verificar si vale la pena
seguir, no un barrido completo.

Uso:
    python scripts/experiment_denmark_cards_remaining_features.py
"""

from datetime import datetime

import duckdb

from scripts.backtest_historical_roi_v1 import DB_PATH, backtest_league, summarize
from scripts.train_uruguay_production import build_uruguay_cards_rows_with_off_target
from scripts.train_uruguay_production import CARDS_FEATURE_NAMES as URUGUAY_CARDS_FEATURE_NAMES
from scripts.train_belgium_production import build_belgium_cards_rows_with_saves
from scripts.train_belgium_production import CARDS_FEATURE_NAMES as BELGIUM_CARDS_FEATURE_NAMES

LEAGUE_ID = 271
HALF_LIFE = 180.0
WINDOWS = [
    ("2023-10-24", "2024-10-24", "Y2324"),
    ("2024-10-24", "2025-10-24", "Y2425"),
]


def main() -> None:
    conn = duckdb.connect(str(DB_PATH), read_only=True)
    variants = {
        "off_target": (
            lambda conn, rows, lid, vr, vref=None: build_uruguay_cards_rows_with_off_target(conn, rows, lid, virtual_row=vr, virtual_referee_id=vref, cards_form_half_life_days=HALF_LIFE),
            URUGUAY_CARDS_FEATURE_NAMES,
        ),
        "saves": (
            lambda conn, rows, lid, vr, vref=None: build_belgium_cards_rows_with_saves(conn, rows, lid, virtual_row=vr, virtual_referee_id=vref, cards_form_half_life_days=HALF_LIFE),
            BELGIUM_CARDS_FEATURE_NAMES,
        ),
    }
    for feat_name, override in variants.items():
        print(f"\n=== {feat_name} ===")
        print(f"{'ventana':<10} {'Under':>20} {'Over':>20}")
        for cutoff_str, test_end_str, label in WINDOWS:
            cutoff = datetime.strptime(cutoff_str, "%Y-%m-%d")
            test_end = datetime.strptime(test_end_str, "%Y-%m-%d")
            picks, _ = backtest_league(conn, LEAGUE_ID, cutoff, test_end=test_end, cards_override=override)

            def fmt(side):
                sub = [p for p in picks if p["market"] == "Cards Over/Under" and p["seleccion"].startswith(side)]
                if not sub:
                    return "n=0"
                s = summarize(sub)
                return f"n={s['n']:>3} roi={s['roi_pct']:+.2f}%"

            print(f"{label:<10} {fmt('Under'):>20} {fmt('Over'):>20}")


if __name__ == "__main__":
    main()
