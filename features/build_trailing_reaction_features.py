"""Rasgo historico: cuanto produce un equipo (ej. corners) en partidos
PASADOS donde estuvo perdiendo en algun momento, vs. partidos donde nunca
estuvo perdiendo. Es un feature PRE-partido (no en vivo): no sabemos si
ESTE partido lo va a ir perdiendo, pero si sabemos, por su historial, si
este equipo tiende a "buscarla mas" (mas corners/tarjetas) cuando va atras
en el marcador. El booster combina esto con señales que SI predicen quien
va a ir perdiendo (elo_diff, posicion en tabla) para aprender la
interaccion.

La tabla `events` tiene el minuto exacto de cada gol (type_id 14=GOAL,
15=OWNGOAL, 16=PENALTY) pero NO tiene corners/tarjetas con minuto -- por
eso esto se limita a reconstruir CUANDO el equipo estuvo abajo en el
marcador (desde goles), nunca "cuantos corners saco mientras iba perdiendo
EN VIVO" (ese dato no existe en la base).

Convencion de `participant_id` en eventos de gol verificada empiricamente
contra el marcador real (fixture 19439458, liga 564): el gol SIEMPRE
incrementa el marcador del equipo en `participant_id`, incluso en OWNGOAL
-- SportMonks ya atribuye el autogol al equipo BENEFICIADO, no al que lo
comete. No hace falta invertir el signo para OWNGOAL.

Mismo patron anti-fuga que el resto de Forma: historial expanding-window
por equipo, query ANTES de add, shrinkage hacia el promedio propio del
equipo (fallback a liga si el equipo es nuevo).
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime

from features.temporal_window import TemporalHistory, shrinkage_blend

GOAL_EVENT_TYPE_IDS = (14, 15, 16)


def compute_trailed_at_some_point(conn, league_id: int) -> dict[tuple[int, int], bool]:
    """Para cada (fixture_id, team_id) de la liga: True si ese equipo
    estuvo abajo en el marcador en ALGUN momento del partido (reconstruido
    desde el minuto de los goles), False si nunca estuvo abajo (incluye
    partidos sin goles o sin eventos con minuto -- sin evidencia de haber
    ido perdiendo, tratado como "nunca perdio", no como dato faltante)."""
    rows = conn.execute(
        """
        SELECT e.fixture_id, e.minute, e.participant_id, f.home_team_id, f.away_team_id
        FROM events e
        JOIN fixtures f ON f.fixture_id = e.fixture_id
        WHERE f.league_id = ? AND e.type_id IN (14, 15, 16) AND e.minute IS NOT NULL
        ORDER BY e.fixture_id, e.minute, e.event_id  -- dos goles en el mismo minuto: sin desempate, cambia quien iba perdiendo
        """,
        [league_id],
    ).fetchall()

    goals_by_fixture: dict[int, list[tuple[int, int]]] = defaultdict(list)
    teams_by_fixture: dict[int, tuple[int, int]] = {}
    for fixture_id, minute, participant_id, home_id, away_id in rows:
        goals_by_fixture[fixture_id].append((minute, participant_id))
        teams_by_fixture[fixture_id] = (home_id, away_id)

    result: dict[tuple[int, int], bool] = {}
    for fixture_id, (home_id, away_id) in teams_by_fixture.items():
        goals_sorted = sorted(goals_by_fixture[fixture_id], key=lambda g: g[0])
        home_score = 0
        away_score = 0
        home_trailed = False
        away_trailed = False
        for _minute, participant_id in goals_sorted:
            if participant_id == home_id:
                home_score += 1
            elif participant_id == away_id:
                away_score += 1
            else:
                continue
            if home_score < away_score:
                home_trailed = True
            if away_score < home_score:
                away_trailed = True
        result[(fixture_id, home_id)] = home_trailed
        result[(fixture_id, away_id)] = away_trailed
    return result


@dataclass(frozen=True)
class TrailingInputRow:
    fixture_id: int
    league_id: int
    starting_at: datetime
    team_id: int
    value: float  # la estadistica a condicionar (ej. corners propios del partido)
    trailed_at_some_point: bool


@dataclass(frozen=True)
class TrailingReactionConfig:
    half_life_days: float = 365.0
    min_sample: float = 10.0


@dataclass(frozen=True)
class TrailingReactionFeatureRow:
    fixture_id: int
    team_id: int
    trailing_value_rate: float
    trailing_effective_sample: float
    leading_value_rate: float
    leading_effective_sample: float


def build_trailing_reaction_features(
    rows: list[TrailingInputRow],
    config: TrailingReactionConfig | None = None,
) -> list[TrailingReactionFeatureRow]:
    config = config or TrailingReactionConfig()
    ordered = sorted(rows, key=lambda r: (r.starting_at, r.fixture_id))

    def new_history() -> TemporalHistory:
        return TemporalHistory(half_life_days=config.half_life_days)

    trailed_hist: dict[int, TemporalHistory] = {}
    leading_hist: dict[int, TemporalHistory] = {}
    overall_hist: dict[int, TemporalHistory] = {}
    league_hist: dict[int, TemporalHistory] = {}

    output: list[TrailingReactionFeatureRow] = []
    i = 0
    n = len(ordered)
    while i < n:
        j = i
        while j < n and ordered[j].starting_at == ordered[i].starting_at:
            j += 1
        batch = ordered[i:j]

        for row in batch:
            league_snap = league_hist.setdefault(row.league_id, new_history()).query_as_of(row.starting_at)
            league_prior = league_snap.ewma_mean if league_snap.ewma_mean is not None else row.value

            overall_snap = overall_hist.setdefault(row.team_id, new_history()).query_as_of(row.starting_at)
            own_prior = overall_snap.ewma_mean if overall_snap.ewma_mean is not None else league_prior

            t_snap = trailed_hist.setdefault(row.team_id, new_history()).query_as_of(row.starting_at)
            l_snap = leading_hist.setdefault(row.team_id, new_history()).query_as_of(row.starting_at)

            trailing_rate = shrinkage_blend(t_snap.effective_sample_size, t_snap.ewma_mean, own_prior, config.min_sample)
            leading_rate = shrinkage_blend(l_snap.effective_sample_size, l_snap.ewma_mean, own_prior, config.min_sample)

            output.append(
                TrailingReactionFeatureRow(
                    fixture_id=row.fixture_id,
                    team_id=row.team_id,
                    trailing_value_rate=trailing_rate,
                    trailing_effective_sample=t_snap.effective_sample_size,
                    leading_value_rate=leading_rate,
                    leading_effective_sample=l_snap.effective_sample_size,
                )
            )

        for row in batch:
            league_hist[row.league_id].add(row.starting_at, row.value)
            overall_hist[row.team_id].add(row.starting_at, row.value)
            if row.trailed_at_some_point:
                trailed_hist[row.team_id].add(row.starting_at, row.value)
            else:
                leading_hist[row.team_id].add(row.starting_at, row.value)

        i = j

    return output
