import random

import pytest

from models.calibration import (
    LineCalibrator,
    enforce_monotonic_line_probs,
    calibrate_line_vector,
)


def _make_miscalibrated_data(n=2000, seed=0, shift=0.15):
    """Genera probabilidades sistematicamente sub-confiadas: la prob.
    predicha es menor que la tasa real (p_real = p_predicha + shift,
    clampeado a [0,1]) -- un caso de miscalibracion limpio y conocido."""
    rng = random.Random(seed)
    probs, outcomes = [], []
    for _ in range(n):
        p = rng.uniform(0.05, 0.85)
        p_real = min(0.99, p + shift)
        outcome = rng.random() < p_real
        probs.append(p)
        outcomes.append(outcome)
    return probs, outcomes


def _ece(probs, outcomes, n_bins=10):
    from models.metrics import ece as ece_fn

    return ece_fn(probs, outcomes, n_bins)


def test_isotonic_calibrator_improves_ece_on_systematically_shifted_probs():
    train_probs, train_outcomes = _make_miscalibrated_data(seed=1)
    test_probs, test_outcomes = _make_miscalibrated_data(seed=2)

    cal = LineCalibrator(method="isotonic")
    cal.fit(train_probs, train_outcomes)
    calibrated_test = cal.calibrate(test_probs)

    ece_before = _ece(test_probs, test_outcomes)
    ece_after = _ece(calibrated_test, test_outcomes)
    assert ece_after < ece_before


def test_platt_calibrator_improves_ece_on_systematically_shifted_probs():
    train_probs, train_outcomes = _make_miscalibrated_data(seed=1)
    test_probs, test_outcomes = _make_miscalibrated_data(seed=2)

    cal = LineCalibrator(method="platt")
    cal.fit(train_probs, train_outcomes)
    calibrated_test = cal.calibrate(test_probs)

    ece_before = _ece(test_probs, test_outcomes)
    ece_after = _ece(calibrated_test, test_outcomes)
    assert ece_after < ece_before


def test_calibrator_fit_on_validation_block_applied_to_disjoint_test_block():
    """El calibrador se ajusta en un bloque y se aplica a otro DISTINTO --
    nunca se ajusta y evalua sobre las mismas filas (esa es la garantia de
    'bloque de validacion separado del test' del brief)."""
    val_probs, val_outcomes = _make_miscalibrated_data(seed=10, shift=0.2)
    test_probs, test_outcomes = _make_miscalibrated_data(seed=20, shift=0.2)

    cal = LineCalibrator(method="isotonic")
    cal.fit(val_probs, val_outcomes)
    calibrated = cal.calibrate(test_probs)

    assert len(calibrated) == len(test_probs)
    assert all(0.0 <= p <= 1.0 for p in calibrated)


def test_calibrator_output_is_bounded_between_zero_and_one():
    probs, outcomes = _make_miscalibrated_data(seed=3)
    for method in ("isotonic", "platt"):
        cal = LineCalibrator(method=method)
        cal.fit(probs, outcomes)
        calibrated = cal.calibrate([0.0, 0.5, 1.0, 0.01, 0.99])
        assert all(0.0 <= p <= 1.0 for p in calibrated)


def test_enforce_monotonic_line_probs_leaves_already_monotonic_vector_unchanged():
    lines = {0.5: 0.9, 1.5: 0.7, 2.5: 0.4, 3.5: 0.1}
    fixed = enforce_monotonic_line_probs(lines)
    for line in lines:
        assert fixed[line] == pytest.approx(lines[line], abs=1e-9)


def test_enforce_monotonic_line_probs_fixes_a_violation():
    # linea 1.5 tiene mas prob que la linea 0.5 -- violacion clara
    lines = {0.5: 0.6, 1.5: 0.75, 2.5: 0.5, 3.5: 0.2}
    fixed = enforce_monotonic_line_probs(lines)
    ordered_lines = sorted(fixed.keys())
    values = [fixed[l] for l in ordered_lines]
    assert all(values[i] >= values[i + 1] - 1e-9 for i in range(len(values) - 1))


def test_enforce_monotonic_line_probs_stays_close_to_original_when_fixing():
    lines = {0.5: 0.6, 1.5: 0.61, 2.5: 0.5, 3.5: 0.2}
    fixed = enforce_monotonic_line_probs(lines)
    # la correccion no debe ser descabellada: los valores ajustados quedan
    # cerca de los originales (proyeccion L2, no un reemplazo arbitrario)
    assert abs(fixed[0.5] - 0.6) < 0.1
    assert abs(fixed[1.5] - 0.61) < 0.1


def test_calibrate_line_vector_applies_per_line_calibration_then_enforces_monotonicity():
    val_probs_05, val_out_05 = _make_miscalibrated_data(seed=30, shift=0.3)
    val_probs_15, val_out_15 = _make_miscalibrated_data(seed=31, shift=0.05)

    cal_05 = LineCalibrator(method="isotonic")
    cal_05.fit(val_probs_05, val_out_05)
    cal_15 = LineCalibrator(method="isotonic")
    cal_15.fit(val_probs_15, val_out_15)

    calibrators = {0.5: cal_05, 1.5: cal_15}
    # 0.5 se shiftea mucho mas que 1.5 -- forzar caso donde el orden podria romperse
    raw = {0.5: 0.5, 1.5: 0.55}
    calibrated = calibrate_line_vector(raw, calibrators)
    ordered_lines = sorted(calibrated.keys())
    values = [calibrated[l] for l in ordered_lines]
    assert all(values[i] >= values[i + 1] - 1e-9 for i in range(len(values) - 1))
