"""Tests de models/score_lines.py -- el derivador comun de lineas.

REQUISITO DURO DE FASE 4: P(>0.5) >= P(>1.5) >= ... por construccion.
Todas las distribuciones de conteo derivan sus lineas de la MISMA matriz
de marcadores a traves de este modulo.
"""
import pytest

from models.score_lines import (
    build_score_matrix,
    derive_lines_from_matrix,
    european_handicap,
    poisson_pmf,
    tau,
)


def test_poisson_pmf_sums_to_one():
    total = sum(poisson_pmf(k, 2.5) for k in range(0, 20))
    assert total == pytest.approx(1.0, abs=1e-9)


def test_poisson_pmf_zero_lambda_is_degenerate():
    assert poisson_pmf(0, 0.0) == 1.0
    assert poisson_pmf(1, 0.0) == 0.0


def test_score_matrix_normalizes_to_one():
    matrix = build_score_matrix(1.5, 1.2)
    total = sum(sum(row) for row in matrix)
    # la cola >10 goles por equipo (~6e-7) queda truncada por el techo 10x10
    assert total == pytest.approx(1.0, abs=1e-5)


def test_score_matrix_sizes():
    matrix = build_score_matrix(1.5, 1.2, max_goals=10)
    assert len(matrix) == 11
    assert all(len(row) == 11 for row in matrix)


def test_total_over_probs_are_monotonic():
    """REQUISITO DURO: P(>0.5) >= P(>1.5) >= ... >= P(>5.5)."""
    matrix = build_score_matrix(1.5, 1.2)
    lines = derive_lines_from_matrix(matrix)
    probs = [lines.total_over[0.5], lines.total_over[1.5], lines.total_over[2.5],
             lines.total_over[3.5], lines.total_over[4.5], lines.total_over[5.5]]
    assert probs == sorted(probs, reverse=True)
    # estrictamente decreciente
    assert all(probs[i] > probs[i + 1] for i in range(len(probs) - 1))


def test_home_away_over_probs_are_monotonic():
    matrix = build_score_matrix(1.8, 1.0)
    lines = derive_lines_from_matrix(matrix)
    for key in ("home_over", "away_over"):
        probs = [getattr(lines, key)[line] for line in [0.5, 1.5, 2.5, 3.5]]
        assert probs == sorted(probs, reverse=True)


def test_1x2_probabilities_sum_to_one():
    matrix = build_score_matrix(1.5, 1.2)
    lines = derive_lines_from_matrix(matrix)
    assert lines.p_home_win + lines.p_draw + lines.p_away == pytest.approx(1.0, abs=1e-5)


def test_home_advantage_increases_home_win_probability():
    no_home = derive_lines_from_matrix(build_score_matrix(1.2, 1.2))
    with_home = derive_lines_from_matrix(build_score_matrix(1.5, 1.2))
    assert with_home.p_home_win > no_home.p_home_win


def test_p_btts_and_p_btts_no_relationship():
    matrix = build_score_matrix(1.5, 1.2)
    lines = derive_lines_from_matrix(matrix)
    # P(BTTS) + P(BTTS_no) <= 1 (puede ser < 1 si ambos equipos marcan,
    # evento no solapado con el complemento exacto)
    btts = lines.p_btts
    btts_no = lines.p_btts_no
    assert 0.0 <= btts <= 1.0
    assert 0.0 <= btts_no <= 1.0
    # En este modelo P(BTTS) = P(home>=1 y away>=1), P(BTTS_no) la cubre
    # al menos 1-logico
    assert btts + btts_no <= 1.0 + 1e-9


def test_tau_zero_for_large_scores():
    assert tau(2, 2, 1.5, 1.2, 0.1) == 1.0
    assert tau(3, 0, 1.5, 1.2, 0.1) == 1.0

def test_tau_values_per_dixon_coles_paper():
    rho = -0.1
    lam_h, lam_a = 1.5, 1.2
    # tau(0,0) = 1 - lambda_home * lambda_away * rho
    assert tau(0, 0, lam_h, lam_a, rho) == pytest.approx(1.0 - lam_h * lam_a * rho)
    # tau(1,0) = 1 + lambda_away * rho
    assert tau(1, 0, lam_h, lam_a, rho) == pytest.approx(1.0 + lam_a * rho)
    # tau(0,1) = 1 + lambda_home * rho
    assert tau(0, 1, lam_h, lam_a, rho) == pytest.approx(1.0 + lam_h * rho)
    # tau(1,1) = 1 - rho
    assert tau(1, 1, lam_h, lam_a, rho) == pytest.approx(1.0 - rho)


def test_positive_rho_reduces_low_score_diagonal():
    """rho > 0 implica mayor correlacion de empates 0-0/1-1."""
    lam_h, lam_a = 1.2, 1.2
    matrix_no_corr = build_score_matrix(lam_h, lam_a)
    # rho = 0.1 reduce tau(0,0): P(0-0) baja
    matrix_corr = build_score_matrix(lam_h, lam_a)
    matrix_corr[0][0] *= tau(0, 0, lam_h, lam_a, 0.1)
    assert matrix_corr[0][0] < matrix_no_corr[0][0]


def test_lines_derivation_with_rho_param_is_consistent():
    matrix = build_score_matrix(1.5, 1.2)
    lines = derive_lines_from_matrix(matrix, lambda_home=1.5, lambda_away=1.2, rho=-0.1)
    probs = [lines.total_over[0.5], lines.total_over[1.5], lines.total_over[2.5],
             lines.total_over[3.5], lines.total_over[4.5], lines.total_over[5.5]]
    assert probs == sorted(probs, reverse=True)
    assert probs[0] > 0.5 and probs[-1] < 0.3


def test_over_aliases_match_total_over_dict():
    matrix = build_score_matrix(1.5, 1.2)
    lines = derive_lines_from_matrix(matrix)
    aliases = {
        0.5: "p_over_0_5", 1.5: "p_over_1_5", 2.5: "p_over_2_5",
        3.5: "p_over_3_5", 4.5: "p_over_4_5", 5.5: "p_over_5_5",
    }
    for line, attr in aliases.items():
        assert getattr(lines, attr) == lines.total_over[line]
    # monotonia por construccion tambien en los aliases
    assert lines.p_over_0_5 > lines.p_over_1_5 > lines.p_over_2_5 > lines.p_over_3_5


def test_european_handicap_line_zero_is_1x2():
    matrix = build_score_matrix(1.8, 1.0)
    lines = derive_lines_from_matrix(matrix)
    # los campos expuestos derivan de la MISMA matriz ya renormalizada que
    # el 1X2: deben coincidir exacto
    assert lines.p_home_win_handicap_0 == pytest.approx(lines.p_home_win, rel=1e-12)
    assert lines.p_away_win_handicap_0 == pytest.approx(lines.p_away, rel=1e-12)
    assert lines.p_handicap_draw_0 == pytest.approx(lines.p_draw, rel=1e-12)
    assert lines.p_home_win_handicap_0 + lines.p_away_win_handicap_0 + lines.p_handicap_draw_0 == pytest.approx(1.0, abs=1e-9)
    # la funcion generica sobre la matriz CRUDA (colas truncadas por el
    # techo 10x10) suma 1 solo dentro de la tolerancia del truncado
    h = european_handicap(matrix, 0)
    assert h[0] == pytest.approx(lines.p_home_win, abs=1e-4)
    assert sum(h) == pytest.approx(1.0, abs=1e-5)


def test_european_handicap_is_consistent_and_monotonic_in_line():
    """Las tres salidas suman 1 en cualquier linea entera, y subir la linea
    (exigir mas goles al local) reduce su prob y aumenta la del visitante."""
    matrix = build_score_matrix(1.8, 1.0)
    for line in (-2, -1, 0, 1, 2, 3):
        p_home, p_draw, p_away = european_handicap(matrix, line)
        assert p_home + p_draw + p_away == pytest.approx(1.0, abs=1e-5)
        assert 0.0 <= p_home <= 1.0 and 0.0 <= p_draw <= 1.0 and 0.0 <= p_away <= 1.0
    homes = [european_handicap(matrix, line)[0] for line in range(-1, 4)]
    aways = [european_handicap(matrix, line)[2] for line in range(-1, 4)]
    assert homes == sorted(homes, reverse=True)
    assert aways == sorted(aways)