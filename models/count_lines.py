"""Derivador de lineas para mercados de conteo sobredisperso (Fase 4, paso
3: corners y tarjetas). Analogo a `models/score_lines.py`, con dos
diferencias: usa Binomial Negativa (NB2: varianza = mu + alpha*mu^2, no
Poisson fijo) porque la sobredispersion se midio empiricamente (ver
reports/19_fase4_corners_tarjetas.md), y no hay correccion tau (esa
correccion es especifica del bajo puntaje de FUTBOL en Dixon-Coles, no
aplica a corners/tarjetas).

Misma garantia de monotonia por construccion: todas las lineas (totales y
por equipo) salen de LA MISMA matriz conjunta P(home=i, away=j), asumiendo
marginales NB independientes (misma simplificacion que Poisson
independiente en `score_lines.py` para goles -- no hay una correccion de
correlacion conjunta analoga a tau para estos mercados). ``alpha=0``
recae exactamente en Poisson (mismo pmf, ver test de equivalencia).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from models.score_lines import poisson_pmf


@dataclass(frozen=True)
class CountLines:
    total_over: dict[float, float]
    home_over: dict[float, float]
    away_over: dict[float, float]


def negative_binomial_pmf(k: int, mu: float, alpha: float) -> float:
    """P(X=k) para X ~ NB2(mu, alpha): E[X]=mu, Var[X]=mu + alpha*mu^2.

    Parametrizacion estandar (r, p): r = 1/alpha, p = r/(r+mu). alpha=0 es
    el limite Poisson(mu) (r->infinito) -- se maneja como caso especial
    porque 1/alpha diverge.
    """
    if alpha < 0.0:
        raise ValueError(f"alpha no puede ser negativo: {alpha}")
    if alpha == 0.0:
        return poisson_pmf(k, mu)
    if mu <= 0.0:
        return 1.0 if k == 0 else 0.0
    r = 1.0 / alpha
    p = r / (r + mu)
    log_pmf = (
        math.lgamma(k + r) - math.lgamma(r) - math.lgamma(k + 1)
        + r * math.log(p) + k * math.log(1.0 - p)
    )
    return math.exp(log_pmf)


def build_count_matrix(
    mu_home: float, alpha_home: float, mu_away: float, alpha_away: float, max_count: int = 25
) -> list[list[float]]:
    """Matriz conjunta P(home=i, away=j) bajo NB independientes."""
    pmf_home = [negative_binomial_pmf(i, mu_home, alpha_home) for i in range(max_count + 1)]
    pmf_away = [negative_binomial_pmf(j, mu_away, alpha_away) for j in range(max_count + 1)]
    return [[ph * pa for pa in pmf_away] for ph in pmf_home]


def derive_count_lines_from_matrix(
    matrix: list[list[float]],
    total_lines: list[float],
    side_lines: list[float],
) -> CountLines:
    """Deriva lineas de total y por-equipo desde la matriz conjunta.

    Renormaliza la matriz truncada primero (el techo `max_count` corta la
    cola de la NB; sin renormalizar, las lineas mas bajas perderian masa).
    """
    max_count = len(matrix) - 1
    total_mass = sum(sum(row) for row in matrix)
    if total_mass > 0.0 and abs(total_mass - 1.0) > 1e-12:
        matrix = [[cell / total_mass for cell in row] for row in matrix]

    total_over: dict[float, float] = {}
    for line in total_lines:
        prob = sum(
            matrix[i][j]
            for i in range(max_count + 1)
            for j in range(max_count + 1)
            if i + j > line
        )
        total_over[line] = min(1.0, max(0.0, prob))

    home_over: dict[float, float] = {}
    away_over: dict[float, float] = {}
    for line in side_lines:
        home_prob = sum(matrix[i][j] for i in range(max_count + 1) for j in range(max_count + 1) if i > line)
        away_prob = sum(matrix[i][j] for i in range(max_count + 1) for j in range(max_count + 1) if j > line)
        home_over[line] = min(1.0, max(0.0, home_prob))
        away_over[line] = min(1.0, max(0.0, away_prob))

    return CountLines(total_over=total_over, home_over=home_over, away_over=away_over)
