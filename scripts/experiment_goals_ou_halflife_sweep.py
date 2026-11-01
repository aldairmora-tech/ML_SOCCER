"""Experimento 2026-10-27: barrido de half_life_days del modelo de GOLES
(team_poisson) para Veikkausliiga (292), evaluando el mercado Goals
Over/Under (nunca explorado, ver scripts/experiment_goals_over_under.py).
Produccion usa 180 dias (el mismo half-life que 1X2 -- nunca se tuneo
especificamente para totales). Idea: un half-life mas corto podria
capturar mejor las rachas de "muchos/pocos goles" que el usuario senala
como conocidas en esta liga, en vez de una media suavizada a 180 dias.

Uso:
    python scripts/experiment_goals_ou_halflife_sweep.py
"""

from datetime import datetime

import duckdb

from scripts.experiment_goals_over_under import WINDOWS, load_manifest, run_window

LEAGUE_ID = 292
HALF_LIVES = [20.0, 30.0, 45.0, 60.0, 90.0, 120.0, 180.0, 250.0]


def main() -> None:
    conn = duckdb.connect("data/football.duckdb", read_only=True)
    manifest = load_manifest(LEAGUE_ID)

    for hl in HALF_LIVES:
        print(f"\n{'='*78}\nhalf_life_days (goles) = {hl}\n{'='*78}")
        for cutoff_str, test_end_str, label in WINDOWS:
            cutoff = datetime.strptime(cutoff_str, "%Y-%m-%d")
            test_end = datetime.strptime(test_end_str, "%Y-%m-%d")
            run_window(conn, LEAGUE_ID, manifest, cutoff, test_end, f"{label} ({cutoff_str}->{test_end_str})", half_life_override=hl)


if __name__ == "__main__":
    main()
