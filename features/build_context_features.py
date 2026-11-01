"""Motor de Contexto (PROMPT~1.MD): descanso, congestion de calendario,
procedencia de competicion continental/copa, mes/fin-de-semana, y posicion
en tabla al momento del partido. Todo expanding-window en orden
cronologico estricto -- ver tests/test_no_leakage.py.

No usa `TemporalHistory` (esa utilidad agrega VALORES con decaimiento
exponencial + ventanas por conteo; Contexto necesita otro tipo de estado:
"cuando fue el ultimo partido", "cuantos partidos en una ventana de TIEMPO
fijo (no de conteo)", y una tabla de posiciones acumulada) -- son
estructuras de estado distintas, no una reimplementacion de la misma
garantia anti-fuga. La garantia se sostiene igual: todo estado se consulta
ANTES de agregarse (mismo patron "query luego add", mismo bloqueo por
timestamp igual entre partidos simultaneos).

No hay dato de jornada/ronda en el esquema actual (`fixtures` no tiene
`round_id`) -- se deja fuera de esta familia, documentado como hueco, no
como omision silenciosa.

DESCANSO -- CAP Y `suspicious_gap` (hallazgo real, Fase 3): la media cruda
de `rest_days` daba 16.79 dias contra un esperado de ~6-8 (mediana real:
6, p25=4, p75=8 -- la mayoria de la distribucion es normal). La cola
(p99=236, max=8365 dias) esta contaminada por huecos que NO son descanso
real: competiciones que un equipo SI jugo pero que no estan en las 34
ligas de la base (copas domesticas de cualquier pais, competiciones
continentales fuera de Europa -- Libertadores/Sudamericana, AFC Champions
League). Confirmado con la base real: 4.46% de los huecos superan 30
dias, y de esos, 23.2% ocurren DENTRO de la misma temporada (no
explicables por el parón de verano), concentrados en paises sin
competicion continental cubierta pero tambien presentes en ligas europeas
(copas domesticas de cualquier pais).

Por eso `rest_days` se expone CAPEADO (nunca el valor crudo -- una feature
de fatiga corrupta es peor que no tenerla), con un cap mas generoso en la
transicion de temporada (`SEASON_GAP_CAP_DAYS`, cubre un parón de verano
largo real) que a mitad de temporada (`MID_SEASON_GAP_CAP_DAYS`, un hueco
asi de grande a mitad de temporada casi seguro es un partido no
capturado, no descanso real). `suspicious_gap` marca cuando el valor CRUDO
superaba el cap aplicable, e `is_first_match_of_season` distingue el
arranque de temporada (incluido el primer partido absoluto de un equipo)
del resto -- para que el modelo pueda descontar estas filas en vez de
creerse un numero de descanso que no es tal.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta


@dataclass(frozen=True)
class ContextMatchRow:
    fixture_id: int
    league_id: int
    season_id: int | None
    starting_at: datetime
    home_team_id: int
    away_team_id: int
    home_goals: int
    away_goals: int
    is_cup_competition: bool


@dataclass(frozen=True)
class ContextFeatureRow:
    fixture_id: int
    league_id: int
    starting_at: datetime
    team_id: int
    is_home: bool
    rest_days: int | None  # CAPEADO -- ver docstring del modulo
    is_first_match_of_season: bool
    suspicious_gap: bool
    matches_last_14_days: int
    came_from_cup_match: bool
    month: int
    is_weekend: bool
    league_points_before: int
    league_position_before: int
    league_goal_diff_before: int


CONGESTION_WINDOW_DAYS = 14
MID_SEASON_GAP_CAP_DAYS = 45
SEASON_GAP_CAP_DAYS = 120


def _points_for(goals_for: int, goals_against: int) -> int:
    if goals_for > goals_against:
        return 3
    if goals_for == goals_against:
        return 1
    return 0


def build_context_features(rows: list[ContextMatchRow]) -> list[ContextFeatureRow]:
    ordered = sorted(rows, key=lambda r: (r.starting_at, r.fixture_id))

    last_match_date: dict[int, datetime] = {}
    last_match_season: dict[int, int | None] = {}  # team_id -> season_id del ultimo partido
    last_match_was_cup: dict[int, bool] = {}
    recent_match_dates: dict[int, deque[datetime]] = {}
    # tabla de posiciones, indexada por liga-temporada para no escanear
    # todo el historico en cada consulta: (league_id, season_id) ->
    # {team_id: [puntos, diferencia_de_gol, goles_a_favor]}
    standings: dict[tuple[int, int], dict[int, list[int]]] = {}

    output: list[ContextFeatureRow] = []
    i = 0
    n = len(ordered)
    while i < n:
        j = i
        while j < n and ordered[j].starting_at == ordered[i].starting_at:
            j += 1
        batch = ordered[i:j]

        for row in batch:
            season_key = (row.league_id, row.season_id)
            # posiciones de la liga-temporada ANTES de este partido -- indexado
            # por season_key para no escanear el historico completo (O(equipos
            # de esa liga-temporada), no O(todas las liga-temporadas vistas)).
            season_standings = standings.get(season_key, {})
            ranking = sorted(season_standings.items(), key=lambda kv: (-kv[1][0], -kv[1][1], -kv[1][2]))
            position_by_team = {team_id: idx + 1 for idx, (team_id, _stats) in enumerate(ranking)}

            cutoff = row.starting_at - timedelta(days=CONGESTION_WINDOW_DAYS)
            for team_id, is_home in ((row.home_team_id, True), (row.away_team_id, False)):
                last_date = last_match_date.get(team_id)
                if last_date is None:
                    rest_days = None
                    is_first_match_of_season = True
                    suspicious_gap = False
                else:
                    raw_rest_days = (row.starting_at - last_date).days
                    season_changed = last_match_season.get(team_id) != row.season_id
                    # una transicion de temporada real es un cambio de season_id
                    # ADEMAS de un hueco grande -- alternar liga domestica y
                    # copa/continental tambien cambia season_id pero con un
                    # hueco chico, y eso debe seguir tratandose como descanso
                    # normal, no como "arranque de temporada".
                    looks_like_season_transition = season_changed and raw_rest_days > MID_SEASON_GAP_CAP_DAYS
                    is_first_match_of_season = looks_like_season_transition
                    applicable_cap = SEASON_GAP_CAP_DAYS if looks_like_season_transition else MID_SEASON_GAP_CAP_DAYS
                    suspicious_gap = raw_rest_days > applicable_cap
                    rest_days = min(raw_rest_days, applicable_cap)

                recent = recent_match_dates.setdefault(team_id, deque())
                while recent and recent[0] < cutoff:
                    recent.popleft()
                matches_last_14_days = len(recent)

                came_from_cup = last_match_was_cup.get(team_id, False)

                stats = season_standings.get(team_id, [0, 0, 0])

                output.append(
                    ContextFeatureRow(
                        fixture_id=row.fixture_id,
                        league_id=row.league_id,
                        starting_at=row.starting_at,
                        team_id=team_id,
                        is_home=is_home,
                        rest_days=rest_days,
                        is_first_match_of_season=is_first_match_of_season,
                        suspicious_gap=suspicious_gap,
                        matches_last_14_days=matches_last_14_days,
                        came_from_cup_match=came_from_cup,
                        month=row.starting_at.month,
                        is_weekend=row.starting_at.weekday() >= 5,
                        league_points_before=stats[0],
                        league_position_before=position_by_team.get(team_id, len(ranking) + 1),
                        league_goal_diff_before=stats[1],
                    )
                )

        for row in batch:
            home_points = _points_for(row.home_goals, row.away_goals)
            away_points = _points_for(row.away_goals, row.home_goals)
            for team_id, is_home, gf, ga, pts in (
                (row.home_team_id, True, row.home_goals, row.away_goals, home_points),
                (row.away_team_id, False, row.away_goals, row.home_goals, away_points),
            ):
                last_match_date[team_id] = row.starting_at
                last_match_season[team_id] = row.season_id
                last_match_was_cup[team_id] = row.is_cup_competition
                recent_match_dates.setdefault(team_id, deque()).append(row.starting_at)

                season_stats = standings.setdefault((row.league_id, row.season_id), {})
                stats = season_stats.setdefault(team_id, [0, 0, 0])
                stats[0] += pts
                stats[1] += gf - ga
                stats[2] += gf

        i = j

    return output
