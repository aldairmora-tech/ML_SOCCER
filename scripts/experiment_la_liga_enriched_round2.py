"""Ronda 3 de features 'prestadas' para La Liga (564): a diferencia de la
Ronda 2 original (SOT, tiros bloqueados, crosses, XI -- las 4 descartadas,
ver picks_log/DIAGNOSTICO_LA_LIGA_564.md), esta prueba 5 features que
EXISTEN en el proyecto (nativas de otras ligas) pero nunca se probaron
aca: posesion (corners, Saudi/944), pases (corners, Ligue1/301), atajadas
(cards, Belgica/208), tiros fuera (cards, Uruguay/770), offsides (cards,
Dinamarca/271).

Valida en 3 ventanas disjuntas (agrega la ventana fresca W3 2025-26 a las
2 originales), igual rigor que el resto del proceso liga-por-liga. Reusa
el harness de scripts/backtest_historical_roi_v1.py.

Uso:
    python scripts/experiment_la_liga_enriched_round2.py
"""

from datetime import datetime

import duckdb

from scripts.backtest_historical_roi_v1 import DB_PATH, backtest_league, summarize
from scripts.train_saudi_production import (
    CORNERS_FEATURE_NAMES as SAUDI_CORNERS_FEATURE_NAMES,
    build_saudi_corners_rows_with_possession,
)
from scripts.train_ligue1_production import (
    CORNERS_FEATURE_NAMES as LIGUE1_CORNERS_FEATURE_NAMES,
    build_corners_rows_with_passes,
)
from scripts.train_belgium_production import (
    CARDS_FEATURE_NAMES as BELGIUM_CARDS_FEATURE_NAMES,
    build_belgium_cards_rows_with_saves,
)
from scripts.train_uruguay_production import (
    CARDS_FEATURE_NAMES as URUGUAY_CARDS_FEATURE_NAMES,
    build_uruguay_cards_rows_with_off_target,
)
from scripts.train_denmark_production import (
    CARDS_FEATURE_NAMES as DENMARK_CARDS_FEATURE_NAMES,
    build_denmark_cards_rows_with_offsides,
)

LEAGUE_ID = 564
WINDOWS = [
    ("2021-10-24", "2023-10-24", "W1"),
    ("2023-10-24", "2025-10-24", "W2"),
    ("2025-10-24", "2026-10-25", "W3"),
]

FEATURES = [
    ("possession (corners, Saudi/944)", build_saudi_corners_rows_with_possession, SAUDI_CORNERS_FEATURE_NAMES, "corners_override"),
    ("passes (corners, Ligue1/301)", build_corners_rows_with_passes, LIGUE1_CORNERS_FEATURE_NAMES, "corners_override"),
    ("saves (cards, Belgica/208)", build_belgium_cards_rows_with_saves, BELGIUM_CARDS_FEATURE_NAMES, "cards_override"),
    ("off_target (cards, Uruguay/770)", build_uruguay_cards_rows_with_off_target, URUGUAY_CARDS_FEATURE_NAMES, "cards_override"),
    ("offsides (cards, Dinamarca/271)", build_denmark_cards_rows_with_offsides, DENMARK_CARDS_FEATURE_NAMES, "cards_override"),
]


def main() -> None:
    conn = duckdb.connect(str(DB_PATH), read_only=True)

    for label_feat, builder, feature_names, override_kind in FEATURES:
        print(f"\n{'=' * 78}\nFeature: {label_feat}\n{'=' * 78}")
        override = (builder, feature_names)
        kwargs = {override_kind: override}
        for cutoff_str, test_end_str, label in WINDOWS:
            cutoff = datetime.strptime(cutoff_str, "%Y-%m-%d")
            test_end = datetime.strptime(test_end_str, "%Y-%m-%d")
            picks, stats = backtest_league(conn, LEAGUE_ID, cutoff, test_end=test_end, **kwargs)
            overall = summarize(picks)
            print(f"  {label} ({cutoff_str}->{test_end_str}): train={stats['n_train']} test={stats['n_test']} "
                  f"-> n={overall['n']} profit={overall['profit']:+.2f}u roi={overall['roi_pct']:+.2f}%")
            market = "Corners Over/Under" if override_kind == "corners_override" else "Cards Over/Under"
            sub = [p for p in picks if p["market"] == market]
            if sub:
                s = summarize(sub)
                print(f"      {market:<20} n={s['n']:>5} roi={s['roi_pct']:>+7.2f}%")


if __name__ == "__main__":
    main()
