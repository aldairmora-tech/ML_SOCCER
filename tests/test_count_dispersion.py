import pytest

from models.count_dispersion import estimate_alpha_method_of_moments


def test_alpha_is_zero_when_residual_variance_matches_poisson_exactly():
    # simulacion exacta: var(y-mu) == mean(mu) -> alpha=0 (Poisson puro)
    mus = [3.0, 3.0, 3.0, 3.0]
    ys = [1.0, 5.0, 3.0, 5.0]  # var muestral de (y-mu): mean=1, var=(4+4+0+4)/4=3=mean(mu)
    alpha = estimate_alpha_method_of_moments(ys, mus)
    assert alpha == pytest.approx(0.0, abs=1e-9)


def test_alpha_is_positive_when_residual_variance_exceeds_poisson():
    mus = [5.0] * 6
    ys = [0.0, 0.0, 5.0, 5.0, 10.0, 10.0]  # var mucho mayor que la media
    alpha = estimate_alpha_method_of_moments(ys, mus)
    assert alpha > 0.0


def test_alpha_never_negative_even_when_underdispersed():
    # varianza observada MENOR que la media (underdispersion) -> se clampea a 0,
    # nunca un alpha negativo (NB no admite dispersion "negativa")
    mus = [4.0] * 5
    ys = [4.0, 4.0, 4.0, 4.0, 4.0]  # varianza cero, menor que la media
    alpha = estimate_alpha_method_of_moments(ys, mus)
    assert alpha == 0.0


def test_alpha_raises_on_empty_input():
    with pytest.raises(ValueError):
        estimate_alpha_method_of_moments([], [])


def test_alpha_matches_known_negative_binomial_generation():
    """Genera muestras NB2(mu=8, alpha=0.5) deterministicamente (numpy con
    seed fija) y verifica que el estimador recupera un alpha cercano."""
    import numpy as np

    rng = np.random.default_rng(42)
    mu, true_alpha = 8.0, 0.5
    r = 1.0 / true_alpha
    p = r / (r + mu)
    samples = rng.negative_binomial(r, p, size=20000)
    mus = [mu] * len(samples)
    alpha_hat = estimate_alpha_method_of_moments(list(samples.astype(float)), mus)
    assert alpha_hat == pytest.approx(true_alpha, rel=0.15)
