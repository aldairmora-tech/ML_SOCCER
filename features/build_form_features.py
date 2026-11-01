"""Motor GENERICO de forma reciente por equipo -- usado por TODAS las
sub-familias de "Forma" (goles, córners, tarjetas, tiros, posesión, faltas;
PROMPT~1.MD). Calculado EXPANDING-WINDOW en orden cronologico estricto
sobre `features/temporal_window.py` (la UNICA utilidad de ventana temporal
del proyecto) -- ver tests/test_no_leakage.py para la garantia anti-fuga.

El motor no sabe de goles/córners/tarjetas: consume `TeamStatMatchRow`
generico. Cada mercado tiene su propio adaptador que extrae los valores
correctos de la base (`features/team_match_stats.py` para
córners/tarjetas/tiros/posesión/faltas; goles usa
`features/goals_target.py` directamente vía `goals_target_to_stat_rows`).

Tres decisiones de diseño (acordadas explicitamente con el usuario):

(a) LOCALIA COMO DESPLAZAMIENTO ADITIVO, no dos historiales separados. Los
    ultimos 3 partidos EN CASA de un equipo abarcan 2-3 meses -- para
    cuando se junta esa muestra, "reciente" ya no lo es. El valor de la
    estadistica a favor/en contra se acumula en UN SOLO historial
    combinado (local + visitante) por equipo, y la ventaja de localia se
    mide aparte, a nivel de LIGA (EWMA de home_value - away_value), como
    `league_home_advantage` -- un desplazamiento que el consumidor de la
    feature (Dixon-Coles/LightGBM) aplica segun `is_home`, no algo ya
    sumado acá.

(b) CAMBIO DE TEMPORADA como parametro EXPLICITO
    (`season_reset_retain_fraction`), no un accidente del rolling window.
    Al detectar que el `season_id` de un equipo cambia respecto al ultimo
    partido que jugo, se aplica `TemporalHistory.apply_shock()` ANTES de
    calcular el feature de ese partido. Es un parametro POR MERCADO (cada
    `FormConfig` se instancia por separado para cada estadistica) porque el
    cambio de plantilla en el verano afecta al ataque/gol mucho mas que al
    criterio disciplinario o la tendencia de córners de un equipo -- no
    hay razon para asumir el mismo valor optimo en los seis mercados.

(c) ARRANQUE EN FRIO con fallback a la media de LIGA (via
    `shrinkage_blend`, el mismo mecanismo de `features/referee.py`) +
    feature de confianza (`value_for_effective_sample`) desde el primer
    partido, no parcheado despues. La pool de historial es POR EQUIPO
    (`team_id`), no por `(league_id, team_id)` -- misma decision que Elo
    tras la correccion del usuario: un equipo recien ascendido SI hereda
    su historial de la division anterior (documentado, no es un bug; ver
    tests/test_no_leakage.py, "promoted_team_cold_start_in_this_league_but_warm_in_another_division").

POLITICA DE HUECOS (decidida explicitamente, no un accidente del bucle):
`TeamStatMatchRow.home_value`/`away_value` son `None` cuando no hay
observacion valida para ese lado en ese partido (liga sin cobertura esa
temporada, dato realmente ausente). Un valor `None` NO se agrega al
historial (nunca se cuenta como cero) -- "ultimos N partidos" significa
"ultimos N partidos CON DATO VALIDO", no "ultimos N partidos jugados". Para
que el modelo pueda distinguir "forma reciente real" de "forma con huecos
grandes", cada ventana rolling expone tambien `value_for_rolling_span_days`
(cuantos dias de calendario cubren esos N partidos con dato -- si es mucho
mas que lo esperable para N partidos, la ventana esta "estirada" por huecos).

AJUSTE POR FUERZA DEL RIVAL (dos señales, no una sola adjustada a mano --
se deja que el boosting aprenda la interaccion en vez de imponer una
formula de ajuste):
- `opponent_elo_prior`: el Elo del RIVAL de este partido especifico
  (`features/build_elo_features.py`).
- `mean_opponent_elo_window` / `mean_opponent_elo_ewma`: el Elo PROMEDIO de
  los rivales enfrentados EN los partidos de la ventana reciente -- una
  media de "2.1 goles en los ultimos 5 partidos" significa cosas opuestas
  segun contra quien fueron esos 5. Se calcula con el mismo `TemporalHistory`
  por equipo, alimentado con el Elo que tenia CADA rival en el momento de
  cada partido pasado (no el Elo actual de ese rival).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from features.elo import EloConfig
from features.goals_target import GoalsTargetRow
from features.temporal_window import TemporalHistory, shrinkage_blend

DEFAULT_INITIAL_ELO = EloConfig().initial_rating


@dataclass(frozen=True)
class TeamStatMatchRow:
    """Entrada generica: el valor de UNA estadistica en UN partido, para
    ambos equipos. `home_value`/`away_value` son `None` cuando no hay
    observacion valida para ese lado (gap real -- se excluye del
    historial, nunca se cuenta como cero)."""

    fixture_id: int
    league_id: int
    season_id: int | None
    starting_at: datetime
    home_team_id: int
    away_team_id: int
    home_value: float | None
    away_value: float | None


def goals_target_to_stat_rows(rows: list[GoalsTargetRow]) -> list[TeamStatMatchRow]:
    """Adaptador: el target de goles (siempre explicit, sin huecos) como
    entrada generica del motor de Forma."""
    return [
        TeamStatMatchRow(
            fixture_id=r.fixture_id,
            league_id=r.league_id,
            season_id=r.season_id,
            starting_at=r.starting_at,
            home_team_id=r.home_team_id,
            away_team_id=r.away_team_id,
            home_value=float(r.home_goals),
            away_value=float(r.away_goals),
        )
        for r in rows
    ]


@dataclass(frozen=True)
class FormConfig:
    """`half_life_days`, `rolling_windows`, `min_sample` y
    `season_reset_retain_fraction` son PROVISORIOS -- pendientes de
    calibracion empirica en Fase 4/5 (mismo principio que
    `DEFAULT_REFEREE_HALF_LIFE_DAYS` y `EloConfig`).

    INSTANCIAR UNA CONFIG SEPARADA POR MERCADO: no hay razon para asumir
    que el mismo `season_reset_retain_fraction` (o el mismo half-life) es
    optimo para goles que para tarjetas -- el cambio de plantilla en el
    verano afecta al ataque mucho mas que al criterio disciplinario del
    arbitro o la tendencia de córners de un equipo. Cada sub-familia
    (`features/build_*_form_features.py` o el llamador correspondiente)
    define su propia instancia con sus propios valores, calibrados por
    separado en Fase 4/5.

    `absolute_cold_start_prior`: fallback cuando NI el equipo NI la liga
    tienen historial previo (muy al principio del dataset, o una
    liga-temporada entera sin cobertura de la estadistica). `0.0` (default)
    es razonable para CONTEOS (corners, tarjetas, tiros, faltas -- "sin
    dato, asumir poco" es un prior conservador plausible). Para
    estadisticas de PORCENTAJE/SHARE (posesion), `0.0` NO tiene sentido --
    el neutral real es ~50. Bug real encontrado corriendo posesion contra
    la base (Fase 3): 34.2% de las filas caian en este fallback absoluto
    (posesion tiene coverage `explicit` muy desigual entre liga-temporadas
    -- 245 de 732 con 0% de cobertura, otras con >=95%), y con `0.0` como
    prior la media predicha global caia a 35.1 contra una media real de
    49.9 -- pese a que la predicción en las filas CON historial (66% de
    las filas) daba 49.3, practicamente exacta. Instanciar
    `FormConfig(absolute_cold_start_prior=50.0)` para posesion.
    """

    half_life_days: float = 60.0
    rolling_windows: tuple[int, ...] = (3, 5, 10, 20)
    min_sample: float = 5.0  # N efectivo antes de confiar en la forma propia del equipo
    season_reset_retain_fraction: float = 0.5  # cuanto del EWMA se conserva al cruzar de temporada
    absolute_cold_start_prior: float = 0.0  # ver docstring de la clase


@dataclass(frozen=True)
class FormFeatureRow:
    fixture_id: int
    league_id: int
    starting_at: datetime
    team_id: int
    is_home: bool
    value_for_rate: float  # con shrinkage bayesiano hacia la media de liga
    value_for_effective_sample: float
    value_for_rolling: dict[int, float | None]
    value_for_rolling_span_days: dict[int, float | None]
    value_against_rate: float
    value_against_effective_sample: float
    value_against_rolling: dict[int, float | None]
    value_against_rolling_span_days: dict[int, float | None]
    league_level: float | None  # nivel actual de liga (EWMA decayed), ancla para la desviacion -- ver reports/15_sesgo_retrospectivo_forma.md
    opponent_elo_prior: float  # fuerza del rival de ESTE partido
    mean_opponent_elo_window: dict[int, float | None]  # fuerza de los rivales enfrentados DENTRO de la ventana
    mean_opponent_elo_ewma: float | None
    league_home_advantage: float  # desplazamiento aditivo de liga (magnitud, sin signo aplicado)


def build_form_features(
    target_rows: list[TeamStatMatchRow],
    elo_by_fixture: dict[int, tuple[float, float]],
    config: FormConfig,
) -> list[FormFeatureRow]:
    ordered = sorted(target_rows, key=lambda r: (r.starting_at, r.fixture_id))

    def new_history() -> TemporalHistory:
        return TemporalHistory(half_life_days=config.half_life_days, rolling_windows=list(config.rolling_windows))

    value_for_histories: dict[int, TemporalHistory] = {}
    value_against_histories: dict[int, TemporalHistory] = {}
    opponent_elo_histories: dict[int, TemporalHistory] = {}
    last_season_by_team: dict[int, int] = {}

    # Prior de liga UNICO para "a favor" y "en contra": cada unidad a favor
    # de un equipo es una en contra de otro, misma distribucion agregada.
    league_prior: dict[int, TemporalHistory] = {}
    league_home_advantage: dict[int, TemporalHistory] = {}

    output: list[FormFeatureRow] = []
    i = 0
    n = len(ordered)
    while i < n:
        j = i
        while j < n and ordered[j].starting_at == ordered[i].starting_at:
            j += 1
        batch = ordered[i:j]

        for row in batch:
            home_elo, away_elo = elo_by_fixture.get(row.fixture_id, (DEFAULT_INITIAL_ELO, DEFAULT_INITIAL_ELO))

            league_prior_snap = league_prior.setdefault(row.league_id, new_history()).query_as_of(row.starting_at)
            league_prior_value = league_prior_snap.ewma_mean if league_prior_snap.ewma_mean is not None else config.absolute_cold_start_prior

            home_adv_snap = league_home_advantage.setdefault(row.league_id, new_history()).query_as_of(row.starting_at)
            home_advantage_value = home_adv_snap.ewma_mean if home_adv_snap.ewma_mean is not None else 0.0

            for team_id, is_home, opponent_elo in (
                (row.home_team_id, True, away_elo),
                (row.away_team_id, False, home_elo),
            ):
                # (b) cambio de temporada: shock ANTES de consultar el estado de este partido
                last_season = last_season_by_team.get(team_id)
                if last_season is not None and row.season_id is not None and row.season_id != last_season:
                    if team_id in value_for_histories:
                        value_for_histories[team_id].apply_shock(config.season_reset_retain_fraction)
                    if team_id in value_against_histories:
                        value_against_histories[team_id].apply_shock(config.season_reset_retain_fraction)
                    if team_id in opponent_elo_histories:
                        opponent_elo_histories[team_id].apply_shock(config.season_reset_retain_fraction)

                vf_history = value_for_histories.setdefault(team_id, new_history())
                va_history = value_against_histories.setdefault(team_id, new_history())
                opp_history = opponent_elo_histories.setdefault(team_id, new_history())
                vf_snap = vf_history.query_as_of(row.starting_at)
                va_snap = va_history.query_as_of(row.starting_at)
                opp_snap = opp_history.query_as_of(row.starting_at)

                value_for_rate = shrinkage_blend(vf_snap.effective_sample_size, vf_snap.ewma_mean, league_prior_value, config.min_sample)
                value_against_rate = shrinkage_blend(va_snap.effective_sample_size, va_snap.ewma_mean, league_prior_value, config.min_sample)

                output.append(
                    FormFeatureRow(
                        fixture_id=row.fixture_id,
                        league_id=row.league_id,
                        starting_at=row.starting_at,
                        team_id=team_id,
                        is_home=is_home,
                        value_for_rate=value_for_rate,
                        value_for_effective_sample=vf_snap.effective_sample_size,
                        value_for_rolling=vf_snap.rolling_means,
                        value_for_rolling_span_days=vf_snap.rolling_spans_days,
                        value_against_rate=value_against_rate,
                        value_against_effective_sample=va_snap.effective_sample_size,
                        value_against_rolling=va_snap.rolling_means,
                        value_against_rolling_span_days=va_snap.rolling_spans_days,
                        opponent_elo_prior=opponent_elo,
                        mean_opponent_elo_window=opp_snap.rolling_means,
                        mean_opponent_elo_ewma=opp_snap.ewma_mean,
                        league_home_advantage=home_advantage_value,
                        league_level=league_prior_snap.ewma_mean,
                    )
                )

        for row in batch:
            home_elo, away_elo = elo_by_fixture.get(row.fixture_id, (DEFAULT_INITIAL_ELO, DEFAULT_INITIAL_ELO))
            for team_id, own_value, conceded_value, this_opponent_elo in (
                (row.home_team_id, row.home_value, row.away_value, away_elo),
                (row.away_team_id, row.away_value, row.home_value, home_elo),
            ):
                # politica de huecos: None NUNCA se agrega (no es un cero real)
                if own_value is not None:
                    value_for_histories[team_id].add(row.starting_at, float(own_value))
                if conceded_value is not None:
                    value_against_histories[team_id].add(row.starting_at, float(conceded_value))
                opponent_elo_histories[team_id].add(row.starting_at, this_opponent_elo)
                last_season_by_team[team_id] = row.season_id

            if row.home_value is not None:
                league_prior[row.league_id].add(row.starting_at, float(row.home_value))
            if row.away_value is not None:
                league_prior[row.league_id].add(row.starting_at, float(row.away_value))
            if row.home_value is not None and row.away_value is not None:
                league_home_advantage[row.league_id].add(row.starting_at, float(row.home_value - row.away_value))

        i = j

    return output
