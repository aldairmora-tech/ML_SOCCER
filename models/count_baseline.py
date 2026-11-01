"""Baseline honesto para mercados de conteo (corners/tarjetas, Fase 4 paso
3): tasa media de liga, walk-forward -- mismo patron que `LeagueBaseRate`
en `models/baselines.py` para goles, adaptado a una sola serie de conteo
por fila (una fila por equipo-partido, no home/away separados en la misma
fila).
"""

from __future__ import annotations

from dataclasses import dataclass

from models.count_model import CountFeatureRow


@dataclass(frozen=True)
class LeagueMeanCountConfig:
    min_fixtures: int = 20
    global_prior: float = 5.0


class LeagueMeanCount:
    def __init__(self, config: LeagueMeanCountConfig | None = None):
        self.config = config or LeagueMeanCountConfig()
        self._sum: dict[int, float] = {}
        self._n: dict[int, int] = {}
        self._global_sum = 0.0
        self._global_n = 0

    def update(self, league_id: int, value: float) -> None:
        self._sum[league_id] = self._sum.get(league_id, 0.0) + value
        self._n[league_id] = self._n.get(league_id, 0) + 1
        self._global_sum += value
        self._global_n += 1

    def predict(self, league_id: int) -> float:
        n = self._n.get(league_id, 0)
        if n >= self.config.min_fixtures:
            return self._sum[league_id] / n
        if self._global_n > 0:
            return self._global_sum / self._global_n
        return self.config.global_prior


def build_league_mean_count_predictions(
    rows: list[CountFeatureRow],
    config: LeagueMeanCountConfig | None = None,
) -> dict[tuple[int, int], float]:
    """Predice cada fila (fixture_id, team_id) con la media de liga
    walk-forward: SOLO usa filas de fecha estrictamente anterior. Mismo
    patron cronologico que `build_league_base_predictions`."""
    ordered = sorted(rows, key=lambda r: (r.starting_at, r.fixture_id, r.team_id))
    lm = LeagueMeanCount(config)
    output: dict[tuple[int, int], float] = {}
    i = 0
    n = len(ordered)
    while i < n:
        j = i
        while j < n and ordered[j].starting_at == ordered[i].starting_at:
            j += 1
        batch = ordered[i:j]
        for row in batch:
            output[(row.fixture_id, row.team_id)] = lm.predict(row.league_id)
        for row in batch:
            lm.update(row.league_id, float(row.value))
        i = j
    return output
