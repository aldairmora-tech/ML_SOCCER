"""Validar el hallazgo de Ronda 2 (XI/alineacion en Cards, prestada de
Portugal/462) para Premier League (8) en 3 ventanas anuales disjuntas
(2023-24, 2024-25, 2025-26) -- el mismo panel temporal usado en
picks_log/CROSS_LIGA_SIGNALS_2026-10-24.md para Cards, porque las cuotas de
Cards solo tienen cobertura confiable desde ~2023. Compara baseline (sin
override) vs XI-cards, mercado Cards Over/Under, picks EV>0.

Uso:
    python scripts/experiment_premier_xi_cards_validate.py
"""

from datetime import datetime

import duckdb

from scripts.backtest_historical_roi_v1 import DB_PATH, backtest_league, summarize
from scripts.train_portugal_production import (
    CARDS_FEATURE_NAMES as PORTUGAL_CARDS_FEATURE_NAMES,
    build_cards_rows_with_xi,
)

LEAGUE_ID = 8
WINDOWS = [
    ("2023-10-24", "2024-10-24", "W1 2023-24"),
    ("2024-10-24", "2025-10-24", "W2 2024-25"),
    ("2025-10-24", "2026-10-24", "W3 2025-26"),
]


def run(label_tag, cards_override):
    conn = duckdb.connect(str(DB_PATH), read_only=True)
    print(f"\n{'=' * 78}\n{label_tag}\n{'=' * 78}")
    for cutoff_str, test_end_str, label in WINDOWS:
        cutoff = datetime.strptime(cutoff_str, "%Y-%m-%d")
        test_end = datetime.strptime(test_end_str, "%Y-%m-%d")
        picks, stats = backtest_league(
            conn, LEAGUE_ID, cutoff, test_end=test_end,
            cards_override=cards_override,
        )
        cards = [p for p in picks if p["market"] == "Cards Over/Under"]
        s = summarize(cards)
        print(f"  {label:<12} train={stats['n_train']:>5} test={stats['n_test']:>4} -> Cards n={s['n']:>5} {s['wins']}/{s['losses']} profit={s['profit']:+.2f}u roi={s['roi_pct']:>+7.2f}%")


def main() -> None:
    run("BASELINE (sin override)", None)
    run("XI/alineacion en Cards (Portugal/462)", (build_cards_rows_with_xi, PORTUGAL_CARDS_FEATURE_NAMES))


if __name__ == "__main__":
    main()
