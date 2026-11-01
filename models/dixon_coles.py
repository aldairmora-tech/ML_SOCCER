"""Dixon-Coles (1997) con decaimiento temporal para prediccion de goles.

Modelo clásico: lambdas por equipo con parametros de ataque/defensa (una
posta por LIGA), ventaja de localia, correccion tau para (0,0),(1,0),
(0,1),(1,1), y decaimiento temporal exp(-xi * dias) para el peso de cada
partido en la verosimilitud.

El fit se hace por optimizacion numerica (scipy L-BFGS-B) sobre
log-verosimilitud ponderada con gradiente ANALITICO completo vectorizado
en numpy -- incluye la derivada de tau respecto a rho Y la propagacion de
tau a traves de alpha/beta (el fit de una liga tarda segundos, no
minutos). ``xi`` (decaimiento) y ``home_advantage`` se calibran con una
grilla sobre las 7 ligas v1.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
from scipy.optimize import minimize as sp_minimize

from features.goals_target import GoalsTargetRow
from models.baselines import GoalPrediction
from models.score_lines import GoalLines, build_score_matrix, tau


@dataclass(frozen=True)
class DixonColesConfig:
    """Configuracion del modelo Dixon-Coles.

    ``xi``: tasa de decaimiento temporal (peso = exp(-xi * dias_ago)).
        NO fijado a ojo: se calibra con una grilla sobre las 7 ligas v1
        (ver reports/18_fase4_baselines_dixon_coles.md).
    ``home_advantage``: bonus de localia en la escala de goles (escala
        log-lambda, no puntos Elo). Se calibra empiricamente en la misma
        grilla. Punto de partida: 0.27 (~100 Elo / 400 * ln(10)).
    ``rho``: parametro de correlacion de baja puntuacion (tau). Se estima
        por optimizacion conjunta con alpha/beta.
    ``max_goals``: techo de la matriz de marcadores (10x10).
    ``reg_l2``: fuerza de la regularizacion L2 sobre alpha/beta.
    """
    xi: float = 0.002
    home_advantage: float = 0.27
    max_goals: int = 10
    reg_l2: float = 0.02


@dataclass(frozen=True)
class DixonColesParams:
    """Parametros estimados de Dixon-Coles para UNA liga.

    ``attack[team_id]`` / ``defense[team_id]`` en escala log (lambda =
    exp(attack + defense_opponent + home_advantage)).
    """
    league_id: int
    attack: dict[int, float] = field(default_factory=dict)
    defense: dict[int, float] = field(default_factory=dict)
    rho: float = 0.0
    home_advantage: float = 0.27


def _build_league_match_data(
    target_rows: list[GoalsTargetRow],
    league_id: int,
) -> list[tuple[int, int, int, int, float]]:
    """Filtra y ordena los partidos de una liga.

    Devuelve (home_team, away_team, home_goals, away_goals,
    days_since_first). ``days_since_first`` es la antiguedad absoluta de
    cada partido en dias desde el primer partido de la liga.
    """
    league_rows = sorted(
        [r for r in target_rows if r.league_id == league_id],
        key=lambda r: (r.starting_at, r.fixture_id),
    )
    if not league_rows:
        return []
    start_date = league_rows[0].starting_at
    result = []
    for r in league_rows:
        days = (r.starting_at - start_date).total_seconds() / 86400.0
        result.append((r.home_team_id, r.away_team_id, r.home_goals, r.away_goals, days))
    return result


def _match_cell_type(x: int, y: int) -> int:
    """Codifica la celda tau del partido: 0=(0,0), 1=(1,0), 2=(0,1),
    3=(1,1), -1 = sin correccion."""
    if x == 0 and y == 0:
        return 0
    if x == 1 and y == 0:
        return 1
    if x == 0 and y == 1:
        return 2
    if x == 1 and y == 1:
        return 3
    return -1


def _build_optimization_arrays(matches: list[tuple], config: DixonColesConfig):
    """Precomputa arrays numpy para la optimizacion vectorizada.

    Devuelve: (idx_home, idx_away, home_goals, away_goals, weights,
    tau_cell (del 0..3 o -1), team_ids, team_idx).
    """
    all_teams = sorted(set(m[0] for m in matches) | set(m[1] for m in matches))
    team_idx = {t: i for i, t in enumerate(all_teams)}
    n_teams = len(all_teams)

    idx_home = np.array([team_idx[m[0]] for m in matches], dtype=np.int64)
    idx_away = np.array([team_idx[m[1]] for m in matches], dtype=np.int64)
    home_goals = np.array([m[2] for m in matches], dtype=np.float64)
    away_goals = np.array([m[3] for m in matches], dtype=np.float64)
    days = np.array([m[4] for m in matches], dtype=np.float64)

    span = days.max() - days.min() if len(days) > 1 else 1.0
    if span > 0:
        days_ago = days.max() - days
    else:
        days_ago = np.zeros(len(matches))
    weights = np.exp(-config.xi * days_ago)

    # celda tau por partido: 0=(0,0) 1=(1,0) 2=(0,1) 3=(1,1) -1=sin corr
    tau_cell = np.array(
        [_match_cell_type(int(hg), int(ag)) for hg, ag in zip(home_goals, away_goals)],
        dtype=np.int64,
    )

    return (
        idx_home, idx_away, home_goals, away_goals, weights, days_ago,
        tau_cell, all_teams, team_idx, n_teams,
    )


def _objective_and_grad_vectorized(
    params: np.ndarray,
    idx_home: np.ndarray,
    idx_away: np.ndarray,
    home_goals: np.ndarray,
    away_goals: np.ndarray,
    weights: np.ndarray,
    tau_cell: np.ndarray,
    n_teams: int,
    home_advantage: float,
    reg_l2: float,
) -> tuple[float, np.ndarray]:
    """Log-verosimilitud ponderada + gradiente analitico, todo vectorizado.

    params[:n] = alpha (ataque), params[n:2n] = beta (defensa),
    params[2n] = rho.
    """
    alpha = params[:n_teams]
    beta = params[n_teams:2 * n_teams]
    rho = np.clip(params[2 * n_teams], -0.5, 0.5)

    lam_h = np.exp(alpha[idx_home] + beta[idx_away] + home_advantage)
    lam_a = np.exp(alpha[idx_away] + beta[idx_home])

    # Poisson log-prob (sin tau)
    ll_poisson = (
        -lam_h - lam_a
        + home_goals * np.log(np.maximum(lam_h, 1e-10))
        + away_goals * np.log(np.maximum(lam_a, 1e-10))
        - _lgamma_array(home_goals)
        - _lgamma_array(away_goals)
    )

    # Correccion tau solo en las 4 celdas
    ll_tau = np.zeros(len(lam_h))
    is_00 = (tau_cell == 0)
    is_10 = (tau_cell == 1)
    is_01 = (tau_cell == 2)
    is_11 = (tau_cell == 3)

    tau_00 = 1.0 - lam_h * lam_a * rho
    tau_10 = 1.0 + lam_a * rho
    tau_01 = 1.0 + lam_h * rho
    tau_11 = np.full(len(lam_h), 1.0 - rho)

    for mask, tval in [
        (is_00, tau_00), (is_10, tau_10), (is_01, tau_01), (is_11, tau_11),
    ]:
        if np.any(mask):
            t = np.clip(tval[mask], 1e-10, None)
            ll_tau[mask] = np.log(t)

    ll = np.sum(weights * (ll_poisson + ll_tau))
    reg = reg_l2 * (np.sum(alpha ** 2) + np.sum(beta ** 2))
    objective = -ll + reg

    # ---- Gradiente de la parte Poisson (analitico) ----
    # lambda_h depende de alpha[home] y beta[away]; lambda_a de alpha[away], beta[home].
    grad_alpha = np.zeros(n_teams)
    grad_beta = np.zeros(n_teams)

    # d(LL)/d(alpha[home]) = (x - lam_h); d(LL)/d(beta[away]) = (x - lam_h)
    np.add.at(grad_alpha, idx_home, weights * (home_goals - lam_h))
    np.add.at(grad_beta, idx_away, weights * (home_goals - lam_h))
    # d(LL)/d(alpha[away]) = (y - lam_a); d(LL)/d(beta[home]) = (y - lam_a)
    np.add.at(grad_alpha, idx_away, weights * (away_goals - lam_a))
    np.add.at(grad_beta, idx_home, weights * (away_goals - lam_a))

    # ---- Gradiente de la parte tau ----
    # tau depende de alpha/beta a traves de lambda_h y lambda_a en las
    # celdas (0,0), (0,1) y (1,0) (la celda (1,1) da tau=1-rho, no depende
    # de lambdas). Se propaga con la regla de la cadena:
    #   d(LL_tau)/d(alpha_home) = w * (d log tau / d lambda_h) * lambda_h,
    # acumulado con el MISMO signo que el gradiente Poisson (derivada de la
    # log-verosimilitud); al final `-grad_alpha` da la derivada de la
    # funcion objetivo.
    grad_tau_home = np.zeros(len(lam_h))
    grad_tau_away = np.zeros(len(lam_a))
    if np.any(is_00):
        t = np.clip(tau_00[is_00], 1e-10, None)
        w = weights[is_00]
        # tau = 1 - lam_h*lam_a*rho: dLL/d(lam_h) = w*(-lam_a*rho)/tau
        grad_tau_home[is_00] = -w * (lam_a[is_00] * rho / t) * lam_h[is_00]
        grad_tau_away[is_00] = -w * (lam_h[is_00] * rho / t) * lam_a[is_00]
    if np.any(is_01):
        t = np.clip(tau_01[is_01], 1e-10, None)
        # tau = 1 + lam_h*rho: dLL/d(lam_h) = w*rho/tau
        grad_tau_home[is_01] = weights[is_01] * (rho / t) * lam_h[is_01]
    if np.any(is_10):
        t = np.clip(tau_10[is_10], 1e-10, None)
        # tau = 1 + lam_a*rho: dLL/d(lam_a) = w*rho/tau
        grad_tau_away[is_10] = weights[is_10] * (rho / t) * lam_a[is_10]

    np.add.at(grad_alpha, idx_home, grad_tau_home)
    np.add.at(grad_beta, idx_away, grad_tau_home)
    np.add.at(grad_alpha, idx_away, grad_tau_away)
    np.add.at(grad_beta, idx_home, grad_tau_away)
    grad_rho_tau = 0.0
    if np.any(is_00):
        w = weights[is_00]
        t = np.clip(tau_00[is_00], 1e-10, None)
        grad_rho_tau += np.sum(w * (-(lam_h[is_00] * lam_a[is_00]) / t))
    if np.any(is_10):
        w = weights[is_10]
        t = np.clip(tau_10[is_10], 1e-10, None)
        grad_rho_tau += np.sum(w * (lam_a[is_10] / t))
    if np.any(is_01):
        w = weights[is_01]
        t = np.clip(tau_01[is_01], 1e-10, None)
        grad_rho_tau += np.sum(w * (lam_h[is_01] / t))
    if np.any(is_11):
        w = weights[is_11]
        t = np.clip(tau_11[is_11], 1e-10, None)
        grad_rho_tau += np.sum(w * (-1.0 / t))

    grad = np.zeros(2 * n_teams + 1)
    grad[:n_teams] = -grad_alpha + 2.0 * reg_l2 * alpha
    grad[n_teams:2 * n_teams] = -grad_beta + 2.0 * reg_l2 * beta
    grad[2 * n_teams] = -grad_rho_tau

    return objective, grad


def _lgamma_array(x: np.ndarray) -> np.ndarray:
    """lgamma vectorizado (scipy.gammaln)."""
    from scipy.special import gammaln
    return gammaln(x + 1.0)


def fit_dixon_coles(
    target_rows: list[GoalsTargetRow],
    league_id: int,
    config: DixonColesConfig | None = None,
) -> DixonColesParams:
    """Ajusta Dixon-Coles para UNA liga (walk-forward: recibe solo filas <= T)."""
    config = config or DixonColesConfig()

    matches = _build_league_match_data(target_rows, league_id)
    if len(matches) < 50:
        all_teams = set()
        for ht, at, *_ in matches:
            all_teams.add(ht)
            all_teams.add(at)
        return DixonColesParams(
            league_id=league_id,
            attack={t: 0.0 for t in all_teams},
            defense={t: 0.0 for t in all_teams},
            rho=0.0,
            home_advantage=config.home_advantage,
        )

    (
        idx_home, idx_away, home_goals, away_goals, weights, _days_ago,
        tau_cell, all_teams, _team_idx, n_teams,
    ) = _build_optimization_arrays(matches, config)

    # Params iniciales: alpha=0 (lam=1), beta=0, rho=-0.03 (correlacion
    # tipica negativa de baja puntuacion en Dixon-Coles)
    x0 = np.zeros(2 * n_teams + 1)
    x0[2 * n_teams] = -0.03

    # Gauge: convolutions alpha/defensa tienen un grado de libertad aditivo.
    # La regularizacion L2 rompe la simetria (penaliza alpha^2+beta^2) sin
    # necesidad de restriccion expl?cita.

    def objective_full(x):
        return _objective_and_grad_vectorized(
            x, idx_home, idx_away, home_goals, away_goals, weights,
            tau_cell, n_teams, config.home_advantage, config.reg_l2,
        )

    bounds = [(-3.0, 3.0)] * (2 * n_teams) + [(-0.5, 0.5)]

    result = sp_minimize(
        fun=lambda x: objective_full(x)[0],
        x0=x0,
        jac=lambda x: objective_full(x)[1],
        method="L-BFGS-B",
        bounds=bounds,
        options={"maxiter": 300, "ftol": 1e-8, "gtol": 1e-5},
    )

    alpha_est = result.x[:n_teams]
    beta_est = result.x[n_teams:2 * n_teams]
    rho_est = float(np.clip(result.x[2 * n_teams], -0.5, 0.5))

    return DixonColesParams(
        league_id=league_id,
        attack={all_teams[i]: float(alpha_est[i]) for i in range(n_teams)},
        defense={all_teams[i]: float(beta_est[i]) for i in range(n_teams)},
        rho=rho_est,
        home_advantage=config.home_advantage,
    )


class DixonColesModel:
    """Modelo Dixon-Coles: fit por liga + prediccion.

    El ajuste se hace por liga sobre el historial acumulado (walk-forward).
    ``fit_all`` recibir filas SOLO hasta T (responsabilidad del harness);
    ``predict`` usa los parametros de la liga para construir la matriz de
    marcadores con correccion tau.
    """

    def __init__(self, config: DixonColesConfig | None = None):
        self.config = config or DixonColesConfig()
        self._params: dict[int, DixonColesParams] = {}

    def fit_all(self, target_rows: list[GoalsTargetRow], league_ids: list[int]) -> None:
        for lid in league_ids:
            self._params[lid] = fit_dixon_coles(target_rows, lid, self.config)

    def predict(self, home_team_id: int, away_team_id: int, league_id: int) -> GoalPrediction:
        """Predice un partido usando los parametros de la liga."""
        params = self._params.get(league_id)
        if params is None:
            return GoalPrediction(lambda_home=1.3, lambda_away=1.1)

        alpha_h = params.attack.get(home_team_id, 0.0)
        beta_a = params.defense.get(away_team_id, 0.0)
        alpha_a = params.attack.get(away_team_id, 0.0)
        beta_h = params.defense.get(home_team_id, 0.0)

        lam_home = math.exp(alpha_h + beta_a + params.home_advantage)
        lam_away = math.exp(alpha_a + beta_h)

        matrix = build_score_matrix(lam_home, lam_away, self.config.max_goals)
        adjusted = [row[:] for row in matrix]
        for i in range(min(2, self.config.max_goals + 1)):
            for j in range(min(2, self.config.max_goals + 1)):
                adjusted[i][j] = matrix[i][j] * tau(i, j, lam_home, lam_away, params.rho)

        return GoalPrediction(
            lambda_home=lam_home,
            lambda_away=lam_away,
            score_matrix=adjusted,
            rho=params.rho,
        )