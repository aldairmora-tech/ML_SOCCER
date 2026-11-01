"""Cortes de ventana walk-forward, compartidos entre familias de mercado
(goles en `models/walk_forward.py`, corners/tarjetas en
`models/count_model.py`). Generico sobre cualquier lista de filas con
``starting_at`` y ``fixture_id`` -- no depende del tipo de target.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Protocol


class _HasStartingAt(Protocol):
    starting_at: datetime
    fixture_id: int


def split_window_cuts(
    target_rows: list[_HasStartingAt],
    n_windows: int,
) -> list[tuple[datetime, datetime]]:
    """Devuelve los cortes (fit_until, predict_until) del walk-forward.

    Entrena hasta ``fit_until``, predice el bloque
    (fit_until, predict_until]. El primer corte se asegura de dejar al
    menos ~15% de la muestra para el fit inicial; los cortes son
    percentiles de la distribucion de fechas.
    """
    ordered = sorted(target_rows, key=lambda r: (r.starting_at, r.fixture_id))
    if not ordered:
        return []
    start = ordered[0].starting_at
    end = ordered[-1].starting_at
    span_days = max(30, (end - start).total_seconds() / 86400.0)

    cuts: list[tuple[datetime, datetime]] = []
    # primer fit: 25% de la ventana; luego bloques de (75% / n_windows)
    first_fit = start + timedelta(days=span_days * 0.25)
    remaining_start = first_fit
    block_size = span_days * 0.75 / n_windows

    for _ in range(n_windows):
        predict_end = remaining_start + timedelta(days=block_size)
        if predict_end > end:
            predict_end = end
        if predict_end > remaining_start:
            cuts.append((remaining_start, predict_end))
        remaining_start = predict_end
    return cuts
