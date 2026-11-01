"""Experimento 2026-10-27: valida con mas ventanas la pista de
scripts/DIAGNOSTICO_SUPERLIGA_271.md ("blocked shots" de La Liga2/567
mejora Cards de -6.45% a -0.90% en 1 sola ventana -- no suficiente por la
regla de oro). Cards odds para esta liga empiezan recien en 2019, asi que
se usan ventanas ANUALES disjuntas (no las de 2 anos estandar) para tener
mas de 1 punto de evidencia. Corre baseline (nativo: offsides) vs
blocked-shots en cada ventana, mismo half-life (180, produccion).

Uso:
    python scripts/experiment_denmark_cards_blocked_validation.py
"""

from datetime import datetime

import duckdb

from features.new_stats import build_shots_blocked_stat_rows
from scripts.backtest_historical_roi_v1 import DB_PATH, backtest_league, summarize
from scripts.train_cards_single_league import build_cards_rows
from scripts.train_denmark_production import CARDS_FEATURE_NAMES as DENMARK_CARDS_FEATURE_NAMES
from scripts.train_la_liga2_production import _append_stat_features
from scripts.train_la_liga2_production import CARDS_FEATURE_NAMES as LALIGA2_CARDS_FEATURE_NAMES

LEAGUE_ID = 271
HALF_LIFE = 180.0
ANNUAL_WINDOWS = [
    ("2019-10-24", "2020-10-24", "Y1920"),
    ("2020-10-24", "2021-10-24", "Y2021"),
    ("2021-10-24", "2022-10-24", "Y2122"),
    ("2022-10-24", "2023-10-24", "Y2223"),
    ("2023-10-24", "2024-10-24", "Y2324"),
    ("2024-10-24", "2025-10-24", "Y2425"),
]


def build_cards_rows_with_blocked(conn, target_rows, league_id, virtual_row=None, virtual_referee_id=None, cards_form_half_life_days=HALF_LIFE):
    base = build_cards_rows(
        conn, target_rows, league_id,
        cards_form_half_life_days=cards_form_half_life_days,
        include_trailing=False, virtual_row=virtual_row, virtual_referee_id=virtual_referee_id,
    )
    stats = [r for r in build_shots_blocked_stat_rows(conn) if r.league_id == league_id]
    return _append_stat_features(base, stats, target_rows, virtual_row, prior=3.1, rolling=True)


def main() -> None:
    conn = duckdb.connect(str(DB_PATH), read_only=True)

    print(f"{'ventana':<10} {'baseline Under':>18} {'baseline Over':>18} {'blocked Under':>18} {'blocked Over':>18}")
    for cutoff_str, test_end_str, label in ANNUAL_WINDOWS:
        cutoff = datetime.strptime(cutoff_str, "%Y-%m-%d")
        test_end = datetime.strptime(test_end_str, "%Y-%m-%d")

        base_picks, _ = backtest_league(conn, LEAGUE_ID, cutoff, test_end=test_end)
        blocked_override = (
            lambda conn, rows, lid, vr, vref=None: build_cards_rows_with_blocked(conn, rows, lid, virtual_row=vr, virtual_referee_id=vref),
            LALIGA2_CARDS_FEATURE_NAMES,
        )
        blocked_picks, _ = backtest_league(conn, LEAGUE_ID, cutoff, test_end=test_end, cards_override=blocked_override)

        def fmt(picks, side):
            sub = [p for p in picks if p["market"] == "Cards Over/Under" and p["seleccion"].startswith(side)]
            if not sub:
                return "n=0"
            s = summarize(sub)
            return f"n={s['n']:>3} roi={s['roi_pct']:+.2f}%"

        print(f"{label:<10} {fmt(base_picks,'Under'):>18} {fmt(base_picks,'Over'):>18} {fmt(blocked_picks,'Under'):>18} {fmt(blocked_picks,'Over'):>18}")


if __name__ == "__main__":
    main()
