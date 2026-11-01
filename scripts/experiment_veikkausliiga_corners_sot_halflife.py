"""Experimento 2026-10-27: para Veikkausliiga/Finlandia (292), combinar
SOT (tiros al arco, de La Liga 2/567) con un barrido de half-life -- el
mismo patron que destrabo China (ni el half-life solo ni el SOT solo
alcanzaban, la combinacion si). El generico solo (sin SOT) ya se barrio
en scripts/experiment_veikkausliiga_corners_halflife.py y no encontro
nada en ningun half-life.

Uso:
    python scripts/experiment_veikkausliiga_corners_sot_halflife.py
"""

import json
from datetime import datetime
from pathlib import Path

import duckdb

from scripts.backtest_historical_roi_v1 import DB_PATH, backtest_league, summarize
from scripts.train_corners_single_league import build_corners_rows
from scripts.train_la_liga2_production import _append_stat_features
from features.team_match_stats import build_shots_on_target_stat_rows

LEAGUE_ID = 292
WINDOWS = [
    ("2019-10-24", "2021-10-24", "W0"),
    ("2021-10-24", "2023-10-24", "W1"),
    ("2023-10-24", "2025-10-24", "W2"),
]
HALF_LIVES = [30.0, 45.0, 60.0, 90.0, 120.0, 180.0, 250.0]

FEATURE_NAMES = (
    "own_corners_for_rate", "own_corners_against_rate", "own_corners_rolling5",
    "opp_corners_against_rate", "opp_corners_for_rate", "own_shots_for_rate", "own_corners_per_shot",
    "own_elo", "opp_elo", "own_rest_days", "own_matches_last_14d", "own_league_position", "is_home",
    "own_shots_on_target_for_rate", "own_shots_on_target_against_rate",
)


def make_builder(half_life):
    def builder(conn, target_rows, league_id, virtual_row=None):
        base = build_corners_rows(
            conn, target_rows, league_id,
            corners_form_half_life_days=half_life, include_trailing=False, virtual_row=virtual_row,
        )
        stats = [r for r in build_shots_on_target_stat_rows(conn) if r.league_id == league_id]
        return _append_stat_features(base, stats, target_rows, virtual_row, prior=4.3, rolling=False)
    return builder


def main() -> None:
    conn = duckdb.connect(str(DB_PATH), read_only=True)

    for hl in HALF_LIVES:
        print(f"\n{'='*78}\nhalf_life_days = {hl} (+SOT)\n{'='*78}")
        corners_override = (make_builder(hl), FEATURE_NAMES)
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
            tag = f"veikkausliiga_sot_hl{int(hl)}_{label}"
            Path("picks_log").joinpath(f"backtest_historico_{tag}.json").write_text(
                json.dumps({"picks": picks}, default=str), encoding="utf-8",
            )


if __name__ == "__main__":
    main()
