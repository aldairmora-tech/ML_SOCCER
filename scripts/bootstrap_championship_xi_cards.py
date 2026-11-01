"""Bootstrap de la diferencia pooled CON XI vs SIN XI en Cards para
Championship (9), cerrando el pendiente de validate_native_xi_cards.py.
Bootstrap pareado por partido (mismo fixture test-set en ambas config,
aunque el set de picks puede diferir levemente por EV>0) -- aqui usamos
bootstrap simple no pareado sobre el pool de profits de cada config,
que es el mismo patron usado en el resto del proyecto.
"""
from datetime import datetime
import random

import duckdb

from scripts.backtest_historical_roi_v1 import DB_PATH, backtest_league
from scripts.train_cards_single_league import CARDS_FEATURE_NAMES as GENERIC_CARDS_FEATURE_NAMES
from scripts.train_cards_single_league import build_cards_rows as generic_build_cards_rows
from scripts.train_championship_production import CARDS_FEATURE_NAMES as CHAMPIONSHIP_CARDS_FEATURE_NAMES
from scripts.train_championship_production import build_cards_rows_with_xi as championship_build_cards_xi

LEAGUE_ID = 9
WINDOWS = [
    ("2023-10-24", "2024-10-24", "W1"),
    ("2024-10-24", "2025-10-24", "W2"),
    ("2025-10-24", "2026-10-24", "W3"),
]


def generic_cards_builder(conn, target_rows, league_id, virtual_row=None, virtual_referee_id=None):
    return generic_build_cards_rows(conn, target_rows, league_id, virtual_row=virtual_row, virtual_referee_id=virtual_referee_id)


def championship_cards_builder(conn, target_rows, league_id, virtual_row=None, virtual_referee_id=None):
    return championship_build_cards_xi(conn, target_rows, league_id, cards_form_half_life_days=20.0, virtual_row=virtual_row, virtual_referee_id=virtual_referee_id)


def pooled_profits(conn, cards_override):
    profits = []
    for cutoff_str, test_end_str, _ in WINDOWS:
        cutoff = datetime.strptime(cutoff_str, "%Y-%m-%d")
        test_end = datetime.strptime(test_end_str, "%Y-%m-%d")
        picks, _ = backtest_league(conn, LEAGUE_ID, cutoff, test_end=test_end, cards_override=cards_override)
        for p in picks:
            if p["market"] == "Cards Over/Under":
                profits.append(p["profit"])
    return profits


def bootstrap_roi(profits, n_sim=10000, seed=7):
    random.seed(seed)
    n = len(profits)
    boot = []
    for _ in range(n_sim):
        s = sum(random.choice(profits) for _ in range(n))
        boot.append(100 * s / n)
    boot.sort()
    return boot[int(0.025 * n_sim)], boot[int(0.975 * n_sim)]


def main():
    conn = duckdb.connect(str(DB_PATH), read_only=True)
    sin_xi = pooled_profits(conn, (generic_cards_builder, GENERIC_CARDS_FEATURE_NAMES))
    con_xi = pooled_profits(conn, (championship_cards_builder, CHAMPIONSHIP_CARDS_FEATURE_NAMES))

    for label, profits in [("SIN XI", sin_xi), ("CON XI", con_xi)]:
        n = len(profits)
        roi = 100 * sum(profits) / n
        lo, hi = bootstrap_roi(profits)
        print(f"{label}: n={n} roi={roi:+.2f}%  bootstrap 95% CI=[{lo:+.2f}%, {hi:+.2f}%]")

    # bootstrap de la DIFERENCIA (muestreo independiente de cada pool, ya
    # que los sets de picks no son pareados 1-a-1 por EV>0 distinto)
    random.seed(7)
    n_sim = 10000
    diffs = []
    for _ in range(n_sim):
        s_sin = sum(random.choice(sin_xi) for _ in range(len(sin_xi)))
        s_con = sum(random.choice(con_xi) for _ in range(len(con_xi)))
        diffs.append(100 * s_con / len(con_xi) - 100 * s_sin / len(sin_xi))
    diffs.sort()
    lo, hi = diffs[int(0.025 * n_sim)], diffs[int(0.975 * n_sim)]
    p_diff_le_0 = sum(1 for d in diffs if d <= 0) / n_sim
    print(f"\nDiferencia (CON XI - SIN XI) pooled ROI: bootstrap 95% CI=[{lo:+.2f}%, {hi:+.2f}%]")
    print(f"P(diferencia <= 0) = {p_diff_le_0:.4f}")


if __name__ == "__main__":
    main()
