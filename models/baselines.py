"""Baselines de goles para Fase 4. Cada baseline predice la matriz de
marcadores (lambdas Poisson) y deriva todas las lineas a traves del
derivador comun en ``models.score_lines``.

Tres baselines:
    1. ``LeagueBaseRate``: Poisson con la media historica de la liga.
    2. ``TeamMeanPoisson``: Poisson independiente con medias por equipo
       (EWMA con decaimiento temporal).
    3. ``MarketBaseline``: lambdas ajustados para reproducir las
       probabilidades de-vigorizadas del mercado 1X2. Solo para los
       ~85K partidos con odds verificadas.

Las funciones ``build_league_base_predictions`` y
``build_team_mean_predictions`` procesan las filas en orden ESTRICTAMENTE
cronologico (mismo patron que ``features/build_elo_features.py``): la
prediccion del partido en fecha T usa SOLO partidos con starting_at < T
(dos partidos con el mismo timestamp no se ven entre si). Ese es el mismo
patron anti-fuga del resto del repo y permite el test de "mutar el futuro
y la prediccion del pasado no cambia".
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime

from features.goals_target import GoalsTargetRow
from models.score_lines import GoalLines, build_score_matrix, derive_lines_from_matrix


@dataclass
class GoalPrediction:
    """Prediccion unificada: lambdas y/o score matrix + lineas derivadas.

    ``lambdas_home``/``lambdas_away`` son las medias Poisson del local y
    visitante. Si se provee ``score_matrix``, se usa directamente
    (Dixon-Coles con tau); si no, se construye Poisson independiente de
    las lambdas.
    """
    lambda_home: float
    lambda_away: float
    score_matrix: list[list[float]] | None = None
    rho: float = 0.0
    _lines_cache: GoalLines | None = None

    @property
    def lines(self) -> GoalLines:
        if self._lines_cache is None:
            if self.score_matrix is not None:
                matrix = self.score_matrix
            else:
                matrix = build_score_matrix(self.lambda_home, self.lambda_away)
            self._lines_cache = derive_lines_from_matrix(matrix, self.lambda_home, self.lambda_away, self.rho)
        return self._lines_cache


# ---------------------------------------------------------------------------
# Baseline 1: League Base Rate
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class LeagueBaseRateConfig:
    """``min_fixtures``: minimo de partidos previos en la liga para usar la
    media calculada. Por debajo, se usa la media global (o el prior)."""
    min_fixtures: int = 20
    global_prior_goals: float = 2.5


@dataclass
class _LeagueStats:
    total_goals: float = 0.0
    home_goals: float = 0.0
    away_goals: float = 0.0
    matches: list[GoalsTargetRow] = field(default_factory=list)

    @property
    def n(self) -> int:
        return len(self.matches)

    @property
    def mean_total(self) -> float:
        return self.total_goals / self.n if self.n > 0 else 0.0

    @property
    def mean_home(self) -> float:
        return self.home_goals / self.n if self.n > 0 else 0.0

    @property
    def mean_away(self) -> float:
        return self.away_goals / self.n if self.n > 0 else 0.0


class LeagueBaseRate:
    """Baseline 1: Poisson con la media historica de la liga."""

    def __init__(self, config: LeagueBaseRateConfig | None = None):
        self.config = config or LeagueBaseRateConfig()
        self._stats: dict[int, _LeagueStats] = {}
        self._global = _LeagueStats()

    def update(self, row: GoalsTargetRow) -> None:
        stats = self._stats.setdefault(row.league_id, _LeagueStats())
        total = row.home_goals + row.away_goals
        stats.total_goals += total
        stats.home_goals += row.home_goals
        stats.away_goals += row.away_goals
        stats.matches.append(row)
        self._global.total_goals += total
        self._global.home_goals += row.home_goals
        self._global.away_goals += row.away_goals
        self._global.matches.append(row)

    def predict(self, league_id: int) -> GoalPrediction:
        stats = self._stats.get(league_id, _LeagueStats())
        if stats.n >= self.config.min_fixtures:
            lam_home = stats.mean_home
            lam_away = stats.mean_away
        elif self._global.n > 0:
            if stats.n > 0:
                total = stats.mean_total
                home_frac = stats.mean_home / stats.mean_total if stats.mean_total > 0 else 0.5
            else:
                total = self._global.mean_total
                home_frac = self._global.mean_home / self._global.mean_total if self._global.mean_total > 0 else 0.5
            lam_home = total * home_frac
            lam_away = total * (1.0 - home_frac)
        else:
            lam_home = self.config.global_prior_goals / 2.0
            lam_away = self.config.global_prior_goals / 2.0
        return GoalPrediction(lambda_home=max(0.01, lam_home), lambda_away=max(0.01, lam_away))


def build_league_base_predictions(
    target_rows: list[GoalsTargetRow],
    config: LeagueBaseRateConfig | None = None,
) -> dict[int, GoalPrediction]:
    """Predice todos los partidos con la tasa base de la liga, walk-forward.

    La tasa de la liga en T se calcula SOLO con partidos de fecha < T
    (antipatron README: nunca la media plana sobre el historial completo
    futuro). Mismo patron cronologico que ``build_elo_features``.
    """
    ordered = sorted(target_rows, key=lambda r: (r.starting_at, r.fixture_id))
    bl = LeagueBaseRate(config)
    output: dict[int, GoalPrediction] = {}
    i = 0
    n = len(ordered)
    while i < n:
        j = i
        while j < n and ordered[j].starting_at == ordered[i].starting_at:
            j += 1
        batch = ordered[i:j]
        for row in batch:
            output[row.fixture_id] = bl.predict(row.league_id)
        for row in batch:
            bl.update(row)
        i = j
    return output


# ---------------------------------------------------------------------------
# Baseline 2: Team Mean Poisson (EWMA)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class TeamMeanPoissonConfig:
    """``half_life_days``: vida media del decaimiento exponencial en dias.
    ``min_matches``: minimo de partidos (peso acumulado) para usar la media
    del equipo; por debajo, se usa la media de la liga."""
    half_life_days: float = 180.0
    min_matches: float = 10.0


@dataclass
class _TeamStats:
    goals_for: float = 0.0
    goals_against: float = 0.0
    weight: float = 0.0

    @property
    def mean_for(self) -> float:
        return self.goals_for / self.weight if self.weight > 0 else 0.0

    @property
    def mean_against(self) -> float:
        return self.goals_against / self.weight if self.weight > 0 else 0.0


class TeamMeanPoisson:
    """Baseline 2: Poisson independiente con medias EWMA por equipo.

    Peso temporal = exp(-decay_rate * dias desde el partido) con decay_rate
    = ln(2) / half_life_days. Para predecir (home, away):
        lambda_home = (home.mean_for + away.mean_against) / 2
        lambda_away = (away.mean_for + home.mean_against) / 2
    """

    def __init__(self, config: TeamMeanPoissonConfig | None = None):
        self.config = config or TeamMeanPoissonConfig()
        self.decay_rate = math.log(2.0) / self.config.half_life_days
        self._team_matches: dict[int, list[tuple[datetime, int, int]]] = {}
        self._league_stats: dict[int, _LeagueStats] = {}
        self._global = _LeagueStats()

    def update(self, row: GoalsTargetRow) -> None:
        self._team_matches.setdefault(row.home_team_id, []).append(
            (row.starting_at, row.home_goals, row.away_goals)
        )
        self._team_matches.setdefault(row.away_team_id, []).append(
            (row.starting_at, row.away_goals, row.home_goals)
        )

        lstats = self._league_stats.setdefault(row.league_id, _LeagueStats())
        total = row.home_goals + row.away_goals
        lstats.total_goals += total
        lstats.home_goals += row.home_goals
        lstats.away_goals += row.away_goals
        lstats.matches.append(row)
        self._global.total_goals += total
        self._global.home_goals += row.home_goals
        self._global.away_goals += row.away_goals
        self._global.matches.append(row)

    def _team_ewma(self, team_id: int, now: datetime) -> _TeamStats:
        stats = _TeamStats()
        for match_date, gf, ga in self._team_matches.get(team_id, ()):
            if match_date >= now:
                continue
            days = max(0.0, (now - match_date).total_seconds() / 86400.0)
            w = math.exp(-self.decay_rate * days)
            stats.goals_for += gf * w
            stats.goals_against += ga * w
            stats.weight += w
        return stats

    def predict(self, home_team_id: int, away_team_id: int, league_id: int, now: datetime) -> GoalPrediction:
        league = self._league_stats.get(league_id, _LeagueStats())
        has_league = len(league.matches) >= 10
        if has_league:
            league_home = league.mean_home
            league_away = league.mean_away
        elif self._global.n > 0:
            league_home = self._global.mean_home
            league_away = self._global.mean_away
        else:
            league_home, league_away = 1.25, 1.25

        home_ewma = self._team_ewma(home_team_id, now)
        away_ewma = self._team_ewma(away_team_id, now)

        if home_ewma.weight >= self.config.min_matches:
            home_for, home_against = home_ewma.mean_for, home_ewma.mean_against
        else:
            home_for, home_against = league_home, league_away

        if away_ewma.weight >= self.config.min_matches:
            away_for, away_against = away_ewma.mean_for, away_ewma.mean_against
        else:
            away_for, away_against = league_away, league_home

        lam_home = max(0.01, (home_for + away_against) / 2.0)
        lam_away = max(0.01, (away_for + home_against) / 2.0)

        # Soft landing para predicciones extremas (sample chica amplificada)
        league_total = league_home + league_away
        if lam_home > 4.5 or lam_away > 4.5:
            lam_home = (lam_home + league_total / 2) / 2
            lam_away = (lam_away + league_total / 2) / 2

        return GoalPrediction(lambda_home=lam_home, lambda_away=lam_away)


def build_team_mean_predictions(
    target_rows: list[GoalsTargetRow],
    config: TeamMeanPoissonConfig | None = None,
) -> dict[int, GoalPrediction]:
    """Predice todos los partidos con Poisson EWMA por equipo, walk-forward.

    La logica anti-fuga es exactamente la de ``build_elo_features``:
    orden cronologico, bloques con el mismo timestamp no se ven entre si,
    y el estado (EWMA por equipo) solo usa partidos estrictamente
    anteriores a T.
    """
    ordered = sorted(target_rows, key=lambda r: (r.starting_at, r.fixture_id))
    tp = TeamMeanPoisson(config)
    output: dict[int, GoalPrediction] = {}
    i = 0
    n = len(ordered)
    while i < n:
        j = i
        while j < n and ordered[j].starting_at == ordered[i].starting_at:
            j += 1
        batch = ordered[i:j]
        for row in batch:
            output[row.fixture_id] = tp.predict(row.home_team_id, row.away_team_id, row.league_id, row.starting_at)
        for row in batch:
            tp.update(row)
        i = j
    return output


# ---------------------------------------------------------------------------
# Baseline 3: Market Baseline (de-vigged closing odds 1X2)
# ---------------------------------------------------------------------------

def _build_market_grid(
    grid_min: float = 0.15,
    grid_max: float = 4.5,
    grid_step: float = 0.05,
    max_goals: int = 12,
):
    """Precomputa, para una grilla de (lambda_home, lambda_away), las
    probabilidades P(H), P(D), P(A) del Poisson independiente. El grid
    lookup reemplaza la optimizacion por-fixture (10x mas rapido)."""
    import numpy as np

    lambdas = np.arange(grid_min, grid_max + grid_step, grid_step)
    n = len(lambdas)

    # pmf vectors por lambda
    from models.score_lines import poisson_pmf
    pmfs = np.zeros((n, max_goals + 1))
    for i, lam in enumerate(lambdas):
        for k in range(max_goals + 1):
            pmfs[i, k] = poisson_pmf(k, float(lam))

    # probabilidades por par: home_win, draw, away
    p_home = np.zeros((n, n))
    p_draw = np.zeros((n, n))
    for i in range(n):
        for j in range(n):
            outer = np.outer(pmfs[i], pmfs[j])
            # filas = goles local, columnas = goles visitante
            p_home[i, j] = np.tril(outer, -1).sum()  # local > visitante
            p_draw[i, j] = np.trace(outer)
    p_away = 1.0 - p_home - p_draw

    return lambdas, p_home, p_draw, p_away


# cache global de la grilla (una sola construccion para todos los usos)
_MARKET_GRID = None


def _get_market_grid():
    global _MARKET_GRID
    if _MARKET_GRID is None:
        _MARKET_GRID = _build_market_grid()
    return _MARKET_GRID


class MarketBaseline:
    """Baseline 3: lambdas ajustados para reproducir las probabilidades
    de-vigorizadas del mercado 1X2 (cada fila es transformacion PURA de la
    cuota de ese partido -- sin estado cronologico, asi que no hay fuga
    temporal posible).

    Grid lookup en una grilla fina de (lambda_home, lambda_away): el punto
    que minimiza la distancia a (P(H), P(D), P(A)) del mercado. La
    precision de la grilla (~0.05 en lambda) es mas que suficiente para un
    baseline, y es ~10x mas rapido que optimizar por fixture.
    """

    def predict_from_probs(self, p_home: float, p_draw: float, p_away: float) -> GoalPrediction:
        import numpy as np

        lambdas, g_h, g_d, g_a = _get_market_grid()
        dist = (g_h - p_home) ** 2 + (g_d - p_draw) ** 2 + (g_a - p_away) ** 2
        idx = int(np.argmin(dist))
        n = len(lambdas)
        i = idx // n
        j = idx % n
        return GoalPrediction(lambda_home=float(lambdas[i]), lambda_away=float(lambdas[j]))

    def predict_from_odds(self, home_odds: float, draw_odds: float, away_odds: float) -> GoalPrediction:
        raw = [1.0 / home_odds, 1.0 / draw_odds, 1.0 / away_odds]
        total = sum(raw)
        p_home = raw[0] / total
        p_draw = raw[1] / total
        p_away = raw[2] / total
        return self.predict_from_probs(p_home, p_draw, p_away)