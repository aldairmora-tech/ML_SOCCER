"""Ronda 2 para Liga Portugal (462): probar las features "prestadas" de
otras ligas aplicables a Corners (SOT de La Liga 2/567, crosses de
Argentina/636), validadas en las 2 ventanas disjuntas grandes (2021-23,
2023-25). Mismo patron que scripts/experiment_premier_enriched.py.

Nota: esta liga ES la fuente original de la feature de XI en Cards
(scripts/train_portugal_production.build_cards_rows_with_xi, ya usada
nativamente en produccion aqui) -- XI no es "prestada" en esta liga, se
omite. "Tiros bloqueados en Cards" tampoco se prueba porque requeriria
reemplazar la feature nativa XI por una completamente distinta sin
evidencia previa de que aplique aqui; se deja fuera de este experimento
para no mezclar conclusiones (la Ronda 2 de este proyecto se centra en
features de Corners para esta liga).

Uso:
    python scripts/experiment_ligaportugal_enriched.py
"""

from datetime import datetime

import duckdb

from scripts.backtest_historical_roi_v1 import DB_PATH, backtest_league, summarize
from scripts.train_la_liga2_production import (
    CORNERS_FEATURE_NAMES as LALIGA2_CORNERS_FEATURE_NAMES,
    build_corners_rows_with_sot,
)
from scripts.train_argentina_production import (
    CORNERS_FEATURE_NAMES as ARG_CORNERS_FEATURE_NAMES,
    build_corners_rows_with_crosses,
)

LEAGUE_ID = 462
WINDOWS = [
    ("2021-10-24", "2023-10-24", "W1"),
    ("2023-10-24", "2025-10-24", "W2"),
]

EXPERIMENTS = [
    ("SOT en Corners (prestada de La Liga 2/567)", (build_corners_rows_with_sot, LALIGA2_CORNERS_FEATURE_NAMES), None),
    ("Crosses precisos en Corners (prestada de Argentina/636)", (build_corners_rows_with_crosses, ARG_CORNERS_FEATURE_NAMES), None),
]


def main() -> None:
    conn = duckdb.connect(str(DB_PATH), read_only=True)

    for name, corners_override, cards_override in EXPERIMENTS:
        print(f"\n{'=' * 78}\n{name}\n{'=' * 78}")
        for cutoff_str, test_end_str, label in WINDOWS:
            cutoff = datetime.strptime(cutoff_str, "%Y-%m-%d")
            test_end = datetime.strptime(test_end_str, "%Y-%m-%d")
            picks, stats = backtest_league(
                conn, LEAGUE_ID, cutoff, test_end=test_end,
                corners_override=corners_override, cards_override=cards_override,
            )
            overall = summarize(picks)
            print(f"\n-- {label}: {cutoff_str} -> {test_end_str} -- train={stats['n_train']} test={stats['n_test']}")
            print(f"   TOTAL: {overall['wins']}/{overall['losses']} profit={overall['profit']:+.2f}u roi={overall['roi_pct']:+.2f}% (n={overall['n']})")
            for market in ("Corners Over/Under", "Cards Over/Under", "1X2 (goles)"):
                sub = [p for p in picks if p["market"] == market]
                if not sub:
                    continue
                s = summarize(sub)
                print(f"     {market:<20} n={s['n']:>5} roi={s['roi_pct']:>+7.2f}%")
                if market == "Corners Over/Under":
                    for side in ("Over", "Under"):
                        side_sub = [p for p in sub if p["seleccion"].startswith(side)]
                        if side_sub:
                            ss = summarize(side_sub)
                            print(f"         {side:<8} n={ss['n']:>5} roi={ss['roi_pct']:>+7.2f}%")


if __name__ == "__main__":
    main()
