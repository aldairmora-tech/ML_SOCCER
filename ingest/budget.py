from __future__ import annotations

from datetime import datetime, timezone


class BudgetExceededError(RuntimeError):
    pass


class BudgetGuard:
    """Corta la ingesta si se pasa el limite de llamadas configurado para la
    corrida, o si queda menos del margen de seguridad para el fin del trial.

    Es deliberadamente independiente del RateLimiter: el RateLimiter evita
    429s por entidad; esto evita que un bug en el script (loop infinito,
    lista de temporadas mal calculada) se coma horas del trial sin que nadie
    se de cuenta hasta que sea tarde.
    """

    def __init__(
        self,
        max_calls: int,
        trial_ends_at: datetime,
        safety_margin_minutes: int = 30,
        clock=None,
    ):
        self.max_calls = max_calls
        self.trial_ends_at = trial_ends_at
        self.safety_margin_minutes = safety_margin_minutes
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._calls_made = 0

    @property
    def calls_made(self) -> int:
        return self._calls_made

    def check_calls(self) -> None:
        if self._calls_made >= self.max_calls:
            raise BudgetExceededError(
                f"Se alcanzo el limite de {self.max_calls} llamadas configurado para esta corrida."
            )

    def record_call(self) -> None:
        self._calls_made += 1

    def check_time(self) -> None:
        now = self._clock()
        remaining_minutes = (self.trial_ends_at - now).total_seconds() / 60
        if remaining_minutes <= self.safety_margin_minutes:
            raise BudgetExceededError(
                f"Quedan {remaining_minutes:.0f} minutos para el fin del trial "
                f"({self.trial_ends_at.isoformat()}) -- por debajo del margen de "
                f"seguridad de {self.safety_margin_minutes} minutos."
            )
