from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum

from features.temporal_window import shrinkage_blend


class RefereeWindowStrategy(str, Enum):
    """Dos configuraciones ejecutables para el modelo de tarjetas, decision
    pendiente de Fase 5 (backtest) -- ver reports/09_cobertura_arbitro_por_temporada.md.

    HARD_CUTOFF: entrena solo con partidos desde REFEREE_CUTOFF_YEAR (2016,
    justificado por datos en la Fase 3). Descarta 16 años de historico.

    FULL_HISTORY_SHRINKAGE: entrena con TODO el historico disponible. Cuando
    el arbitro es desconocido, la feature colapsa COMPLETAMENTE a la media
    de la liga -- exactamente el comportamiento del shrinkage bayesiano ya
    planeado para arbitros con poca muestra, solo que llevado al extremo
    (muestra 0). Usa 16 años mas de datos a costa de una feature mas ruidosa
    para esos partidos viejos.
    """

    HARD_CUTOFF = "hard_cutoff"
    FULL_HISTORY_SHRINKAGE = "full_history_shrinkage"


# PROVISORIO -- pendiente de calibracion real por validacion en Fase 4/5
# (PROMPT~1.MD: "xi ajustado por validacion, no fijado a ojo"). Se usa
# entretanto una vida media de 2 anios para que la nocion de "muestra util"
# de un arbitro no trate un partido de 2004 igual que uno de 2024 -- los
# criterios de arbitraje cambiaron demasiado en el medio (ver reports/09_...,
# item 2 del pedido del usuario).
#
# IMPORTANTE (anotado en Fase 3, NO implementado todavia): este `xi` es
# especifico del arbitro (`xi_referee`) y es un parametro DISTINTO del `xi`
# de forma de equipo que usara el Dixon-Coles (`xi_team`, Fase 4) -- nunca
# deben compartir el mismo valor ni la misma constante. La forma de un
# equipo se evapora en semanas; el criterio disciplinario de un arbitro es
# bastante mas estable en el tiempo, asi que es probable que la vida media
# optima de `xi_referee` termine siendo MAYOR que la de `xi_team`. Cuando
# se construya el modulo de Dixon-Coles en Fase 4, su config debe declarar
# su propio `xi_team_half_life_days` independiente de esta constante -- no
# reusar `DEFAULT_REFEREE_HALF_LIFE_DAYS` "porque ya existe". Ambos se
# calibran empiricamente por separado en Fase 4/5.
DEFAULT_REFEREE_HALF_LIFE_DAYS = 730.0


def decay_weight(days_since_match: float, half_life_days: float = DEFAULT_REFEREE_HALF_LIFE_DAYS) -> float:
    """Peso `exp(-xi * dias)` con `xi = ln(2) / half_life_days` -- mismo
    mecanismo de decaimiento temporal que el Dixon-Coles (no la misma
    calibracion todavia, ver nota de `DEFAULT_REFEREE_HALF_LIFE_DAYS`)."""
    xi = math.log(2) / half_life_days
    return math.exp(-xi * days_since_match)


def effective_sample_size(
    days_since_match_list: list[float], half_life_days: float = DEFAULT_REFEREE_HALF_LIFE_DAYS
) -> float:
    """Tamaño de muestra EFECTIVO de un arbitro (suma de pesos por
    recencia), no el conteo bruto de partidos. Un arbitro con 100 partidos
    todos de hace 10 años tiene un N efectivo mucho menor que uno con 20
    partidos todos del ultimo año."""
    return sum(decay_weight(d, half_life_days) for d in days_since_match_list)


def weighted_mean(
    values: list[float],
    days_since_match_list: list[float],
    half_life_days: float = DEFAULT_REFEREE_HALF_LIFE_DAYS,
) -> float | None:
    """Media ponderada por recencia. None si la muestra esta vacia (peso
    total 0) -- nunca divide por cero."""
    weights = [decay_weight(d, half_life_days) for d in days_since_match_list]
    total_weight = sum(weights)
    if total_weight <= 0:
        return None
    return sum(v * w for v, w in zip(values, weights)) / total_weight


@dataclass(frozen=True)
class RefereeFeatureConfig:
    strategy: RefereeWindowStrategy
    cutoff_year: int = 2016  # solo aplica con HARD_CUTOFF, ver reports/09_...
    min_sample: float = 15.0  # N EFECTIVO (ponderado) antes de confiar en la media propia del arbitro
    # Nombre deliberadamente especifico (no "decay_half_life_days" generico):
    # el Dixon-Coles de Fase 4 va a necesitar su PROPIO `xi_team_half_life_days`
    # en su propia config, independiente de este. No compartir la constante.
    xi_referee_half_life_days: float = DEFAULT_REFEREE_HALF_LIFE_DAYS


def include_fixture(strategy: RefereeWindowStrategy, fixture_year: int, cutoff_year: int) -> bool:
    """Decide si un partido entra al set de entrenamiento del modelo de
    tarjetas segun la estrategia de ventana de arbitro configurada."""
    if strategy == RefereeWindowStrategy.HARD_CUTOFF:
        return fixture_year >= cutoff_year
    return True


def referee_card_rate_feature(
    referee_id: int | None,
    referee_effective_sample: float,
    referee_mean_cards: float | None,
    league_mean_cards: float,
    min_sample: float,
) -> float:
    """Tasa de tarjetas esperada del arbitro, con shrinkage bayesiano hacia
    la media de la liga (peso = referee_effective_sample / (referee_effective_sample + min_sample)).

    `referee_effective_sample` es el N EFECTIVO ponderado por recencia
    (`effective_sample_size()`), NO un conteo bruto de partidos -- un
    arbitro con 15 partidos repartidos en 20 años no es la misma muestra
    "util" que uno con 15 partidos del ultimo año.

    Rama "arbitro desconocido" explicita y siempre valida: si `referee_id`
    es None, o no hay muestra/media propia, colapsa COMPLETAMENTE a la
    media de la liga -- nunca lanza, nunca devuelve None/NaN. Esto es
    obligatorio porque en produccion muchos partidos futuros todavia no
    tienen arbitro asignado al momento de predecir.

    Delega en `features.temporal_window.shrinkage_blend` (el mismo
    mecanismo bayesiano lo usa ahora Forma para el arranque en frio de
    equipos) -- esta funcion queda como la envoltura especifica de
    arbitros, con su nombre y docstring de dominio.
    """
    if referee_id is None:
        return league_mean_cards
    return shrinkage_blend(referee_effective_sample, referee_mean_cards, league_mean_cards, min_sample)
