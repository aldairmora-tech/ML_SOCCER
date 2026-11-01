import math

import pytest

from models.count_lines import (
    CountLines,
    build_count_matrix,
    derive_count_lines_from_matrix,
    negative_binomial_pmf,
)


def test_negative_binomial_pmf_sums_to_one():
    total = sum(negative_binomial_pmf(k, mu=5.0, alpha=0.3) for k in range(200))
    assert total == pytest.approx(1.0, abs=1e-6)


def test_negative_binomial_reduces_to_poisson_when_alpha_is_zero():
    from models.score_lines import poisson_pmf

    for k in range(15):
        assert negative_binomial_pmf(k, mu=4.0, alpha=0.0) == pytest.approx(poisson_pmf(k, 4.0), rel=1e-9)


def test_negative_binomial_variance_matches_mu_plus_alpha_mu_squared():
    mu, alpha = 6.0, 0.4
    ks = list(range(400))
    pmfs = [negative_binomial_pmf(k, mu, alpha) for k in ks]
    mean = sum(k * p for k, p in zip(ks, pmfs))
    var = sum((k - mean) ** 2 * p for k, p in zip(ks, pmfs))
    assert mean == pytest.approx(mu, rel=1e-3)
    assert var == pytest.approx(mu + alpha * mu ** 2, rel=1e-2)


def test_negative_binomial_rejects_negative_alpha():
    with pytest.raises(ValueError):
        negative_binomial_pmf(1, mu=3.0, alpha=-0.1)


def test_build_count_matrix_normalizes_to_one():
    # NB tiene cola mas pesada que Poisson -- con max_count=30 para mu~5 y
    # alpha=0.3 la masa truncada es ~2e-5, no ~1e-6 como en Poisson puro
    # (score_lines.py); el derivador renormaliza igual antes de usarla.
    matrix = build_count_matrix(mu_home=5.0, alpha_home=0.3, mu_away=4.0, alpha_away=0.3, max_count=30)
    assert sum(sum(row) for row in matrix) == pytest.approx(1.0, abs=1e-4)


def test_build_count_matrix_sizes():
    matrix = build_count_matrix(mu_home=5.0, alpha_home=0.3, mu_away=4.0, alpha_away=0.3, max_count=10)
    assert len(matrix) == 11
    assert all(len(row) == 11 for row in matrix)


def test_derive_count_lines_total_over_is_monotonic():
    matrix = build_count_matrix(mu_home=5.5, alpha_home=0.3, mu_away=4.5, alpha_away=0.3, max_count=25)
    lines = derive_count_lines_from_matrix(matrix, total_lines=[6.5, 7.5, 8.5, 9.5, 10.5], side_lines=[2.5, 3.5, 4.5])
    totals = [lines.total_over[l] for l in [6.5, 7.5, 8.5, 9.5, 10.5]]
    assert totals == sorted(totals, reverse=True)
    assert all(totals[i] > totals[i + 1] for i in range(len(totals) - 1))


def test_derive_count_lines_side_over_is_monotonic():
    matrix = build_count_matrix(mu_home=5.5, alpha_home=0.3, mu_away=4.5, alpha_away=0.3, max_count=25)
    lines = derive_count_lines_from_matrix(matrix, total_lines=[6.5], side_lines=[2.5, 3.5, 4.5, 5.5])
    for key in ("home_over", "away_over"):
        vals = [getattr(lines, key)[l] for l in [2.5, 3.5, 4.5, 5.5]]
        assert vals == sorted(vals, reverse=True)


def test_derive_count_lines_renormalizes_truncated_matrix():
    # max_count chico a proposito para forzar truncamiento real; el total
    # de la linea mas baja debe seguir siendo <= 1 y > 0.
    matrix = build_count_matrix(mu_home=5.0, alpha_home=0.3, mu_away=5.0, alpha_away=0.3, max_count=6)
    lines = derive_count_lines_from_matrix(matrix, total_lines=[0.5], side_lines=[0.5])
    assert 0.0 < lines.total_over[0.5] <= 1.0


def test_derive_count_lines_independent_marginals_consistent_with_total():
    """Para NB independientes, P(total > L) debe ser calculable como suma
    sobre la matriz conjunta (no una aproximacion separada) -- se verifica
    contra un caso chico calculado a mano."""
    matrix = build_count_matrix(mu_home=1.0, alpha_home=0.0, mu_away=1.0, alpha_away=0.0, max_count=20)
    lines = derive_count_lines_from_matrix(matrix, total_lines=[0.5], side_lines=[])
    # P(total > 0.5) = 1 - P(home=0, away=0) = 1 - poisson(0,1)*poisson(0,1)
    import math

    p00 = math.exp(-1.0) * math.exp(-1.0)
    assert lines.total_over[0.5] == pytest.approx(1.0 - p00, rel=1e-6)
