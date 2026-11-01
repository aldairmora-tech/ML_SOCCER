"""Feature de tasa de tarjetas del arbitro (mercado de tarjetas), calculada
EXPANDING-WINDOW en orden cronologico: la feature del partido en fecha T
usa SOLO partidos con `starting_at < T` (estrictamente anterior -- dos
partidos con el mismo timestamp NO se ven entre si). Ver
tests/test_no_leakage.py para la garantia anti-fuga de esta familia.

Compone los primitivos puros de `features/referee.py` (ya testeados en
tests/test_referee_feature.py) sobre las filas de
`features/cards_target.py` (el target de tarjetas ya aprobado, N=80,364).

El historial (arbitro, liga, global) usa `features/temporal_window.py` --
la UNICA utilidad de ventana temporal del proyecto, para que la garantia
anti-fuga viva en un solo sitio en vez de reimplementarse por familia.

`league_mean_cards_prior` usa el MISMO decaimiento exponencial que la tasa
del arbitro (`xi_referee_half_life_days`), no un promedio plano. Motivo
(Correccion 1 del usuario, Fase 3): el shrinkage encoge la tasa del arbitro
hacia la media de liga; si esa media es un promedio plano de 26 años de
historia y las tarjetas por partido subieron con los años, la media queda
sistematicamente por debajo del nivel actual, y TODO arbitro recibe un tiron
hacia abajo -- mas fuerte cuanto menor su muestra, que es justo donde el
shrinkage manda mas.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from features.cards_target import CardsTargetRow
from features.referee import RefereeFeatureConfig, referee_card_rate_feature
from features.temporal_window import TemporalHistory


@dataclass(frozen=True)
class RefereeCardRateFeatureRow:
    fixture_id: int
    league_id: int
    starting_at: datetime
    referee_canonical_id: int | None
    league_mean_cards_prior: float
    referee_effective_sample: float
    referee_card_rate: float


def build_referee_card_rate_features(
    target_rows: list[CardsTargetRow],
    config: RefereeFeatureConfig,
) -> list[RefereeCardRateFeatureRow]:
    ordered = sorted(target_rows, key=lambda r: (r.starting_at, r.fixture_id))

    def new_history() -> TemporalHistory:
        return TemporalHistory(half_life_days=config.xi_referee_half_life_days)

    referee_histories: dict[int, TemporalHistory] = {}
    league_histories: dict[int, TemporalHistory] = {}
    global_history = new_history()

    output: list[RefereeCardRateFeatureRow] = []
    i = 0
    n = len(ordered)
    while i < n:
        # Partidos con el MISMO starting_at se procesan como un bloque: ninguno
        # ve al otro (ninguno es estrictamente anterior), y todos se agregan al
        # historial recien despues de calcular el feature del bloque completo.
        j = i
        while j < n and ordered[j].starting_at == ordered[i].starting_at:
            j += 1
        batch = ordered[i:j]

        for row in batch:
            league_snapshot = league_histories.setdefault(row.league_id, new_history()).query_as_of(row.starting_at)
            league_mean_prior = league_snapshot.ewma_mean
            if league_mean_prior is None:
                league_mean_prior = global_history.query_as_of(row.starting_at).ewma_mean
            if league_mean_prior is None:
                league_mean_prior = 0.0  # cold start absoluto: sin ningun dato previo en todo el dataset

            if row.referee_canonical_id is not None:
                ref_snapshot = referee_histories.setdefault(row.referee_canonical_id, new_history()).query_as_of(row.starting_at)
                eff_sample = ref_snapshot.effective_sample_size
                ref_mean = ref_snapshot.ewma_mean
            else:
                eff_sample = 0.0
                ref_mean = None

            rate = referee_card_rate_feature(
                referee_id=row.referee_canonical_id,
                referee_effective_sample=eff_sample,
                referee_mean_cards=ref_mean,
                league_mean_cards=league_mean_prior,
                min_sample=config.min_sample,
            )

            output.append(
                RefereeCardRateFeatureRow(
                    fixture_id=row.fixture_id,
                    league_id=row.league_id,
                    starting_at=row.starting_at,
                    referee_canonical_id=row.referee_canonical_id,
                    league_mean_cards_prior=league_mean_prior,
                    referee_effective_sample=eff_sample,
                    referee_card_rate=rate,
                )
            )

        for row in batch:
            if row.referee_canonical_id is not None:
                referee_histories[row.referee_canonical_id].add(row.starting_at, float(row.cards_total))
            league_histories[row.league_id].add(row.starting_at, float(row.cards_total))
            global_history.add(row.starting_at, float(row.cards_total))

        i = j

    return output
