"""Utilidad de ventana temporal UNICA para features expanding-window
(arbitro, forma, H2H, estilo/disciplina). La garantia anti-fuga vive ACA,
una sola vez -- ver tests/test_temporal_window.py. Si cada familia
implementara su propio bucle de historial, tendriamos una oportunidad de
introducir la misma fuga por cada familia; con esto hay una sola.

Patron de uso obligatorio (el mismo ya probado en
features/build_referee_features.py y features/build_elo_features.py antes
de esta consolidacion):

    history = TemporalHistory(half_life_days=..., rolling_windows=[3,5,10,20])
    for row in ordered_by_starting_at:                 # orden cronologico ESTRICTO
        snapshot = history.query_as_of(row.starting_at)  # SOLO ve lo agregado antes
        ...usar snapshot para construir el feature de `row`...
        history.add(row.starting_at, row.value)           # recien AHORA se agrega

Para partidos con el MISMO timestamp: llamar `query_as_of` para TODOS antes
de `add` para CUALQUIERA de ellos (mismo patron "batch" ya usado en los
orquestadores) -- ninguno debe ver al otro.
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass
from datetime import datetime


def decay_weight(days_since: float, half_life_days: float) -> float:
    """Peso `exp(-xi * dias)` con `xi = ln(2) / half_life_days` -- UNICA
    definicion de decaimiento temporal del proyecto. Todas las familias
    (arbitro, forma, H2H, estilo) la consumen de aca, no reimplementan la
    formula por separado."""
    xi = math.log(2) / half_life_days
    return math.exp(-xi * days_since)


def shrinkage_blend(
    entity_effective_sample: float,
    entity_mean: float | None,
    prior_mean: float,
    min_sample: float,
) -> float:
    """Shrinkage bayesiano empirico UNICO del proyecto: pondera la media
    propia de una entidad (arbitro, equipo, ...) hacia un `prior_mean` (ej.
    la media de liga) en funcion de cuanta muestra EFECTIVA tiene (peso =
    entity_effective_sample / (entity_effective_sample + min_sample)).

    Con muestra 0 (o media propia desconocida) colapsa COMPLETAMENTE al
    prior -- nunca lanza, nunca devuelve None/NaN. Necesario porque en
    produccion muchas entidades (arbitro sin asignar, equipo recien
    ascendido) no tienen historial propio todavia."""
    if entity_mean is None or entity_effective_sample <= 0:
        return prior_mean
    weight = entity_effective_sample / (entity_effective_sample + min_sample)
    return weight * entity_mean + (1 - weight) * prior_mean


@dataclass(frozen=True)
class TemporalSnapshot:
    """Vista de una `TemporalHistory` al momento de consultarla -- por
    construccion, SOLO refleja informacion estrictamente anterior al
    timestamp consultado."""

    count: int
    effective_sample_size: float
    ewma_mean: float | None
    rolling_means: dict[int, float | None]  # tamaño de ventana -> media simple de los ultimos N puntos
    rolling_spans_days: dict[int, float | None]  # tamaño de ventana -> dias entre el punto mas viejo y el mas nuevo DENTRO de esa ventana (None sin puntos, 0.0 con 1 solo)


class TemporalHistory:
    """Historial expanding-window de UNA entidad (un equipo, un arbitro, un
    par H2H, ...). El llamador mantiene un dict `{entity_id: TemporalHistory}`
    para cada familia -- esta clase no sabe de equipos/arbitros/ligas, solo
    de una secuencia (timestamp, valor).

    Combina dos mecanismos, ambos O(1) amortizado por punto:
    - EWMA (`ewma_mean`, `effective_sample_size`): acumulador exacto por
      telescopia de la exponencial (`exp(-xi*(T2-t_i)) =
      exp(-xi*(T2-T1)) * exp(-xi*(T1-t_i))` para T1 < T2) -- NO es una
      aproximacion, ver tests/test_temporal_window.py contra una
      referencia naive.
    - Ventanas rolling por CONTEO (`rolling_means`, ej. ultimos 3/5/10/20
      partidos sin ponderar): `deque(maxlen=...)`, tambien O(1) amortizado.
    """

    def __init__(self, half_life_days: float, rolling_windows: list[int] | None = None):
        self.half_life_days = half_life_days
        self.rolling_windows = sorted(set(rolling_windows or []))
        max_window = max(self.rolling_windows) if self.rolling_windows else 0
        self._recent: deque[tuple[datetime, float]] = deque(maxlen=max_window) if max_window else deque()
        self._decay_sum = 0.0
        self._decay_count = 0.0
        self._raw_count = 0
        self._last_t: datetime | None = None

    def _decay_to(self, t: datetime) -> None:
        if self._last_t is None:
            self._last_t = t
            return
        days = (t - self._last_t).days
        if days > 0:
            factor = decay_weight(days, self.half_life_days)
            self._decay_sum *= factor
            self._decay_count *= factor
            self._last_t = t

    def query_as_of(self, t: datetime) -> TemporalSnapshot:
        self._decay_to(t)
        ewma = self._decay_sum / self._decay_count if self._decay_count > 0 else None
        recent_list = list(self._recent)
        rolling_means: dict[int, float | None] = {}
        rolling_spans_days: dict[int, float | None] = {}
        for window in self.rolling_windows:
            window_points = recent_list[-window:]
            if window_points:
                values = [v for _, v in window_points]
                rolling_means[window] = sum(values) / len(values)
                rolling_spans_days[window] = float((window_points[-1][0] - window_points[0][0]).days)
            else:
                rolling_means[window] = None
                rolling_spans_days[window] = None
        return TemporalSnapshot(
            count=self._raw_count,
            effective_sample_size=self._decay_count,
            ewma_mean=ewma,
            rolling_means=rolling_means,
            rolling_spans_days=rolling_spans_days,
        )

    def apply_shock(self, retain_fraction: float) -> None:
        """Atenua el componente EWMA por un factor ADICIONAL al decaimiento
        normal por tiempo -- hook generico para eventos que ameritan un
        salto de "olvido" mas alla del simple paso de los dias (ej. cambio
        de temporada en Forma: la plantilla cambia, no solo pasan los
        dias -- ver features/build_form_features.py).

        `retain_fraction=0.0` es un reset completo del EWMA; `1.0` no hace
        nada. Escala numerador Y denominador por el mismo factor, asi que
        la MEDIA no se mueve -- lo que baja es `effective_sample_size`
        (cuanto confiar en ese historial), que es el punto: tras el shock,
        el historial pesa menos, no salta a otro numero.

        NO trunca la ventana rolling por conteo (limitacion conocida,
        documentada y testeada: se autocorrige en <= `window` partidos
        despues del shock)."""
        if not (0.0 <= retain_fraction <= 1.0):
            raise ValueError(f"retain_fraction debe estar en [0, 1], recibido {retain_fraction}")
        self._decay_sum *= retain_fraction
        self._decay_count *= retain_fraction

    def add(self, t: datetime, value: float) -> None:
        if self._last_t is not None and t < self._last_t:
            raise ValueError(
                f"add() recibio un timestamp ({t}) anterior al ultimo agregado "
                f"({self._last_t}) -- TemporalHistory exige orden cronologico "
                "estricto para garantizar anti-leakage. Uso indebido de quien llama."
            )
        self._decay_to(t)
        self._decay_sum += value
        self._decay_count += 1.0
        self._raw_count += 1
        self._recent.append((t, value))
