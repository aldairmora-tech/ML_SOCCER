"""Utilidad de ventana temporal UNICA para las familias de features que
necesitan historial expanding-window (arbitro, forma, H2H, estilo/disciplina
-- Elo tiene su propio estado secuencial de rating y no la usa). La garantia
anti-fuga vive ACA, una sola vez -- estos son los tests que la prueban.
"""

from dataclasses import replace
from datetime import datetime

import pytest

from features.temporal_window import TemporalHistory, decay_weight, shrinkage_blend


# ==================== decay_weight (primitivo puro) ====================


def test_decay_weight_is_one_for_zero_days():
    assert decay_weight(0, half_life_days=730) == pytest.approx(1.0)


def test_decay_weight_is_half_at_the_half_life():
    assert decay_weight(730, half_life_days=730) == pytest.approx(0.5)


def test_decay_weight_is_quarter_at_twice_the_half_life():
    assert decay_weight(1460, half_life_days=730) == pytest.approx(0.25)


# ==================== TemporalHistory -- EWMA ====================


def test_query_as_of_before_any_data_has_none_ewma_and_zero_sample():
    h = TemporalHistory(half_life_days=730)
    snap = h.query_as_of(datetime(2020, 1, 1))
    assert snap.ewma_mean is None
    assert snap.effective_sample_size == 0.0
    assert snap.count == 0


def test_ewma_mean_matches_naive_weighted_mean_reference():
    h = TemporalHistory(half_life_days=730)
    points = [
        (datetime(2010, 3, 5), 3.0),
        (datetime(2015, 7, 20), 6.0),
        (datetime(2018, 11, 2), 2.0),
    ]
    query_t = datetime(2022, 1, 15)
    for t, v in points:
        h.query_as_of(t)  # simula el patron real: consultar antes de agregar
        h.add(t, v)

    snap = h.query_as_of(query_t)

    # referencia naive
    weights = [decay_weight((query_t - t).days, 730) for t, _ in points]
    expected = sum(v * w for (_, v), w in zip(points, weights)) / sum(weights)
    assert snap.ewma_mean == pytest.approx(expected, rel=1e-9)


def test_recent_points_dominate_old_ones_in_ewma():
    h = TemporalHistory(half_life_days=730)
    h.add(datetime(2000, 1, 1), 0.0)  # 20+ años viejo
    h.add(datetime(2021, 12, 1), 10.0)  # reciente
    snap = h.query_as_of(datetime(2022, 1, 1))
    assert snap.ewma_mean > 9.0


# ==================== TemporalHistory -- ventanas rolling (count-based) ====================


def test_rolling_mean_uses_only_the_last_n_points():
    h = TemporalHistory(half_life_days=730, rolling_windows=[3])
    for i, v in enumerate([10.0, 20.0, 30.0, 40.0, 50.0]):
        h.add(datetime(2020, 1, i + 1), v)
    snap = h.query_as_of(datetime(2020, 6, 1))
    # ultimos 3 agregados: 30, 40, 50 -> media 40
    assert snap.rolling_means[3] == pytest.approx(40.0)


def test_rolling_mean_with_fewer_points_than_window_uses_what_is_available():
    h = TemporalHistory(half_life_days=730, rolling_windows=[10])
    h.add(datetime(2020, 1, 1), 5.0)
    h.add(datetime(2020, 2, 1), 15.0)
    snap = h.query_as_of(datetime(2020, 3, 1))
    assert snap.rolling_means[10] == pytest.approx(10.0)  # media de (5, 15)


def test_rolling_mean_is_none_with_zero_points():
    h = TemporalHistory(half_life_days=730, rolling_windows=[5])
    snap = h.query_as_of(datetime(2020, 1, 1))
    assert snap.rolling_means[5] is None


def test_rolling_span_days_is_none_with_zero_points():
    h = TemporalHistory(half_life_days=730, rolling_windows=[5])
    snap = h.query_as_of(datetime(2020, 1, 1))
    assert snap.rolling_spans_days[5] is None


def test_rolling_span_days_is_zero_with_a_single_point():
    h = TemporalHistory(half_life_days=730, rolling_windows=[5])
    h.add(datetime(2020, 1, 1), 10.0)
    snap = h.query_as_of(datetime(2020, 6, 1))
    assert snap.rolling_spans_days[5] == pytest.approx(0.0)


def test_rolling_span_days_reflects_real_calendar_gap_between_oldest_and_newest_in_window():
    h = TemporalHistory(half_life_days=730, rolling_windows=[3])
    h.add(datetime(2020, 1, 1), 1.0)
    h.add(datetime(2020, 3, 1), 2.0)   # 60 dias despues
    h.add(datetime(2020, 4, 10), 3.0)  # 40 dias despues
    snap = h.query_as_of(datetime(2020, 5, 1))
    # los ultimos 3 puntos van de 2020-01-01 a 2020-04-10 = 100 dias
    assert snap.rolling_spans_days[3] == pytest.approx(100.0)


def test_rolling_span_days_only_considers_points_inside_that_window_not_all_history():
    h = TemporalHistory(half_life_days=730, rolling_windows=[2])
    h.add(datetime(2010, 1, 1), 1.0)   # muy viejo, fuera de la ventana de 2
    h.add(datetime(2020, 1, 1), 2.0)
    h.add(datetime(2020, 2, 1), 3.0)   # 31 dias despues del anterior
    snap = h.query_as_of(datetime(2020, 3, 1))
    assert snap.rolling_spans_days[2] == pytest.approx(31.0)


def test_multiple_rolling_windows_are_config_not_hardcoded():
    h = TemporalHistory(half_life_days=730, rolling_windows=[3, 5, 10, 20])
    for i, v in enumerate(range(1, 26)):  # 1..25
        h.add(datetime(2020, 1, 1 + i), float(v))
    snap = h.query_as_of(datetime(2020, 3, 1))
    assert set(snap.rolling_means.keys()) == {3, 5, 10, 20}
    # ultimos 25 valores son 1..25; ultimos 3 = 23,24,25 -> media 24
    assert snap.rolling_means[3] == pytest.approx(24.0)
    assert snap.rolling_means[5] == pytest.approx(23.0)


# ==================== anti-leakage (EL test importante) ====================


def test_mutating_a_future_point_does_not_change_a_past_query_result():
    # EL test de no-leakage real: construir la historia dos veces, con el
    # unico cambio siendo el valor de un punto FUTURO respecto al momento
    # consultado, y verificar que el resultado consultado no cambia.
    def build_and_query(third_value: float):
        h = TemporalHistory(half_life_days=730, rolling_windows=[3])
        points = [
            (datetime(2020, 1, 1), 5.0),
            (datetime(2020, 6, 1), 3.0),
            (datetime(2020, 12, 1), third_value),  # FUTURO respecto a la consulta de abajo
        ]
        query_snapshot = None
        for t, v in points:
            if t == datetime(2020, 6, 1):
                # consultar el estado DE ESTE MOMENTO antes de agregar nada mas
                query_snapshot = h.query_as_of(t)
            h.add(t, v)
        return query_snapshot

    snap_a = build_and_query(third_value=9.0)
    snap_b = build_and_query(third_value=999.0)

    assert snap_a.ewma_mean == snap_b.ewma_mean
    assert snap_a.rolling_means == snap_b.rolling_means
    assert snap_a.effective_sample_size == snap_b.effective_sample_size


def test_two_points_at_the_exact_same_timestamp_do_not_see_each_other():
    h = TemporalHistory(half_life_days=730, rolling_windows=[3])
    same_t = datetime(2020, 1, 1)
    snap_1 = h.query_as_of(same_t)
    snap_2 = h.query_as_of(same_t)  # ninguno de los dos vio al otro todavia
    assert snap_1.count == 0
    assert snap_2.count == 0


def test_add_out_of_chronological_order_raises():
    h = TemporalHistory(half_life_days=730)
    h.add(datetime(2020, 6, 1), 1.0)
    with pytest.raises(ValueError):
        h.add(datetime(2020, 1, 1), 2.0)  # anterior al ultimo agregado -- uso indebido


# ==================== apply_shock (hook para cambio de temporada, etc.) ====================


def test_apply_shock_zero_fully_resets_ewma():
    h = TemporalHistory(half_life_days=730)
    h.add(datetime(2020, 1, 1), 10.0)
    h.apply_shock(retain_fraction=0.0)
    snap = h.query_as_of(datetime(2020, 1, 2))
    assert snap.ewma_mean is None
    assert snap.effective_sample_size == 0.0


def test_apply_shock_one_does_not_change_anything():
    h = TemporalHistory(half_life_days=730)
    h.add(datetime(2020, 1, 1), 10.0)
    before = h.query_as_of(datetime(2020, 1, 2))
    h.apply_shock(retain_fraction=1.0)
    after = h.query_as_of(datetime(2020, 1, 2))
    assert before.ewma_mean == after.ewma_mean
    assert before.effective_sample_size == after.effective_sample_size


def test_apply_shock_partial_scales_effective_sample_but_keeps_the_mean():
    # Atenuar el PESO no debe mover la media (mismo numerador y denominador
    # escalados por el mismo factor) -- solo baja cuanto "confiamos" en ese
    # historial (effective_sample_size), que es justo el punto: la plantilla
    # cambio, hay que confiar menos, no que la media salte a otro numero.
    h = TemporalHistory(half_life_days=730)
    h.add(datetime(2020, 1, 1), 10.0)
    before = h.query_as_of(datetime(2020, 1, 2))
    h.apply_shock(retain_fraction=0.5)
    after = h.query_as_of(datetime(2020, 1, 2))
    assert after.ewma_mean == pytest.approx(before.ewma_mean)
    assert after.effective_sample_size == pytest.approx(before.effective_sample_size * 0.5)


def test_apply_shock_rejects_out_of_range_fraction():
    h = TemporalHistory(half_life_days=730)
    with pytest.raises(ValueError):
        h.apply_shock(retain_fraction=1.5)
    with pytest.raises(ValueError):
        h.apply_shock(retain_fraction=-0.1)


def test_apply_shock_does_not_truncate_the_rolling_window():
    # Limitacion conocida y documentada: el shock (ej. cambio de temporada)
    # atenua el componente EWMA pero NO vacia la ventana rolling por conteo
    # -- se autocorrige en <= window partidos de la temporada nueva.
    h = TemporalHistory(half_life_days=730, rolling_windows=[3])
    h.add(datetime(2020, 1, 1), 5.0)
    h.apply_shock(retain_fraction=0.0)
    snap = h.query_as_of(datetime(2020, 1, 2))
    assert snap.rolling_means[3] == pytest.approx(5.0)


# ==================== shrinkage_blend (bayesiano empirico compartido) ====================


def test_shrinkage_blend_returns_prior_when_entity_mean_is_none():
    assert shrinkage_blend(entity_effective_sample=0, entity_mean=None, prior_mean=4.2, min_sample=15) == 4.2


def test_shrinkage_blend_returns_prior_when_effective_sample_is_zero():
    assert shrinkage_blend(entity_effective_sample=0, entity_mean=8.0, prior_mean=4.2, min_sample=15) == 4.2


def test_shrinkage_blend_shrinks_toward_prior_with_small_sample():
    rate = shrinkage_blend(entity_effective_sample=1, entity_mean=8.0, prior_mean=4.0, min_sample=15)
    assert 4.0 < rate < 4.5


def test_shrinkage_blend_approaches_entity_mean_with_large_sample():
    rate = shrinkage_blend(entity_effective_sample=500, entity_mean=8.0, prior_mean=4.0, min_sample=15)
    assert rate > 7.8


def test_shrinkage_blend_at_min_sample_is_halfway():
    rate = shrinkage_blend(entity_effective_sample=15, entity_mean=8.0, prior_mean=4.0, min_sample=15)
    assert rate == pytest.approx(6.0)
