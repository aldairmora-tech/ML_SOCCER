"""Feature de rating Elo por equipo (mercado de goles), calculada en orden
ESTRICTAMENTE cronologico: el rating usado como feature del partido en
fecha T es el estado acumulado SOLO con partidos `starting_at < T` (dos
partidos con el mismo timestamp NO se ven entre si). Ver
tests/test_no_leakage.py para la garantia anti-fuga de esta familia.

Pool de ratings UNICA POR EQUIPO (`team_id`), no separada por liga. El
Barcelona es el mismo equipo el sabado en Liga y el martes en Champions --
fragmentar por `(league_id, team_id)` deja a las competiciones continentales
(6-10 partidos por temporada, arrancando siempre del rating inicial) con la
peor estimacion de fuerza, justo donde mas hace falta. El modelo consume la
DIFERENCIA de Elo dentro de un partido (ambos equipos vienen del mismo
entorno), no una comparacion absoluta entre ligas -- los cruces
continentales, ademas, actuan como puente real entre las escalas de las
ligas domesticas.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from features.elo import EloConfig, update_ratings
from features.goals_target import GoalsTargetRow


@dataclass(frozen=True)
class EloFeatureRow:
    fixture_id: int
    league_id: int
    starting_at: datetime
    home_team_id: int
    away_team_id: int
    home_elo_prior: float
    away_elo_prior: float


def build_elo_features(target_rows: list[GoalsTargetRow], config: EloConfig) -> list[EloFeatureRow]:
    ordered = sorted(target_rows, key=lambda r: (r.starting_at, r.fixture_id))

    ratings: dict[int, float] = {}  # team_id -> rating (pool unica, sin importar la liga)

    output: list[EloFeatureRow] = []
    i = 0
    n = len(ordered)
    while i < n:
        # Partidos con el MISMO starting_at se procesan como un bloque:
        # ninguno ve al otro, y todos actualizan el estado recien despues de
        # que el bloque completo ya calculo sus features.
        j = i
        while j < n and ordered[j].starting_at == ordered[i].starting_at:
            j += 1
        batch = ordered[i:j]

        priors: dict[int, tuple[float, float]] = {}
        for row in batch:
            home_prior = ratings.get(row.home_team_id, config.initial_rating)
            away_prior = ratings.get(row.away_team_id, config.initial_rating)
            priors[row.fixture_id] = (home_prior, away_prior)
            output.append(
                EloFeatureRow(
                    fixture_id=row.fixture_id,
                    league_id=row.league_id,
                    starting_at=row.starting_at,
                    home_team_id=row.home_team_id,
                    away_team_id=row.away_team_id,
                    home_elo_prior=home_prior,
                    away_elo_prior=away_prior,
                )
            )

        for row in batch:
            home_prior, away_prior = priors[row.fixture_id]
            new_home, new_away = update_ratings(home_prior, away_prior, row.home_goals, row.away_goals, config)
            ratings[row.home_team_id] = new_home
            ratings[row.away_team_id] = new_away

        i = j

    return output
