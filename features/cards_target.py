"""Materializa el target de tarjetas APROBADO (N=80,364 -- ver
reports/12_validacion_tarjetas.md Pasos 1-8 y reports/13_model_card_tarjetas.md)
como una lista de filas reusable por cualquier feature que necesite
historial de tarjetas (ej. `features/build_referee_features.py`).

No reinventa el criterio de seleccion: reproduce exactamente la logica ya
aprobada por el usuario, para que un solo lugar defina el target y todo lo
demas lo consuma.

FUENTE PRIMARIA (Paso 7b/8, decidido con una medicion de frecuencia, no a
ojo): cuando ambas fuentes estan disponibles para un partido, se usa
`events` (no el agregado) siempre que `events` sea confiable
(`events_reliable_for_fixture`), con el agregado como fallback SOLO si
`events` no lo es. Motivo: se midio que apenas el 38.0% de los partidos
donde `events` cuenta MAS que el agregado tienen una segunda
amarilla/expulsion involucrada (posible doble conteo, Causa 1) -- por
debajo del umbral de 40% fijado de antemano como regla de decision. El
62% restante no tiene esa explicacion y discrepa en +1.33 tarjetas de
promedio: el grueso del exceso es el agregado omitiendo tarjetas reales
(Causa 2), no un artefacto de nuestra formula. Preferir el agregado (como
se hacia hasta el Paso 6) dejaba un sesgo sistematico de ~3.89% a la baja
sobre el conjunto completo -- inaceptable para un producto de
probabilidades calibradas (todas las lineas de over salen bajas de forma
consistente). Ver reports/12_validacion_tarjetas.md Paso 8 para la
medicion completa.

Para recuperar partidos events-only se conserva el gate aprobado del Paso 4:
acuerdo exacto contra el agregado por liga-temporada (overlap
>=MIN_OVERLAP_SAMPLE y >=AGREEMENT_THRESHOLD), o bypass si la cobertura del
agregado colapsó por debajo de COVERAGE_COLLAPSE_THRESHOLD con muestra total
suficiente. El bypass no certifica la completitud de cada tipo de evento.
También se recupera un fixture con amarillas agregadas explícitas y rojas
agregadas ausentes, usando el total observado en events: la estadística de
rojas pasó a codificación dispersa y su ausencia no invalida ese feed.

El chequeo de goles por fixture sigue siendo necesario, pero no suficiente:
se requiere además al menos un evento de partido que no sea gol. Así se
rechazan feeds vacíos en 0-0 y feeds que solo contienen los goles del
marcador. Si no hay datos suficientes para el gate de acuerdo/cobertura, la
temporada permanece excluida por defecto.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from features.targets import (
    CardCountConvention,
    GOAL_EVENT_TYPE_IDS,
    RED_CARD_EVENT_TYPE_ID,
    SECOND_YELLOW_RED_EVENT_TYPE_ID,
    YELLOW_CARD_EVENT_TYPE_ID,
    cards_regulation_total_from_aggregate,
    cards_regulation_total_from_events,
    cards_target_uncertain,
    count_total_cards_by_side,
    events_reliable_for_fixture,
)

MIN_OVERLAP_SAMPLE = 20
AGREEMENT_THRESHOLD = 0.90
COVERAGE_COLLAPSE_THRESHOLD = 0.5


@dataclass(frozen=True)
class CardsTargetRow:
    fixture_id: int
    league_id: int
    starting_at: datetime
    referee_canonical_id: int | None
    cards_total: int
    source: str  # "aggregate" | "events"
    target_uncertain: bool
    home_team_id: int
    away_team_id: int
    home_cards: int | None  # None si el split no es derivable (ver count_total_cards_by_side)
    away_cards: int | None


def _fetch_fixture_rows(conn) -> list[tuple[Any, ...]]:
    yellow_type_id = _resolve_type_id(conn, "YELLOWCARDS", "statistic")
    red_type_id = _resolve_type_id(conn, "REDCARDS", "statistic")
    return conn.execute(
        """
        SELECT f.fixture_id, f.league_id, f.starting_at,
               COALESCE(r.canonical_referee_id, r.referee_id) AS referee_canonical_id,
               EXTRACT(YEAR FROM f.starting_at)::INT AS year,
               f.home_goals, f.away_goals, f.state_short_name,
               f.home_team_id, f.away_team_id,
               hy.value, hy.value_source, ay.value, ay.value_source,
               hr.value, hr.value_source, ar.value, ar.value_source
        FROM fixtures f
        LEFT JOIN referees r ON f.referee_id = r.referee_id
        LEFT JOIN fixture_statistics hy ON f.fixture_id = hy.fixture_id AND hy.type_id = ? AND hy.location = 'home'
        LEFT JOIN fixture_statistics ay ON f.fixture_id = ay.fixture_id AND ay.type_id = ? AND ay.location = 'away'
        LEFT JOIN fixture_statistics hr ON f.fixture_id = hr.fixture_id AND hr.type_id = ? AND hr.location = 'home'
        LEFT JOIN fixture_statistics ar ON f.fixture_id = ar.fixture_id AND ar.type_id = ? AND ar.location = 'away'
        WHERE f.state_short_name NOT IN ('AET', 'FTP')
        ORDER BY f.starting_at, f.fixture_id  -- sin esto el orden cambia entre corridas, y LightGBM entrena distinto
        """, [yellow_type_id, yellow_type_id, red_type_id, red_type_id],
    ).fetchall()


def _resolve_type_id(conn, developer_name: str, model_type: str) -> int:
    row = conn.execute(
        "SELECT type_id FROM types WHERE developer_name = ? AND model_type = ?",
        [developer_name, model_type],
    ).fetchone()
    if row is None:
        raise ValueError(
            f"No se encontro type_id para developer_name={developer_name!r} "
            f"(model_type={model_type!r}) en `types`."
        )
    return int(row[0])


def _fetch_events_by_fixture(conn) -> dict[int, list[dict[str, Any]]]:
    events_by_fixture: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for fixture_id, type_id, minute, participant_id, player_name in conn.execute(
        "SELECT fixture_id, type_id, minute, participant_id, player_name FROM events WHERE minute IS NOT NULL"
    ).fetchall():
        events_by_fixture[fixture_id].append(
            {"type_id": type_id, "minute": minute, "participant_id": participant_id, "player_name": player_name}
        )
    return events_by_fixture


def build_cards_target(
    conn,
    min_overlap_sample: int = MIN_OVERLAP_SAMPLE,
    agreement_threshold: float = AGREEMENT_THRESHOLD,
    coverage_collapse_threshold: float = COVERAGE_COLLAPSE_THRESHOLD,
) -> list[CardsTargetRow]:
    # El conteo de eventos usa estos type_id del catálogo `types`; validamos
    # su correspondencia con las constantes compartidas en runtime.
    for developer_name, model_type, expected in (
        *zip(("GOAL", "OWNGOAL", "PENALTY"), ("event",) * 3, GOAL_EVENT_TYPE_IDS),
        ("YELLOWCARD", "event", YELLOW_CARD_EVENT_TYPE_ID),
        ("REDCARD", "event", RED_CARD_EVENT_TYPE_ID),
        ("YELLOWREDCARD", "event", SECOND_YELLOW_RED_EVENT_TYPE_ID),
    ):
        resolved = _resolve_type_id(conn, developer_name, model_type)
        if resolved != expected:
            raise ValueError(
                f"type_id inesperado para {developer_name}: types={resolved}, "
                f"features.targets espera {expected}. Actualizar el mapeo verificado."
            )
    fixture_rows = _fetch_fixture_rows(conn)
    events_by_fixture = _fetch_events_by_fixture(conn)

    aggregate_rows: dict[int, CardsTargetRow] = {}
    ls_diffs: dict[tuple[int, int], list[int]] = defaultdict(list)
    ls_totals: dict[tuple[int, int], int] = defaultdict(int)
    ls_aggregate_covered: dict[tuple[int, int], int] = defaultdict(int)
    events_candidates: dict[int, tuple[int, tuple[int, int]]] = {}  # fixture_id -> (events_cards, (league_id, year))
    missing_red_stat_candidates: set[int] = set()

    for (
        fixture_id, league_id, starting_at, referee_canonical_id, year,
        home_goals, away_goals, state, home_team_id, away_team_id,
        hy, hy_src, ay, ay_src, hr, hr_src, ar, ar_src,
    ) in fixture_rows:
        events = events_by_fixture.get(fixture_id, [])
        events_reliable = events_reliable_for_fixture(events, home_goals, away_goals)
        has_non_goal_event = any(
            e["type_id"] is not None and e["type_id"] not in GOAL_EVENT_TYPE_IDS
            for e in events
        )
        events_reliable_for_cards = events_reliable and has_non_goal_event
        events_cards = cards_regulation_total_from_events(
            events, home_goals, away_goals, CardCountConvention.SECOND_YELLOW_AS_TWO_CARDS
        ) if events_reliable_for_cards else None

        yellow_total = (hy + ay) if (hy is not None and ay is not None) else None
        yellow_source = hy_src if hy_src == ay_src else "mixed"
        red_total = (hr + ar) if (hr is not None and ar is not None) else None
        red_source = hr_src if hr_src == ar_src else "mixed"
        aggregate_cards = cards_regulation_total_from_aggregate(yellow_total, yellow_source, red_total, red_source, state)
        aggregate_home_cards = (hy + hr) if (hy is not None and hr is not None) else None
        aggregate_away_cards = (ay + ar) if (ay is not None and ar is not None) else None

        ls_totals[(league_id, year)] += 1
        if aggregate_cards is not None:
            ls_aggregate_covered[(league_id, year)] += 1

        def _events_split() -> tuple[int | None, int | None]:
            if not events_reliable_for_cards:
                return None, None
            return count_total_cards_by_side(
                events, home_team_id, away_team_id, CardCountConvention.SECOND_YELLOW_AS_TWO_CARDS
            )

        if aggregate_cards is not None:
            # fuente primaria: events (confiable) por sobre el agregado -- ver
            # docstring del modulo (Paso 7b/8).
            if events_cards is not None:
                primary_value, primary_source = events_cards, "events"
                home_cards, away_cards = _events_split()
            else:
                primary_value, primary_source = aggregate_cards, "aggregate"
                home_cards, away_cards = aggregate_home_cards, aggregate_away_cards
            aggregate_rows[fixture_id] = CardsTargetRow(
                fixture_id=fixture_id,
                league_id=league_id,
                starting_at=starting_at,
                referee_canonical_id=referee_canonical_id,
                cards_total=primary_value,
                source=primary_source,
                target_uncertain=cards_target_uncertain(events_cards, aggregate_cards),
                home_team_id=home_team_id,
                away_team_id=away_team_id,
                home_cards=home_cards,
                away_cards=away_cards,
            )
            if events_cards is not None:
                ls_diffs[(league_id, year)].append(events_cards - aggregate_cards)
        elif events_cards is not None:
            events_candidates[fixture_id] = (events_cards, (league_id, year))
            # SportMonks registra Redcards de forma dispersa. Si las amarillas
            # sí están observadas, la ausencia de rojas no invalida el feed
            # de eventos ya comprobado para este fixture.
            if yellow_total is not None and yellow_source == "explicit" and (
                red_total is None or red_source != "explicit"
            ):
                missing_red_stat_candidates.add(fixture_id)

    passing_league_seasons = {
        key for key, diffs in ls_diffs.items()
        if len(diffs) >= min_overlap_sample
        and sum(1 for d in diffs if d == 0) / len(diffs) >= agreement_threshold
    }
    coverage_collapsed_league_seasons = {
        key for key, total in ls_totals.items()
        if total >= min_overlap_sample
        and ls_aggregate_covered.get(key, 0) / total < coverage_collapse_threshold
    }
    trusted_league_seasons = passing_league_seasons | coverage_collapsed_league_seasons

    rows: list[CardsTargetRow] = list(aggregate_rows.values())
    fixture_lookup = {r[0]: r for r in fixture_rows}
    for fixture_id, (events_cards, ls_key) in events_candidates.items():
        if ls_key not in trusted_league_seasons and fixture_id not in missing_red_stat_candidates:
            continue
        (
            _, league_id, starting_at, referee_canonical_id, _year,
            _hg, _ag, _state, home_team_id, away_team_id, *_rest,
        ) = fixture_lookup[fixture_id]
        events = events_by_fixture.get(fixture_id, [])
        home_cards, away_cards = count_total_cards_by_side(
            events, home_team_id, away_team_id, CardCountConvention.SECOND_YELLOW_AS_TWO_CARDS
        )
        rows.append(
            CardsTargetRow(
                fixture_id=fixture_id,
                league_id=league_id,
                starting_at=starting_at,
                referee_canonical_id=referee_canonical_id,
                cards_total=events_cards,
                source="events",
                target_uncertain=False,  # sin agregado con el cual contrastar, ver cards_target_uncertain
                home_team_id=home_team_id,
                away_team_id=away_team_id,
                home_cards=home_cards,
                away_cards=away_cards,
            )
        )

    return rows
