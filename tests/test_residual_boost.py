import math
from datetime import datetime, timedelta

import pytest

from models.residual_boost import (
    ResidualFeatureRow,
    ResidualBoostModel,
    ResidualBoostConfig,
    prediction_records_residual,
)

FEATURE_NAMES = ("elo_diff", "rest_days", "is_home_f")


def _row(fixture_id, league_id, starting_at, team_id, is_home, value, base_lambda, elo_diff, rest_days):
    return ResidualFeatureRow(
        fixture_id=fixture_id, league_id=league_id, starting_at=starting_at,
        team_id=team_id, is_home=is_home, value=value, base_lambda=base_lambda,
        features=(elo_diff, rest_days, 1.0 if is_home else 0.0),
    )


def _make_rows(n=400, seed=11):
    import random

    rng = random.Random(seed)
    start = datetime(2020, 1, 1)
    rows = []
    for i in range(n):
        fid = i + 1
        date = start + timedelta(days=i)
        base_lambda_home = 1.3
        base_lambda_away = 1.1
        # senial aprendible: mas elo_diff -> mas goles reales que la base
        elo_diff = (i % 7) - 3  # -3..3
        rest_days = 5.0 + (i % 3)
        home_val = max(0, round(rng.gauss(base_lambda_home + 0.15 * elo_diff, 1.0)))
        away_val = max(0, round(rng.gauss(base_lambda_away - 0.15 * elo_diff, 1.0)))
        rows.append(_row(fid, 1, date, 10 + i % 14, True, home_val, base_lambda_home, elo_diff, rest_days))
        rows.append(_row(fid, 1, date, 30 + i % 14, False, away_val, base_lambda_away, -elo_diff, rest_days))
    return rows


def test_residual_model_predicts_positive_corrected_lambda():
    rows = _make_rows()
    model = ResidualBoostModel(FEATURE_NAMES, ResidualBoostConfig())
    model.fit(rows)
    corrected = model.predict_one(base_lambda=1.3, features=(0.0, 5.0, 1.0))
    assert corrected > 0.0


def test_residual_model_learns_the_correction_direction():
    """Con elo_diff alto, la lambda corregida debe superar la base_lambda
    (la señal esta puesta a proposito en los datos sinteticos)."""
    rows = _make_rows(n=800)
    model = ResidualBoostModel(FEATURE_NAMES, ResidualBoostConfig())
    model.fit(rows)
    corrected_low = model.predict_one(base_lambda=1.3, features=(-3.0, 5.0, 1.0))
    corrected_high = model.predict_one(base_lambda=1.3, features=(3.0, 5.0, 1.0))
    assert corrected_high > corrected_low


def test_prediction_records_residual_is_chronological():
    rows = _make_rows(n=600)
    recs = prediction_records_residual(rows, n_windows=3)
    assert 0 < len(recs) < len(rows)


def test_residual_model_is_deterministic_across_independent_fits():
    """Reports/24: dos `fit()` independientes (mismos datos, mismo config
    default -- `deterministic=True`, `force_row_wise=True`, `num_threads=1`,
    semillas fijas) deben producir predicciones IDENTICAS bit a bit, no solo
    "parecidas". Guard real (no tautologico): entrena dos boosters distintos
    desde cero y compara sus predicciones sobre un batch nuevo, no reusa el
    mismo objeto ni compara un modelo contra si mismo."""
    rows = _make_rows(n=500)
    query_features = [(float(d), 5.0 + (d % 3), 1.0 if d % 2 == 0 else 0.0) for d in range(-3, 4)]
    query_base_lambdas = [1.3] * len(query_features)

    model_a = ResidualBoostModel(FEATURE_NAMES, ResidualBoostConfig())
    model_a.fit(rows)
    preds_a = model_a.predict_batch(query_base_lambdas, query_features)

    model_b = ResidualBoostModel(FEATURE_NAMES, ResidualBoostConfig())
    model_b.fit(rows)
    preds_b = model_b.predict_batch(query_base_lambdas, query_features)

    assert preds_a == preds_b


def test_prediction_records_residual_is_deterministic_across_runs():
    """Mismo chequeo que arriba pero sobre el pipeline walk-forward completo
    (`prediction_records_residual`, el que realmente usa scripts/phase5_goals.py
    y scripts/train_final_models.py) -- dos corridas independientes deben
    coincidir fixture por fixture, campo por campo."""
    rows = _make_rows(n=600)
    recs_a = prediction_records_residual(rows, n_windows=3)
    recs_b = prediction_records_residual(rows, n_windows=3)

    assert len(recs_a) == len(recs_b) > 0
    by_key_a = {(r.fixture_id, r.team_id): r.corrected_lambda for r in recs_a}
    by_key_b = {(r.fixture_id, r.team_id): r.corrected_lambda for r in recs_b}
    assert by_key_a == by_key_b


def test_prediction_records_residual_no_future_info_used_in_fit():
    """Mutar el valor de un partido futuro no puede cambiar la lambda
    corregida de un bloque anterior -- ventanas EXPLICITAS."""
    rows = _make_rows(n=800, seed=5)
    start = rows[0].starting_at
    w1 = (start + timedelta(days=240), start + timedelta(days=350))
    w2 = (start + timedelta(days=350), start + timedelta(days=470))
    windows = [w1, w2]

    future_idx = int(len(rows) * 0.7)
    rows_base = rows[:future_idx]
    from dataclasses import replace

    mutated_row = replace(rows[future_idx], value=999)

    recs1 = prediction_records_residual(rows_base, windows=windows)
    recs2 = prediction_records_residual(rows_base + [mutated_row], windows=windows)

    by1 = {(r.fixture_id, r.team_id): r for r in recs1}
    by2 = {(r.fixture_id, r.team_id): r for r in recs2}
    common = set(by1) & set(by2)
    assert common, "debe haber predicciones comunes entre las dos corridas"
    for key in common:
        assert by1[key].corrected_lambda == pytest.approx(by2[key].corrected_lambda, abs=1e-9)


def test_residual_model_with_heavy_regularization_barely_moves_from_base_lambda():
    """Config con L2 extremo: los arboles no pueden aportar una correccion
    significativa -- la lambda corregida debe quedar MUY cerca de la base
    (no exactamente igual, LightGBM no permite 0 iteraciones, pero la
    regularizacion empuja la salida de cada hoja hacia 0). Confirma que el
    offset se aplica bien: sin señal real, no hay una correccion fantasma."""
    rows = _make_rows(n=200)
    config = ResidualBoostConfig(lgbm_params={
        "objective": "poisson", "num_iterations": 3, "lambda_l2": 1e8,
        "verbosity": -1, "deterministic": True, "num_threads": 1, "seed": 42,
    })
    model = ResidualBoostModel(FEATURE_NAMES, config)
    model.fit(rows)
    corrected = model.predict_one(base_lambda=1.7, features=(2.0, 6.0, 1.0))
    assert corrected == pytest.approx(1.7, rel=0.02)
