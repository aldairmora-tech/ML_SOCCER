"""Experimento 2026-10-27: barrido de corners_form_half_life_days para
China Super League (989). Produccion usa 30.0 dias (muy corto) con SOT
nativo (build_china_corners_rows). El mercado Corners esta excluido del
todo hoy (pooled negativo en las 3 ventanas) y una busqueda exhaustiva por
combinaciones de linea (hasta 5 a la vez, ambos lados) no encontro NINGUNA
combinacion positiva en las 3 ventanas -- se prueba si el half-life es la
causa antes de darla por confirmada muerta como Chile/663.

Uso:
    python scripts/experiment_china_corners_halflife.py
"""

from datetime import datetime

import duckdb

from scripts.backtest_historical_roi_v1 import DB_PATH, backtest_league, summarize
from scripts.train_corners_single_league import build_corners_rows
from scripts.train_china_superleague_production import CORNERS_FEATURE_NAMES, _append_stat_features
from features.team_match_stats import build_shots_on_target_stat_rows

LEAGUE_ID = 989
WINDOWS = [
    ("2019-10-24", "2021-10-24", "W0"),
    ("2021-10-24", "2023-10-24", "W1"),
    ("2023-10-24", "2025-10-24", "W2"),
]
HALF_LIVES = [15.0, 30.0, 45.0, 60.0, 90.0, 120.0, 180.0]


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
        print(f"\n{'='*78}\nhalf_life_days = {hl}\n{'='*78}")
        corners_override = (make_builder(hl), CORNERS_FEATURE_NAMES)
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
            # guarda picks crudos para el analisis de combinaciones de linea despues
            tag = f"china_hl{int(hl)}_{label}"
            import json
            from pathlib import Path
            out_path = Path("picks_log") / f"backtest_historico_{tag}.json"
            out_path.write_text(json.dumps({"picks": picks}, default=str), encoding="utf-8")


if __name__ == "__main__":
    main()
