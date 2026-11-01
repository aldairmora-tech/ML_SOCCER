"""Experimento 2026-10-27: ultimas 3 features de Cards nunca probadas en
Veikkausliiga (292) -- blocked-shots (de La Liga2/567), XI/lineup (de
Championship/-), off-target (de Uruguay/770) -- cada una con barrido de
half-life. Ya se probo "saves" (nativa de esta liga) sin exito. Guarda
picks crudos para combo search de linea despues (mismo patron que corners).

Uso:
    python scripts/experiment_veikkausliiga_cards_features.py
"""

import json
from datetime import datetime
from pathlib import Path

import duckdb

from features.new_stats import build_shots_blocked_stat_rows
from scripts.backtest_historical_roi_v1 import DB_PATH, backtest_league, summarize
from scripts.train_cards_single_league import build_cards_rows
from scripts.train_championship_production import build_cards_rows_with_xi
from scripts.train_championship_production import CARDS_FEATURE_NAMES as CHAMPIONSHIP_CARDS_FEATURE_NAMES
from scripts.train_la_liga2_production import _append_stat_features
from scripts.train_la_liga2_production import CARDS_FEATURE_NAMES as LALIGA2_CARDS_FEATURE_NAMES
from scripts.train_uruguay_production import build_uruguay_cards_rows_with_off_target
from scripts.train_uruguay_production import CARDS_FEATURE_NAMES as URUGUAY_CARDS_FEATURE_NAMES

LEAGUE_ID = 292
WINDOWS = [
    ("2019-10-24", "2021-10-24", "W0"),
    ("2021-10-24", "2023-10-24", "W1"),
    ("2023-10-24", "2025-10-24", "W2"),
]
HALF_LIVES = [20.0, 30.0, 45.0, 60.0, 90.0, 120.0, 180.0, 250.0]


def build_cards_rows_with_blocked(conn, target_rows, league_id, virtual_row=None, virtual_referee_id=None, cards_form_half_life_days=60.0):
    base = build_cards_rows(
        conn, target_rows, league_id,
        cards_form_half_life_days=cards_form_half_life_days,
        include_trailing=False, virtual_row=virtual_row, virtual_referee_id=virtual_referee_id,
    )
    stats = [r for r in build_shots_blocked_stat_rows(conn) if r.league_id == league_id]
    return _append_stat_features(base, stats, target_rows, virtual_row, prior=3.1, rolling=True)


VARIANTS = {
    "blocked": (build_cards_rows_with_blocked, LALIGA2_CARDS_FEATURE_NAMES),
    "xi": (build_cards_rows_with_xi, CHAMPIONSHIP_CARDS_FEATURE_NAMES),
    "off_target": (build_uruguay_cards_rows_with_off_target, URUGUAY_CARDS_FEATURE_NAMES),
}


def main() -> None:
    conn = duckdb.connect(str(DB_PATH), read_only=True)

    for feat_name, (builder_fn, feat_names) in VARIANTS.items():
        for hl in HALF_LIVES:
            print(f"\n{'='*78}\n{feat_name} half_life_days={hl}\n{'='*78}")
            cards_override = (
                lambda conn, rows, lid, vr, vref=None, *, _b=builder_fn, _hl=hl: _b(conn, rows, lid, virtual_row=vr, virtual_referee_id=vref, cards_form_half_life_days=_hl),
                feat_names,
            )
            for cutoff_str, test_end_str, label in WINDOWS:
                cutoff = datetime.strptime(cutoff_str, "%Y-%m-%d")
                test_end = datetime.strptime(test_end_str, "%Y-%m-%d")
                picks, stats = backtest_league(
                    conn, LEAGUE_ID, cutoff, test_end=test_end,
                    cards_override=cards_override,
                )
                under = [p for p in picks if p["market"] == "Cards Over/Under" and p["seleccion"].startswith("Under")]
                over = [p for p in picks if p["market"] == "Cards Over/Under" and p["seleccion"].startswith("Over")]
                su = summarize(under) if under else {"n": 0, "roi_pct": None}
                so = summarize(over) if over else {"n": 0, "roi_pct": None}
                ru = f"{su['roi_pct']:+.2f}%" if su["n"] else "   -   "
                ro = f"{so['roi_pct']:+.2f}%" if so["n"] else "   -   "
                print(f"  {label} ({cutoff_str}->{test_end_str}): Under n={su['n']:>4} roi={ru:>9}   Over n={so['n']:>4} roi={ro:>9}")
                tag = f"veikkausliiga_cards_{feat_name}_hl{int(hl)}_{label}"
                Path("picks_log").joinpath(f"backtest_historico_{tag}.json").write_text(
                    json.dumps({"picks": picks}, default=str), encoding="utf-8",
                )


if __name__ == "__main__":
    main()
