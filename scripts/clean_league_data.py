"""Limpieza de fixtures por liga, pensada para el flujo de 'un modelo por liga'.

Reglas de limpieza (decididas para La Liga, reports internos de esta sesion):
  - Solo partidos finalizados con marcador: state_short_name in (FT, AET, FTP)
    y home_goals/away_goals no nulos.
  - Se excluye la temporada en curso (incompleta) automaticamente: una
    temporada se considera "en curso" si tiene AL MENOS UN partido en estado
    NS (not started) -- NO un umbral fijo de partidos. Ligas con formato
    irregular (ej. Argentina: temporadas completas de 135 o 276 partidos por
    cambios de formato/COVID) rompen un umbral fijo tipo "< 300 = incompleta"
    -- una temporada real puede tener pocos partidos y estar 100% jugada.
  - Se puede fijar una temporada minima (min_season) para evitar ventanas con
    huecos de referee_id/events, y excluir temporadas puntuales con datos
    defectuosos (exclude_seasons).

Uso:
    python scripts/clean_league_data.py --league-id 564 --min-season 2017/2018 \
        --exclude-season 2016/2017 --out data/processed/clean_fixtures_564.parquet
"""

import argparse
from datetime import datetime
from pathlib import Path

import duckdb
import pandas as pd

DB_PATH = Path(__file__).resolve().parents[1] / "data" / "football.duckdb"
USABLE_STATES = ("FT", "AET", "FTP")


def load_clean_fixtures(
    db: duckdb.DuckDBPyConnection,
    league_id: int,
    min_season: str | None = None,
    exclude_seasons: list[str] | None = None,
    as_of: datetime | None = None,
) -> pd.DataFrame:
    """``as_of``: para servir predicciones EN VIVO (no entrenamiento/backtest).
    Sin ``as_of``, una temporada "en curso" (con algun partido NS) se
    descarta COMPLETA, incluyendo los partidos ya jugados -- correcto para
    reproducibilidad de entrenamiento, pero en produccion deja a los
    modelos que recalculan forma por equipo (team_poisson) sin datos
    recientes durante meses, haciendo que el EWMA de cada equipo caiga por
    debajo de ``min_matches`` y la prediccion colapse al promedio de liga
    para TODOS los partidos de esa liga/fecha (bug detectado en ligas de
    temporada calendario -- K League, J1, etc. -- a mitad de temporada).
    Con ``as_of``, los partidos YA JUGADOS de la temporada en curso que
    ocurrieron antes de esa fecha se conservan; solo se siguen excluyendo
    los que todavia no se jugaron (irrelevante aqui, ya filtrados por
    estado FT/AET/FTP arriba, pero se deja como salvaguarda explicita)."""
    exclude_seasons = exclude_seasons or []

    df = db.sql(
        f"""
        SELECT f.fixture_id, f.league_id, f.season_id, s.name AS season,
               f.starting_at, f.home_team_id, f.away_team_id,
               f.home_goals, f.away_goals, f.state_short_name,
               f.referee_id, f.venue_id, f.is_second_leg, f.neutral_venue
        FROM fixtures f
        JOIN seasons s ON s.season_id = f.season_id
        WHERE f.league_id = {league_id}
          AND f.state_short_name IN {USABLE_STATES}
          AND f.home_goals IS NOT NULL
          AND f.away_goals IS NOT NULL
        ORDER BY f.starting_at
        """
    ).df()

    not_started = db.sql(
        f"""
        SELECT DISTINCT s.name AS season
        FROM fixtures f
        JOIN seasons s ON s.season_id = f.season_id
        WHERE f.league_id = {league_id} AND f.state_short_name = 'NS'
        """
    ).df()["season"].tolist()

    all_seasons = set(df["season"].unique())
    dropped_incomplete = sorted(s for s in all_seasons if s in not_started)
    complete_seasons = all_seasons - set(dropped_incomplete)

    # Temporadas "en curso" en el sentido que nos importa para as_of: las
    # detectadas automaticamente (algun partido NS) y las excluidas a mano
    # en el manifiesto que ADEMAS siguen en curso (manifiestos como el de
    # K League listan "2026" en exclude_seasons de forma redundante con la
    # deteccion automatica). Una temporada excluida manualmente que YA
    # termino (ej. La Liga 2016/2017, excluida por calidad de datos) nunca
    # se resucita via as_of -- esa exclusion es intencional y no tiene nada
    # que ver con el gap de forma reciente que as_of busca evitar.
    in_progress_seasons = set(dropped_incomplete) | (set(exclude_seasons) & set(not_started))

    if as_of is not None:
        in_progress_mask = df["season"].isin(in_progress_seasons)
        drop_mask = in_progress_mask & (df["starting_at"] >= as_of)
        df = df[~drop_mask]
        dropped_incomplete = sorted(
            s for s in in_progress_seasons if not (df["season"] == s).any()
        )
        exclude_seasons = [s for s in exclude_seasons if s not in in_progress_seasons]
    else:
        df = df[df["season"].isin(complete_seasons)]

    if exclude_seasons:
        df = df[~df["season"].isin(exclude_seasons)]

    if min_season:
        df = df[df["season"] >= min_season]

    print(f"Temporadas incompletas descartadas (en curso): {dropped_incomplete}")
    print(f"Temporadas excluidas manualmente: {exclude_seasons}")
    print(f"Temporada minima: {min_season}")
    print(f"Partidos finales: {len(df)} | Temporadas: {sorted(df['season'].unique())}")

    return df.reset_index(drop=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--league-id", type=int, required=True)
    parser.add_argument("--min-season", default=None)
    parser.add_argument("--exclude-season", action="append", default=[])
    parser.add_argument("--out", default=None)
    args = parser.parse_args()

    db = duckdb.connect(str(DB_PATH), read_only=True)
    df = load_clean_fixtures(
        db,
        league_id=args.league_id,
        min_season=args.min_season,
        exclude_seasons=args.exclude_season,
    )

    print()
    print(df.describe(include="all").to_string())
    print()
    print("Nulos por columna:")
    print(df.isnull().sum().to_string())

    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        df.to_parquet(out_path, index=False)
        print(f"\nGuardado en {out_path}")


if __name__ == "__main__":
    main()
