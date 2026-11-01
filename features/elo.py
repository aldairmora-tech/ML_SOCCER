"""Rating Elo por equipo, con actualizacion por diferencia de goles
(formula World Football Elo Ratings). Ver `build_elo_features` para la
orquestacion cronologica anti-fuga (una pool de ratings POR LIGA, no un
ranking global -- los equipos casi no cruzan entre ligas domesticas, y las
competiciones continentales forman su propia pool independiente).
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class EloConfig:
    """`k_factor` y `home_advantage` son PROVISORIOS -- pendientes de
    calibracion empirica en Fase 4/5 (PROMPT~1.MD: "xi ajustado por
    validacion, no fijado a ojo"; mismo principio ya aplicado a
    `DEFAULT_REFEREE_HALF_LIFE_DAYS` en features/referee.py). `k_factor=20`
    y `home_advantage=100` son los valores de referencia del sistema World
    Football Elo Ratings, un punto de partida razonable, no una calibracion
    propia todavia.

    Sin regresion de temporada (season reset/regression-to-mean): a
    diferencia de las ventanas de Forma (que SI necesitan un parametro
    explicito para el corte de temporada, ver reports/12 y el diseño
    acordado), el rating Elo es estado persistente que representa la fuerza
    subyacente del equipo -- no hay evidencia todavia de que deba resetear
    entre temporadas. Si el backtest de Fase 5 muestra que si hace falta,
    se agrega como parametro nuevo (`season_regression_factor` o similar),
    no se fuerza ahora sin medirlo.
    """

    initial_rating: float = 1500.0
    k_factor: float = 20.0
    home_advantage: float = 100.0


def expected_score(rating_a: float, rating_b: float) -> float:
    """Probabilidad/score esperado de A frente a B, formula Elo estandar
    (base 400). Simetrica: quien llama debe sumar la ventaja de localia al
    rating ANTES de pasarlo aca -- esta funcion no sabe de localia."""
    return 1.0 / (1.0 + 10 ** ((rating_b - rating_a) / 400.0))


def actual_score(goals_for: int, goals_against: int) -> float:
    """1.0 victoria, 0.5 empate, 0.0 derrota."""
    if goals_for > goals_against:
        return 1.0
    if goals_for < goals_against:
        return 0.0
    return 0.5


def goal_difference_multiplier(goal_difference: int) -> float:
    """Multiplicador `G` de la formula World Football Elo Ratings: un
    resultado ajustado (0 o 1 gol de diferencia) no mueve el rating mas que
    un empate reñido; goleadas mueven mas, con retornos decrecientes."""
    diff = abs(goal_difference)
    if diff <= 1:
        return 1.0
    if diff == 2:
        return 1.5
    return (11 + diff) / 8.0


def update_ratings(
    home_rating: float,
    away_rating: float,
    home_goals: int,
    away_goals: int,
    config: EloConfig,
) -> tuple[float, float]:
    """Actualizacion de UN partido, suma cero (lo que gana un equipo lo
    pierde el otro). Devuelve (nuevo_rating_local, nuevo_rating_visitante).
    """
    expected_home = expected_score(home_rating + config.home_advantage, away_rating)
    actual_home = actual_score(home_goals, away_goals)
    g = goal_difference_multiplier(home_goals - away_goals)
    delta = config.k_factor * g * (actual_home - expected_home)
    return home_rating + delta, away_rating - delta
