"""Probabilidad implicita des-vigorizada por 3 metodos (PROMPT~1.MD):
multiplicativo (normalizacion proporcional simple), Shin (modela una
fraccion z de apostadores informados), y potencia (exponente k que hace
que las probabilidades sumen 1). Los tres deben: sumar exactamente 1,
preservar el ORDEN relativo de las probabilidades crudas, y coincidir
entre si en el caso simetrico (sin favorito).
"""

import pytest

from features.odds_devig import devig_multiplicative, devig_power, devig_shin


def _raw_probs(odds: list[float]) -> list[float]:
    return [1.0 / o for o in odds]


def test_multiplicative_sums_to_one():
    raw = _raw_probs([1.9, 3.5, 4.2])  # overround real
    fair = devig_multiplicative(raw)
    assert sum(fair) == pytest.approx(1.0)


def test_multiplicative_preserves_relative_proportions():
    raw = _raw_probs([1.9, 3.5, 4.2])
    fair = devig_multiplicative(raw)
    assert fair[0] / fair[1] == pytest.approx(raw[0] / raw[1])


def test_multiplicative_is_a_noop_when_already_fair():
    raw = [0.5, 1.0 / 3, 1.0 / 6]  # ya suma 1.0
    fair = devig_multiplicative(raw)
    for f, r in zip(fair, raw):
        assert f == pytest.approx(r)


def test_shin_sums_to_one():
    raw = _raw_probs([1.9, 3.5, 4.2])
    fair = devig_shin(raw)
    assert sum(fair) == pytest.approx(1.0, abs=1e-6)


def test_shin_preserves_order():
    raw = _raw_probs([1.9, 3.5, 4.2])
    fair = devig_shin(raw)
    assert fair[0] > fair[1] > fair[2]


def test_shin_reduces_to_uniform_when_symmetric():
    raw = _raw_probs([3.0, 3.0, 3.0])  # simetrico, overround real
    fair = devig_shin(raw)
    for f in fair:
        assert f == pytest.approx(1.0 / 3, abs=1e-6)


def test_power_sums_to_one():
    raw = _raw_probs([1.9, 3.5, 4.2])
    fair = devig_power(raw)
    assert sum(fair) == pytest.approx(1.0, abs=1e-6)


def test_power_preserves_order():
    raw = _raw_probs([1.9, 3.5, 4.2])
    fair = devig_power(raw)
    assert fair[0] > fair[1] > fair[2]


def test_power_reduces_to_uniform_when_symmetric():
    raw = _raw_probs([3.0, 3.0, 3.0])
    fair = devig_power(raw)
    for f in fair:
        assert f == pytest.approx(1.0 / 3, abs=1e-6)


def test_all_three_methods_agree_in_the_symmetric_case():
    raw = _raw_probs([2.85, 2.85, 2.85])
    m = devig_multiplicative(raw)
    s = devig_shin(raw)
    p = devig_power(raw)
    for i in range(3):
        assert m[i] == pytest.approx(s[i], abs=1e-6)
        assert m[i] == pytest.approx(p[i], abs=1e-6)


def test_devig_with_zero_overround_is_a_noop_for_all_methods():
    raw = [0.5, 0.3, 0.2]  # ya suma exactamente 1
    for fn in (devig_multiplicative, devig_shin, devig_power):
        fair = fn(raw)
        for f, r in zip(fair, raw):
            assert f == pytest.approx(r, abs=1e-6)
