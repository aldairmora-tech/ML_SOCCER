"""Modelo de goles por competicion UEFA para scripts/predict_european_competition.py.

Champions sigue con TeamMeanPoisson 540/8. Europa y Conference usan una EXCEPCION
aprobada por el usuario el 2026-11-05, NO VALIDADA por la regla de oro: mejoran
mucho el log-loss 1X2, pero incumplen el criterio fijado antes de mirar (ver
picks_log/DIAGNOSTICO_EUROPA_LEAGUE_5.md y DIAGNOSTICO_CONFERENCE_2286.md, y
scripts/experiment_uefa_equipos_sin_historial.py).

Con 540/8, un equipo con peso < 8 en la competicion usa el promedio de esta, asi
que dos equipos asi dan el mismo 1X2 aunque sean muy distintos. Aqui:

  - encoge (Europa): (w*media + k*promedio)/(w+k), sin corte duro.
  - elo (Conference): encoge hacia promedio * exp(+-b * dif_elo / 400), con un
    Elo unico de todas las competiciones. `b` se ajusta con partidos anteriores
    al 1 de julio de la temporada en curso.

Solo cambia goles y 1X2. Corners y tarjetas usan sus propios modelos.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Callable
from datetime import datetime

import numpy as np

from features.goals_target import GoalsTargetRow
from models.baselines import GoalPrediction, TeamMeanPoisson, TeamMeanPoissonConfig

HALF_LIFE, MIN_MATCHES, K_SHRINK = 540.0, 8.0, 8.0
ELO_K, ELO_HOME, ELO_START = 20.0, 65.0, 1500.0
B_DEFAULT, B_MIN_ROWS = 0.5, 200
B_GRID = np.arange(0.0, 2.01, 0.02)

MODELO_ACTUAL, MODELO_ENCOGE, MODELO_ELO = "team_poisson_540_8", "encoge", "elo"
GOALS_MODEL_BY_LEAGUE = {5: MODELO_ENCOGE, 2286: MODELO_ELO}


def goals_model_name(league_id: int) -> str:
    return GOALS_MODEL_BY_LEAGUE.get(league_id, MODELO_ACTUAL)


def _shrink(stats, prior: float, side: str) -> float:
    mean = stats.mean_for if side == "for" else stats.mean_against
    return (stats.weight * mean + K_SHRINK * prior) / (stats.weight + K_SHRINK)


def _soft_landing(lam_h: float, lam_a: float, league_total: float) -> tuple[float, float]:
    """El mismo ajuste de TeamMeanPoisson.predict para lambdas extremas."""
    lam_h, lam_a = max(0.01, lam_h), max(0.01, lam_a)
    if lam_h > 4.5 or lam_a > 4.5:
        return (lam_h + league_total / 2) / 2, (lam_a + league_total / 2) / 2
    return lam_h, lam_a


def _fit_b(history: list[tuple[float, float, float, int, int]]) -> float:
    if len(history) < B_MIN_ROWS:
        return B_DEFAULT
    a = np.array(history, dtype=float)
    d, lh, la, hg, ag = a[:, 0], a[:, 1], a[:, 2], a[:, 3], a[:, 4]
    ll = [float((hg * b * d - lh * np.exp(b * d) + ag * (-b * d) - la * np.exp(-b * d)).sum()) for b in B_GRID]
    return float(B_GRID[int(np.argmax(ll))])


def _season_start(when: datetime) -> datetime:
    return datetime(when.year if when.month >= 7 else when.year - 1, 7, 1)


def _elo_state(conn, target_rows: list[GoalsTargetRow], match_date: datetime) -> tuple[dict[int, float], float]:
    """Elo de todas las competiciones hasta match_date, y `b` de esta competicion."""
    rows = conn.execute(
        """SELECT starting_at, fixture_id, home_team_id, away_team_id, home_goals, away_goals FROM fixtures
           WHERE home_goals IS NOT NULL AND away_goals IS NOT NULL AND state_short_name IN ('FT','AET','FTP')
             AND starting_at < ? ORDER BY starting_at, fixture_id""",
        [match_date],
    ).fetchall()
    target_ids = {r.fixture_id for r in target_rows}
    cutoff = _season_start(match_date)
    elo: dict[int, float] = defaultdict(lambda: ELO_START)
    league_home = league_away = 0.0
    n_league = 0
    history: list[tuple[float, float, float, int, int]] = []

    i = 0
    while i < len(rows):
        j = i
        while j < len(rows) and rows[j][0] == rows[i][0]:
            j += 1
        block = rows[i:j]
        # Los partidos de la misma hora no se ven entre si.
        in_target = [r for r in block if r[1] in target_ids]
        if block[0][0] < cutoff:
            mean_h = league_home / n_league if n_league else 1.25
            mean_a = league_away / n_league if n_league else 1.25
            for r in in_target:
                history.append(((elo[r[2]] - elo[r[3]]) / 400.0, mean_h, mean_a, r[4], r[5]))
        for r in in_target:
            league_home += r[4]
            league_away += r[5]
            n_league += 1
        updates = []
        for r in block:
            rh, ra = elo[r[2]], elo[r[3]]
            expected = 1.0 / (1.0 + 10 ** ((ra - rh - ELO_HOME) / 400.0))
            result = 1.0 if r[4] > r[5] else 0.5 if r[4] == r[5] else 0.0
            updates.append((r[2], r[3], ELO_K * (result - expected)))
        for home, away, delta in updates:
            elo[home] += delta
            elo[away] -= delta
        i = j
    return elo, _fit_b(history)


def build_goals_predictor(conn, league_id: int, target_rows: list[GoalsTargetRow], match_date: datetime) -> Callable[[int, int], GoalPrediction]:
    """Devuelve predict(home_team_id, away_team_id) con el modelo de esa competicion."""
    tp = TeamMeanPoisson(TeamMeanPoissonConfig(half_life_days=HALF_LIFE, min_matches=MIN_MATCHES))
    for row in sorted(target_rows, key=lambda r: (r.starting_at, r.fixture_id)):
        tp.update(row)

    model = goals_model_name(league_id)
    if model == MODELO_ACTUAL:
        return lambda home, away: tp.predict(home, away, league_id, match_date)

    n = len(target_rows)
    mean_h = sum(r.home_goals for r in target_rows) / n if n else 1.25
    mean_a = sum(r.away_goals for r in target_rows) / n if n else 1.25
    elo, b = _elo_state(conn, target_rows, match_date) if model == MODELO_ELO else ({}, 0.0)

    def predict(home: int, away: int) -> GoalPrediction:
        home_stats, away_stats = tp._team_ewma(home, match_date), tp._team_ewma(away, match_date)
        prior_h, prior_a = mean_h, mean_a
        if model == MODELO_ELO:
            diff = (elo.get(home, ELO_START) - elo.get(away, ELO_START)) / 400.0
            prior_h, prior_a = mean_h * math.exp(b * diff), mean_a * math.exp(-b * diff)
        lam_h, lam_a = _soft_landing(
            (_shrink(home_stats, prior_h, "for") + _shrink(away_stats, prior_h, "against")) / 2,
            (_shrink(away_stats, prior_a, "for") + _shrink(home_stats, prior_a, "against")) / 2,
            mean_h + mean_a,
        )
        return GoalPrediction(lambda_home=lam_h, lambda_away=lam_a)

    return predict
