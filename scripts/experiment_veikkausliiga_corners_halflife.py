"""Experimento 2026-10-27: barrido de corners_form_half_life_days para
Veikkausliiga/Finlandia (292), una de las ligas "desierto" (hoy no genera
ni un pick: Corners excluido del todo, Cards nunca dispara). Produccion
usa 180 dias, generico (sin feature nativa). Se guardan los picks crudos
de cada half-life para despues correr la busqueda de combinaciones de
linea sobre cada uno (igual metodologia que China/989).

Uso:
    python scripts/experiment_veikkausliiga_corners_halflife.py
"""

import json
from datetime import datetime
from pathlib import Path

import duckdb

from scripts.backtest_historical_roi_v1 import DB_PATH, backtest_league, summarize
from scripts.train_corners_single_league import CORNERS_FEATURE_NAMES, build_corners_rows

LEAGUE_ID = 292
WINDOWS = [
    ("2019-10-24", "2021-10-24", "W0"),
    ("2021-10-24", "2023-10-24", "W1"),
    ("2023-10-24", "2025-10-24", "W2"),
]
HALF_LIVES = [30.0, 45.0, 60.0, 90.0, 120.0, 180.0, 250.0]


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
            tag = f"veikkausliiga_hl{int(hl)}_{label}"
            Path("picks_log").joinpath(f"backtest_historico_{tag}.json").write_text(
                json.dumps({"picks": picks}, default=str), encoding="utf-8",
            )


if __name__ == "__main__":
    main()
