"""H2H (PROMPT~1.MD): historico especifico entre los DOS equipos de un
partido -- no equipo vs liga -- con decaimiento temporal, sobre
`features/temporal_window.py` (la utilidad compartida). "Sin sobrepesarlo"
(instruccion explicita del usuario): la muestra tipica de h2h es chica
(2-4 encuentros/año entre el mismo par), asi que `min_sample` se fija
deliberadamente ALTO respecto a esa muestra tipica, para que el shrinkage
hacia el nivel general de la liga domine salvo que exista una historia h2h
sustancial. `half_life_days` tambien es mucho mas largo que el de Forma
(los encuentros son raros -- hay que recordar mas tiempo para tener algo
de muestra).

Alcance de esta primera instancia: GOLES. El mismo patron es extensible a
otras estadisticas (córners, tarjetas) cambiando el insumo -- no se
construyen todas ahora para no repetir la misma estructura sin necesidad
inmediata.

La pool es por PAR ORDENADO de equipos `(team_id, opponent_id)` -- el gol
que el equipo A le mete a B es un dato distinto (aunque relacionado) del
que B le mete a A, igual que Forma separa "a favor" de "en contra". No es
por liga (a diferencia de Forma) porque dos equipos que se cruzan en una
liga domestica y luego en una copa siguen siendo el MISMO cruce h2h
relevante -- fragmentarlo por liga tiraria la (ya escasa) muestra.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from features.temporal_window import TemporalHistory, shrinkage_blend


@dataclass(frozen=True)
class H2HConfig:
    """PROVISORIO -- pendiente de calibracion empirica en Fase 4/5, mismo
    principio que el resto de las familias. `half_life_days` es mucho mas
    largo que Forma (60 dias) porque los encuentros h2h son raros -- una
    vida media corta olvidaria el unico cruce del año anterior. `min_sample`
    deliberadamente alto: con 2-4 encuentros tipicos por año entre un
    mismo par, un `min_sample` bajo dejaria que 1-2 resultados outlier
    dominen la estimacion -- exactamente lo que "sin sobrepesarlo" pide
    evitar.
    """

    half_life_days: float = 1460.0  # ~4 años
    min_sample: float = 8.0
    rolling_windows: tuple[int, ...] = (3, 5)


@dataclass(frozen=True)
class H2HMatchRow:
    fixture_id: int
    league_id: int
    starting_at: datetime
    home_team_id: int
    away_team_id: int
    home_goals: int
    away_goals: int


@dataclass(frozen=True)
class H2HFeatureRow:
    fixture_id: int
    league_id: int
    starting_at: datetime
    team_id: int
    opponent_team_id: int
    is_home: bool
    h2h_goals_for_rate: float  # con shrinkage bayesiano hacia el nivel general de la liga
    h2h_effective_sample: float
    h2h_rolling: dict[int, float | None]


def build_h2h_features(rows: list[H2HMatchRow], config: H2HConfig) -> list[H2HFeatureRow]:
    ordered = sorted(rows, key=lambda r: (r.starting_at, r.fixture_id))

    def new_history() -> TemporalHistory:
        return TemporalHistory(half_life_days=config.half_life_days, rolling_windows=list(config.rolling_windows))

    pair_histories: dict[tuple[int, int], TemporalHistory] = {}
    league_level: dict[int, TemporalHistory] = {}

    output: list[H2HFeatureRow] = []
    i = 0
    n = len(ordered)
    while i < n:
        j = i
        while j < n and ordered[j].starting_at == ordered[i].starting_at:
            j += 1
        batch = ordered[i:j]

        for row in batch:
            league_snap = league_level.setdefault(row.league_id, new_history()).query_as_of(row.starting_at)
            league_prior = league_snap.ewma_mean if league_snap.ewma_mean is not None else 0.0

            for team_id, opponent_id, is_home in (
                (row.home_team_id, row.away_team_id, True),
                (row.away_team_id, row.home_team_id, False),
            ):
                pair_key = (team_id, opponent_id)
                pair_snap = pair_histories.setdefault(pair_key, new_history()).query_as_of(row.starting_at)

                rate = shrinkage_blend(pair_snap.effective_sample_size, pair_snap.ewma_mean, league_prior, config.min_sample)

                output.append(
                    H2HFeatureRow(
                        fixture_id=row.fixture_id,
                        league_id=row.league_id,
                        starting_at=row.starting_at,
                        team_id=team_id,
                        opponent_team_id=opponent_id,
                        is_home=is_home,
                        h2h_goals_for_rate=rate,
                        h2h_effective_sample=pair_snap.effective_sample_size,
                        h2h_rolling=pair_snap.rolling_means,
                    )
                )

        for row in batch:
            league_level[row.league_id].add(row.starting_at, float(row.home_goals + row.away_goals) / 2.0)
            pair_histories.setdefault((row.home_team_id, row.away_team_id), new_history()).add(row.starting_at, float(row.home_goals))
            pair_histories.setdefault((row.away_team_id, row.home_team_id), new_history()).add(row.starting_at, float(row.away_goals))

        i = j

    return output
