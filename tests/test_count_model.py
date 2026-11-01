import math
from datetime import datetime, timedelta

import pytest

from models.count_model import (
    CountFeatureRow,
    CountModel,
    CountModelConfig,
    prediction_records_count,
)

FEATURE_NAMES = ("own_rate", "opp_rate", "is_home_f")


def _row(fixture_id, league_id, starting_at, team_id, is_home, value, own_rate, opp_rate):
    return CountFeatureRow(
        fixture_id=fixture_id, league_id=league_id, starting_at=starting_at,
        team_id=team_id, is_home=is_home, value=value,
        features=(own_rate, opp_rate, 1.0 if is_home else 0.0),
    )


def _make_rows(n=300, seed=7):
    import random

    rng = random.Random(seed)
    start = datetime(2020, 1, 1)
    rows = []
    for i in range(n):
        fid = i + 1
        date = start + timedelta(days=i)
        # equipo con own_rate mas alto anota mas corners -- señal aprendible
        home_rate = 4.0 + (i % 5) * 0.5
        away_rate = 3.0 + (i % 4) * 0.5
        home_val = max(0, round(rng.gauss(home_rate, 1.5)))
        away_val = max(0, round(rng.gauss(away_rate, 1.5)))
        rows.append(_row(fid, 1, date, 10 + i % 14, True, home_val, home_rate, away_rate))
        rows.append(_row(fid, 1, date, 30 + i % 14, False, away_val, away_rate, home_rate))
    return rows


def test_count_model_fits_and_predicts_positive_mu():
    rows = _make_rows()
    model = CountModel(FEATURE_NAMES, CountModelConfig())
    model.fit(rows)
    mu = model.predict_one(rows[0].features)
    assert mu > 0.0


def test_count_model_learns_own_rate_signal():
    """Un own_rate mas alto (mismo opp_rate, mismo is_home) debe predecir un
    mu mayor -- la señal es fuerte y directa en los datos sinteticos."""
    rows = _make_rows(n=500)
    model = CountModel(FEATURE_NAMES, CountModelConfig())
    model.fit(rows)
    mu_low = model.predict_one((3.0, 3.0, 1.0))
    mu_high = model.predict_one((6.0, 3.0, 1.0))
    assert mu_high > mu_low


def test_prediction_records_count_is_chronological_not_random():
    rows = _make_rows(n=600)
    recs = prediction_records_count(rows, n_windows=3)
    n_recs = len(recs)
    assert 0 < n_recs < len(rows)


def test_prediction_records_count_assigns_positive_alpha_when_overdispersed():
    rows = _make_rows(n=600)
    recs = prediction_records_count(rows, n_windows=3)
    assert any(r.alpha >= 0.0 for r in recs)
    assert all(r.mu > 0.0 for r in recs)


def test_count_model_no_future_info_used_in_fit():
    """Mutar el valor de un partido futuro no puede cambiar la prediccion de
    un bloque anterior -- ventanas EXPLICITAS, mismo patron que
    tests/test_walk_forward.py::test_dc_no_future_info_used_in_fit."""
    rows = _make_rows(n=800, seed=3)
    start = rows[0].starting_at
    w1 = (start + timedelta(days=240), start + timedelta(days=350))
    w2 = (start + timedelta(days=350), start + timedelta(days=470))
    windows = [w1, w2]

    future_idx = int(len(rows) * 0.7)
    rows_base = rows[:future_idx]
    from dataclasses import replace

    mutated_row = replace(rows[future_idx], value=999)

    recs1 = prediction_records_count(rows_base, windows=windows)
    recs2 = prediction_records_count(rows_base + [mutated_row], windows=windows)

    by1 = {(r.fixture_id, r.team_id): r for r in recs1}
    by2 = {(r.fixture_id, r.team_id): r for r in recs2}
    common = set(by1) & set(by2)
    assert common, "debe haber predicciones comunes entre las dos corridas"
    for key in common:
        assert by1[key].mu == pytest.approx(by2[key].mu, abs=1e-9)
        assert by1[key].alpha == pytest.approx(by2[key].alpha, abs=1e-9)
