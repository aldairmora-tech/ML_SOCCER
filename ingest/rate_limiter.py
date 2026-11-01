from __future__ import annotations

import time
from dataclasses import dataclass


@dataclass
class _EntityState:
    remaining: int
    reset_at: float  # en la misma escala que `clock()`


class RateLimiter:
    """Throttle reactivo y proporcional por entidad.

    Fase 0/1 hacian sprint-and-stop: dejar pasar todo hasta un umbral bajo y
    ahi frenar en seco hasta el reset completo. En una ingesta masiva de
    horas esa diferencia importa: aqui se reparte el consumo de forma pareja
    a lo largo de toda la ventana (`min_interval = tiempo_restante /
    llamadas_restantes`), y el frenazo en seco queda solo como ultimo
    recurso cuando el margen de seguridad ya se agoto.
    """

    def __init__(self, safety_margin: int = 0, clock=time.monotonic, sleeper=time.sleep):
        self._states: dict[str, _EntityState] = {}
        self._last_request_at: dict[str, float] = {}
        self._safety_margin = safety_margin
        self._clock = clock
        self._sleeper = sleeper

    def before_request(self, entity: str) -> None:
        state = self._states.get(entity)
        if state is None:
            return
        now = self._clock()
        time_left = state.reset_at - now
        if time_left <= 0:
            return  # la ventana ya deberia haberse reiniciado
        effective_remaining = state.remaining - self._safety_margin
        if effective_remaining <= 0:
            self._sleeper(time_left)
            return
        min_interval = time_left / effective_remaining
        last = self._last_request_at.get(entity)
        if last is not None:
            elapsed = now - last
            if elapsed < min_interval:
                self._sleeper(min_interval - elapsed)

    def update(self, entity: str, remaining: int, resets_in_seconds: float) -> None:
        now = self._clock()
        self._states[entity] = _EntityState(remaining=remaining, reset_at=now + resets_in_seconds)
        self._last_request_at[entity] = now
