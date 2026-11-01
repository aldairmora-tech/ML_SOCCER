"""Valida, con el mismo rigor que el resto del proyecto (ventanas anuales
disjuntas 2023-24/2024-25/2025-26 -- el panel estandar para Cards, cuya
cuota confiable solo cubre desde ~2023), si la feature XI/lineup que ya
esta NATIVAMENTE en produccion para Cards en 3 ligas (462 Portugal, 573
Suecia, 9 Championship) realmente aporta algo vs. el cards_builder
generico (sin XI). Mismo patron que
scripts/experiment_premier_xi_cards_validate.py, pero aqui "CON XI" es
el override=None (registro de produccion) y "SIN XI" es el override
explicito al builder generico -- lo inverso de Premier, porque en estas
3 ligas XI ya es la config por defecto.

Uso:
    python scripts/validate_native_xi_cards.py
"""

from datetime import datetime

import duckdb

from scripts.backtest_historical_roi_v1 import DB_PATH, backtest_league, summarize
from scripts.train_cards_single_league import CARDS_FEATURE_NAMES as GENERIC_CARDS_FEATURE_NAMES
from scripts.train_cards_single_league import build_cards_rows as generic_build_cards_rows
from scripts.train_portugal_production import CARDS_FEATURE_NAMES as PORTUGAL_CARDS_FEATURE_NAMES
from scripts.train_portugal_production import build_cards_rows_with_xi as portugal_build_cards_xi
from scripts.train_sweden_production import CARDS_FEATURE_NAMES as SWEDEN_CARDS_FEATURE_NAMES
from scripts.train_sweden_production import build_sweden_cards_rows_with_xi
from scripts.train_championship_production import CARDS_FEATURE_NAMES as CHAMPIONSHIP_CARDS_FEATURE_NAMES
from scripts.train_championship_production import build_cards_rows_with_xi as championship_build_cards_xi

WINDOWS = [
    ("2023-10-24", "2024-10-24", "W1 2023-24"),
    ("2024-10-24", "2025-10-24", "W2 2024-25"),
    ("2025-10-24", "2026-10-24", "W3 2025-26"),
]

def generic_cards_builder(conn, target_rows, league_id, virtual_row=None, virtual_referee_id=None):
    """Wrapper: la firma posicional del harness es (conn, target_rows,
    league_id, virtual_row, virtual_referee_id) -- el build_cards_rows
    generico tiene cards_form_half_life_days en esa 4ta posicion, asi que
    hay que pasar todo por keyword para no pisar el half_life default."""
    return generic_build_cards_rows(
        conn, target_rows, league_id,
        virtual_row=virtual_row, virtual_referee_id=virtual_referee_id,
    )


def championship_cards_builder(conn, target_rows, league_id, virtual_row=None, virtual_referee_id=None):
    """Produccion usa half_life=20.0 explicito para esta liga
    (scripts/predict_per_league.py linea 139), no el default del modulo."""
    return championship_build_cards_xi(
        conn, target_rows, league_id, cards_form_half_life_days=20.0,
        virtual_row=virtual_row, virtual_referee_id=virtual_referee_id,
    )


LEAGUES = [
    (462, "Liga Portugal", portugal_build_cards_xi, PORTUGAL_CARDS_FEATURE_NAMES),
    (573, "Allsvenskan / Suecia", build_sweden_cards_rows_with_xi, SWEDEN_CARDS_FEATURE_NAMES),
    (9, "Championship", championship_cards_builder, CHAMPIONSHIP_CARDS_FEATURE_NAMES),
]


def run(conn, league_id, label_tag, cards_override):
    print(f"\n{'=' * 90}\nLiga {league_id} -- {label_tag}\n{'=' * 90}")
    for cutoff_str, test_end_str, label in WINDOWS:
        cutoff = datetime.strptime(cutoff_str, "%Y-%m-%d")
        test_end = datetime.strptime(test_end_str, "%Y-%m-%d")
        picks, stats = backtest_league(
            conn, league_id, cutoff, test_end=test_end,
            cards_override=cards_override,
        )
        cards = [p for p in picks if p["market"] == "Cards Over/Under"]
        s = summarize(cards)
        for side in ("Over", "Under"):
            side_picks = [p for p in cards if p["seleccion"] == side]
            ss = summarize(side_picks)
            print(
                f"  {label:<12} train={stats['n_train']:>5} test={stats['n_test']:>4} -> "
                f"Cards {side:<5} n={ss['n']:>5} {ss['wins']}/{ss['losses']} "
                f"profit={ss['profit']:+.2f}u roi={ss['roi_pct']:>+7.2f}%"
            )
        print(
            f"  {'POOLED':<12} -> Cards ALL   n={s['n']:>5} {s['wins']}/{s['losses']} "
            f"profit={s['profit']:+.2f}u roi={s['roi_pct']:>+7.2f}%"
        )


def main() -> None:
    conn = duckdb.connect(str(DB_PATH), read_only=True)
    for league_id, label, xi_builder, xi_features in LEAGUES:
        run(conn, league_id, "SIN XI (generico, ablacion)", (generic_cards_builder, GENERIC_CARDS_FEATURE_NAMES))
        run(conn, league_id, "CON XI (produccion actual)", (xi_builder, xi_features))


if __name__ == "__main__":
    main()
