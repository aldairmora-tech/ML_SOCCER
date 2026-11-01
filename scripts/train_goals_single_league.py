"""Primer modelo de goles para UNA liga, usando la data ya limpiada por
scripts/clean_league_data.py. Reusa el harness walk-forward existente
(models/walk_forward.py) para comparar baselines vs. Dixon-Coles antes de
decidir si hace falta calibrar xi/home_advantage especificos de la liga.

Uso:
    python scripts/train_goals_single_league.py --league-id 564 \
        --min-season 2017/2018 --exclude-season 2016/2017
"""

import argparse
from pathlib import Path

import duckdb

from features.goals_target import GoalsTargetRow
from models.dixon_coles import DixonColesConfig
from models.walk_forward import (
    compare_models,
    prediction_records_baselines,
    prediction_records_dc,
)
from scripts.clean_league_data import load_clean_fixtures

DB_PATH = Path(__file__).resolve().parents[1] / "data" / "football.duckdb"


def to_target_rows(df) -> list[GoalsTargetRow]:
    return [
        GoalsTargetRow(
            fixture_id=int(r.fixture_id),
            league_id=int(r.league_id),
            starting_at=r.starting_at.to_pydatetime(),
            home_team_id=int(r.home_team_id),
            away_team_id=int(r.away_team_id),
            home_goals=int(r.home_goals),
            away_goals=int(r.away_goals),
            season_id=int(r.season_id),
        )
        for r in df.itertuples()
    ]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--league-id", type=int, required=True)
    parser.add_argument("--min-season", default=None)
    parser.add_argument("--exclude-season", action="append", default=[])
    parser.add_argument("--n-windows", type=int, default=6)
    args = parser.parse_args()

    db = duckdb.connect(str(DB_PATH), read_only=True)
    df = load_clean_fixtures(
        db,
        league_id=args.league_id,
        min_season=args.min_season,
        exclude_seasons=args.exclude_season,
    )
    target_rows = to_target_rows(df)

    print(f"\n=== Walk-forward goles, liga {args.league_id} ({len(target_rows)} partidos) ===\n")

    base_records = prediction_records_baselines(target_rows)
    dc_records = prediction_records_dc(
        target_rows,
        league_ids=[args.league_id],
        config=DixonColesConfig(),
        n_windows=args.n_windows,
    )

    dc_fixture_ids = {r.fixture_id for r in dc_records}
    all_records = base_records + dc_records
    table = compare_models(
        all_records,
        ["league_base", "team_poisson", "dixon_coles"],
        fixture_ids=dc_fixture_ids,
    )

    for model, metrics in table.items():
        print(f"-- {model} --")
        for k, v in metrics.items():
            print(f"  {k}: {v}")
        print()


if __name__ == "__main__":
    main()
