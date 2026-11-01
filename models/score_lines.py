"""Conversor compartido de distribucion de conteo (matriz de marcadores) a
todas las lineas de probabilidad de goles. Garantiza monotonia por
construccion: P(>0.5) >= P(>1.5) >= ... porque todas derivan de la MISMA
matriz de marcadores.

Todas las distribuciones de este paquete (LeagueBaseRate, TeamMeanPoisson,
MarketBaseline, Dixon-Coles) pasan por este modulo para derivar sus lineas.
"""
from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class GoalLines:
    """Todas las lineas de goles derivadas de UNA matriz de marcadores.

    Atributos:
        total_over: dict con claves 0.5, 1.5, 2.5, 3.5, 4.5, 5.5 -> P(total > linea)
        home_over: dict con claves 0.5, 1.5, 2.5, 3.5 -> P(home > linea)
        away_over: dict con claves 0.5, 1.5, 2.5, 3.5 -> P(away > linea)
        p_home_win, p_draw, p_away: 1X2
        p_btts: P(both teams score >= 1)
        p_btts_no: P(at least one team scores 0)
        p_home_win_handicap_0, p_away_win_handicap_0, p_handicap_draw_0:
            handicap europeo linea 0 (empate_devuelve) -- numericamente
            identico al 1X2, expuesto aparte porque la linea 0 es el punto
            de partida natural del mercado de handicap.
        p_over_0_5 ... p_over_5_5: aliases de total_over[0.5] .. total_over[5.5]
    """
    total_over: dict[float, float]
    home_over: dict[float, float]
    away_over: dict[float, float]
    p_home_win: float
    p_draw: float
    p_away: float
    p_btts: float
    p_btts_no: float
    p_home_win_handicap_0: float
    p_away_win_handicap_0: float
    p_handicap_draw_0: float

    @property
    def p_over_0_5(self) -> float:
        return self.total_over[0.5]

    @property
    def p_over_1_5(self) -> float:
        return self.total_over[1.5]

    @property
    def p_over_2_5(self) -> float:
        return self.total_over[2.5]

    @property
    def p_over_3_5(self) -> float:
        return self.total_over[3.5]

    @property
    def p_over_4_5(self) -> float:
        return self.total_over[4.5]

    @property
    def p_over_5_5(self) -> float:
        return self.total_over[5.5]


def poisson_pmf(k: int, lam: float) -> float:
    """P(X=k) para X ~ Poisson(lam)."""
    if lam <= 0.0:
        return 1.0 if k == 0 else 0.0
    return math.exp(-lam + k * math.log(lam) - math.lgamma(k + 1))


def build_score_matrix(lambda_home: float, lambda_away: float, max_goals: int = 10) -> list[list[float]]:
    """Matriz de marcadores P(home=i, away=j) bajo Poisson independiente.

    Devuelve una lista de listas [max_goals+1 x max_goals+1]. Las filas
    son goles del local, columnas goles del visitante.
    """
    matrix = []
    for i in range(max_goals + 1):
        row = []
        for j in range(max_goals + 1):
            row.append(poisson_pmf(i, lambda_home) * poisson_pmf(j, lambda_away))
        matrix.append(row)
    return matrix


def tau(x: int, y: int, lambda_home: float, lambda_away: float, rho: float) -> float:
    """Correccion de Dixon-Coles para los casos (0,0), (1,0), (0,1), (1,1).

    Si x o y > 1, tau = 1 (sin correccion).
    """
    if x > 1 or y > 1:
        return 1.0
    if x == 0 and y == 0:
        return 1.0 - lambda_home * lambda_away * rho
    if x == 0 and y == 1:
        return 1.0 + lambda_home * rho
    if x == 1 and y == 0:
        return 1.0 + lambda_away * rho
    # x == 1 and y == 1
    return 1.0 - rho


def european_handicap(matrix: list[list[float]], line: int) -> tuple[float, float, float]:
    """Handicap europeo con linea entera ``line`` (goles que se restan al
    local): devuelve (p_home_line, p_draw_line, p_away_line) con

        p_home_line = P(i - line > j)
        p_draw_line = P(i - line == j)
        p_away_line = P(i - line < j)

    Linea 0 es exactamente el mercado 1X2. Lineas positivas favorecen al
    local (se pide que gane por mas de ``line``); negativas al visitante.
    """
    max_goals = len(matrix) - 1
    p_home = 0.0
    p_draw = 0.0
    p_away = 0.0
    for i in range(max_goals + 1):
        for j in range(max_goals + 1):
            diff = i - line
            if diff > j:
                p_home += matrix[i][j]
            elif diff == j:
                p_draw += matrix[i][j]
            else:
                p_away += matrix[i][j]
    return p_home, p_draw, p_away


def derive_lines_from_matrix(
    matrix: list[list[float]],
    lambda_home: float = 0.0,
    lambda_away: float = 0.0,
    rho: float = 0.0,
) -> GoalLines:
    """Deriva todas las lineas de goles desde una matriz de marcadores.

    Si rho != 0, aplica la correccion de tau de Dixon-Coles a la matriz
    antes de derivar las lineas (solo afecta las celdas (0,0), (1,0),
    (0,1), (1,1)).

    Garantiza P(>k) monotonamente decreciente en k porque todos los
    sumatorios son sobre conjuntos que se anidan.
    """
    max_goals = len(matrix) - 1

    # Aplicar tau si hay rho != 0. OJO: DixonColesModel.predict y los
    # caminos con residual ya entregan la matriz CON tau y ademas rho, asi
    # que en produccion tau queda aplicada dos veces. Medido 2026-10-30
    # (scripts/experiment_dc_tau.py, picks_log/DIAGNOSTICO_DC_TAU_DOBLE.md):
    # efecto despreciable y mixto (1X2 -0.0005 log-loss con tau simple,
    # BTTS +0.0004) -- se dejo asi a proposito.
    if rho != 0.0:
        adjusted = [row[:] for row in matrix]
        for i in range(min(2, max_goals + 1)):
            for j in range(min(2, max_goals + 1)):
                adjusted[i][j] = matrix[i][j] * tau(i, j, lambda_home, lambda_away, rho)
        matrix = adjusted

    # Renormalizar la matriz truncada (el techo max_goals corta la cola de
    # la Poisson; renormalizar garantiza que 1X2 sume exactamente 1 y no
    # deja masa perdida en las lineas derivadas).
    total_mass = sum(sum(row) for row in matrix)
    if total_mass > 0.0 and abs(total_mass - 1.0) > 1e-12:
        matrix = [[cell / total_mass for cell in row] for row in matrix]

    # P(total > k) = sum_{i+j > k} p(i,j)
    total_over = {}
    for line in [0.5, 1.5, 2.5, 3.5, 4.5, 5.5]:
        threshold = int(math.ceil(line))
        prob = 0.0
        for i in range(max_goals + 1):
            for j in range(max_goals + 1):
                if i + j > line:
                    prob += matrix[i][j]
        total_over[line] = min(1.0, max(0.0, prob))

    # P(home > k) = sum_{i > k, j} p(i,j)
    home_over = {}
    for line in [0.5, 1.5, 2.5, 3.5]:
        prob = 0.0
        for i in range(max_goals + 1):
            for j in range(max_goals + 1):
                if i > line:
                    prob += matrix[i][j]
        home_over[line] = min(1.0, max(0.0, prob))

    # P(away > k) = sum_{i, j > k} p(i,j)
    away_over = {}
    for line in [0.5, 1.5, 2.5, 3.5]:
        prob = 0.0
        for i in range(max_goals + 1):
            for j in range(max_goals + 1):
                if j > line:
                    prob += matrix[i][j]
        away_over[line] = min(1.0, max(0.0, prob))

    # 1X2
    p_home_win = 0.0
    p_draw = 0.0
    p_away = 0.0
    for i in range(max_goals + 1):
        for j in range(max_goals + 1):
            if i > j:
                p_home_win += matrix[i][j]
            elif i == j:
                p_draw += matrix[i][j]
            else:
                p_away += matrix[i][j]

    # BTTS
    p_btts = 0.0
    p_home_scored_0 = 0.0
    p_away_scored_0 = 0.0
    for i in range(max_goals + 1):
        for j in range(max_goals + 1):
            if i >= 1 and j >= 1:
                p_btts += matrix[i][j]
            if i == 0:
                p_home_scored_0 += matrix[i][j]
            if j == 0:
                p_away_scored_0 += matrix[i][j]
    p_btts_no = p_home_scored_0 + p_away_scored_0 - matrix[0][0]

    # Handicap europeo linea 0 (empate_devuelve): coincide con el 1X2.
    p_home_win_h0, p_handicap_draw_h0, p_away_win_h0 = european_handicap(matrix, 0)

    return GoalLines(
        total_over=total_over,
        home_over=home_over,
        away_over=away_over,
        p_home_win=min(1.0, max(0.0, p_home_win)),
        p_draw=min(1.0, max(0.0, p_draw)),
        p_away=min(1.0, max(0.0, p_away)),
        p_btts=min(1.0, max(0.0, p_btts)),
        p_btts_no=min(1.0, max(0.0, p_btts_no)),
        p_home_win_handicap_0=min(1.0, max(0.0, p_home_win_h0)),
        p_away_win_handicap_0=min(1.0, max(0.0, p_away_win_h0)),
        p_handicap_draw_0=min(1.0, max(0.0, p_handicap_draw_h0)),
    )
