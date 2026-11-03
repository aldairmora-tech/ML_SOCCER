from __future__ import annotations

from enum import Enum
from typing import Any

# type_id=21 ("Yellow/Red card") es el evento de expulsion por doble
# amarilla. type_id=20 es roja directa (sin amarilla previa). El jugador
# expulsado por type_id=21 A VECES tambien tiene su propio type_id=19
# separado mas temprano en el partido (verificado en fixtures reales
# 19845567, 19433617, 358120) -- eso es lo NORMAL (una amonestacion
# temprana + una segunda mucho despues), no un duplicado a deduplicar. Ver
# el docstring de `count_total_cards` para el detalle de la hipotesis de
# deduplicacion por jugador que se probo y se descarto por evidencia.
YELLOW_CARD_EVENT_TYPE_ID = 19
RED_CARD_EVENT_TYPE_ID = 20
SECOND_YELLOW_RED_EVENT_TYPE_ID = 21

# Goal(14) + Own Goal(15) + Penalty(16) -- ver Fase 1.5, mismo criterio ya
# usado y verificado (0% de discrepancia) para el chequeo de consistencia
# goles-de-eventos vs. marcador.
GOAL_EVENT_TYPE_IDS = (14, 15, 16)

# Los mercados over/under liquidan a 90 minutos + descuento, SIN prorroga ni
# penales (ver reports/11_definicion_targets.md). El campo `extra_minute` de
# un evento en el descuento de la 2da parte sigue reportando minute=90 (ej.
# minute=90, extra_minute=3) -- verificado con el mismo fixture -- asi que
# el corte simple `minute <= 90` ya incluye el descuento reglamentario y
# excluye la prorroga (cuyos eventos reportan minute > 90, ej. 105, 119, 120).
REGULATION_END_MINUTE = 90


def is_regulation_time(minute: int) -> bool:
    return minute <= REGULATION_END_MINUTE


def is_valid_target_source(value_source: str) -> bool:
    """El TARGET de un mercado solo puede construirse desde dato realmente
    observado. `inferred_zero` es admisible como FEATURE de entrada (ver
    ingest/normalize.py) pero nunca como target: un partido con corners
    reales no registrados, rellenado en 0 por nuestra propia normalizacion,
    le enseñaria al modelo un valor incorrecto -- no es ruido, es una
    etiqueta mal puesta que sesga la distribucion predicha a la baja
    (motivo detectado en Fase 3, ver reports/09_..., seccion B).
    """
    return value_source == "explicit"


def regulation_goals(scores: list[dict[str, Any]], participant: str) -> int | None:
    """Goles a 90'+descuento (SIN prorroga), sumando 1ST_HALF + 2ND_HALF.

    NUNCA usar `CURRENT`: para partidos AET/FTP incluye los goles de
    prorroga, y el mercado de goles liquida a 90'. Verificado con el
    fixture real 19845567: CURRENT=3 (away) pero 1ST_HALF(0)+2ND_HALF(2)=2,
    que es el valor correcto para el mercado de 90 minutos.

    Desde ~sept 2026 la API cambio el formato: `2ND_HALF` pasa a ser el
    marcador ACUMULADO al final de los 90' y aparece `2ND_HALF_ONLY` con los
    goles del segundo tiempo. Si viene `2ND_HALF_ONLY` se suma ese; sumar
    `2ND_HALF` en el formato nuevo cuenta dos veces el primer tiempo
    (fixture 19745001 Valladolid-Leganes: real 4-3, la suma daba 7-4).
    """
    second = "2ND_HALF_ONLY" if any(s["description"] == "2ND_HALF_ONLY" for s in scores) else "2ND_HALF"
    total = 0
    found = False
    for s in scores:
        if s["description"] in ("1ST_HALF", second) and s["score"]["participant"] == participant:
            total += s["score"]["goals"]
            found = True
    return total if found else None


class CardCountConvention(str, Enum):
    """Convencion para el TARGET de tarjetas totales (no confundir con
    booking points, que tiene su propia convencion mas abajo).

    SECOND_YELLOW_AS_TWO_CARDS (default): una expulsion por doble amarilla
    suma 1 amarilla + 1 roja (2 tarjetas al total). Es la convencion nativa
    del agregado de SportMonks (`statistics` type_id 84/83, verificado
    contra el fixture 19845567: Larne tuvo 2 amarillas rectas + 1 doble
    amarilla, y el agregado reporta Yellowcards=3, Redcards=1 -- osea la
    doble amarilla suma a AMBOS contadores) y la mas comun en mercados de
    total de tarjetas.

    SECOND_YELLOW_AS_RED_ONLY: una expulsion por doble amarilla suma solo 1
    tarjeta (la roja). La usan algunas casas de apuestas.
    """

    SECOND_YELLOW_AS_TWO_CARDS = "second_yellow_as_two_cards"
    SECOND_YELLOW_AS_RED_ONLY = "second_yellow_as_red_only"


def _deduplicate_card_events(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Elimina filas de `events` que son duplicados EXACTOS de una tarjeta
    (mismo type_id, minute y player_name -- mismo `event_id` distinto en la
    tabla `events`, ver Paso 3 de reports/12_validacion_tarjetas.md).

    Hallazgo empirico (revision manual de discrepancias, Paso 3): 5,387
    grupos (fixture, type_id, minute, participant_id, player_name) en 4,996
    partidos tienen 2+ filas identicas salvo el `event_id` -- el mismo
    evento re-emitido/re-ingerido, no dos tarjetas reales. Verificado que
    NO es seguro agrupar solo por (type_id, minute, participant_id) sin
    `player_name`: 18,538 grupos con ese criterio mas laxo resultan ser dos
    JUGADORES DISTINTOS amonestados en el mismo minuto (legitimo, ej. una
    tangana en el descuento) -- agruparlos habria borrado tarjetas reales.

    Solo deduplica eventos con `player_name` no vacio -- sin nombre no se
    puede distinguir "duplicado" de "dos tarjetas distintas sin nombre
    capturado", y el default conservador es no borrar nada.

    Excepcion, agregada en el cierre de la anomalia de mercado de tarjetas
    (2026-09): cuando un evento SIN `player_name` comparte exactamente
    (type_id, minute, participant_id) con un UNICO nombre distinto ya
    presente, se colapsa contra ese evento con nombre -- es el mismo
    incidente reemitido antes de que el proveedor resolviera el nombre del
    jugador, no una segunda tarjeta. Medido sobre las 7 ligas v1: 434 de 470
    grupos (fixture, type_id, minute, participant_id) con mezcla None+named
    tienen EXACTAMENTE 1 nombre distinto -- si hay 2+ nombres distintos en
    el grupo, sigue sin poder saberse a cual corresponde el evento sin
    nombre, y se mantiene el default conservador de no borrar nada.
    """
    card_types = (YELLOW_CARD_EVENT_TYPE_ID, RED_CARD_EVENT_TYPE_ID, SECOND_YELLOW_RED_EVENT_TYPE_ID)
    groups: dict[tuple[int, int, Any], list[dict[str, Any]]] = {}
    non_card: list[dict[str, Any]] = []
    for e in events:
        if e["type_id"] not in card_types:
            non_card.append(e)
            continue
        groups.setdefault((e["type_id"], e["minute"], e.get("participant_id")), []).append(e)

    deduped: list[dict[str, Any]] = list(non_card)
    for group_events in groups.values():
        unique_names = {e["player_name"] for e in group_events if e.get("player_name")}
        if not unique_names:
            deduped.extend(group_events)
            continue
        if any(not e.get("player_name") for e in group_events) and len(unique_names) == 1:
            deduped.extend(e for e in group_events if e.get("player_name"))
            continue
        seen: set[str] = set()
        for e in group_events:
            player = e.get("player_name")
            if not player:
                deduped.append(e)
                continue
            if player in seen:
                continue
            seen.add(player)
            deduped.append(e)
    return deduped


def count_total_cards(events: list[dict[str, Any]], convention: CardCountConvention) -> int:
    """Cuenta tarjetas totales a 90'+descuento a partir de `events`
    (type_id, minute, player_name). Requiere eventos porque el agregado de
    `statistics` no distingue tiempo reglamentario de prorroga.

    Paso 1 de reports/12_validacion_tarjetas.md probo, y luego DESCARTO por
    evidencia, una hipotesis sobre el type_id=21: que si el jugador
    expulsado ya tiene su propio type_id=19 separado en el partido, el
    type21 deberia sumar solo +1 (no duplicar su amarilla). Se implemento,
    se testeo contra los 3 fixtures ya investigados, y se volvio a correr
    la Validacion A completa (77,514 partidos) -- el resultado fue PEOR, no
    mejor (76.97% exacto vs. 77.86% de la formula original sin ese ajuste).
    Un chequeo adicional con un tercer fixture real (358120, Estoril 0-1
    Vitoria Guimaraes) confirmo por que: en ese caso el jugador (Joao
    Afonso) tiene su amarilla propia al 24' y la expulsion al 90' -- 66
    minutos aparte, dos incidentes disciplinarios genuinamente distintos,
    no un duplicado -- y la formula ORIGINAL (type21 siempre +2) es la que
    coincide con el agregado (8=8), mientras que la hipotesis del Paso 1 la
    hace fallar (7 vs 8). La separacion temporal grande entre el type19 y
    el type21 de un mismo jugador es lo tipico (una amonestacion temprana,
    una segunda mucho despues) -- NO evidencia de un evento duplicado. Por
    eso el type21 vuelve a sumar siempre +2 bajo esta convencion: son dos
    tarjetas reales (la segunda amarilla Y la roja), sin condicionar a si
    existe un type19 propio anterior.

    Lo que SI resulto ser un problema real, detectado en la revision manual
    del Paso 3, son filas de `events` literalmente DUPLICADAS (mismo
    type_id/minute/player_name, `event_id` distinto -- ej. fixture 409033,
    la amarilla de Dejan Lekic al 67' aparece 2 veces). Eso se corrige con
    `_deduplicate_card_events` antes de contar, y SI mejora la Validacion A
    de forma consistente (ver Paso 3 del reporte).
    """
    events = _deduplicate_card_events(events)

    straight_yellows = sum(
        1 for e in events if e["type_id"] == YELLOW_CARD_EVENT_TYPE_ID and is_regulation_time(e["minute"])
    )
    straight_reds = sum(
        1 for e in events if e["type_id"] == RED_CARD_EVENT_TYPE_ID and is_regulation_time(e["minute"])
    )
    second_yellow_reds = sum(
        1 for e in events if e["type_id"] == SECOND_YELLOW_RED_EVENT_TYPE_ID and is_regulation_time(e["minute"])
    )
    if convention == CardCountConvention.SECOND_YELLOW_AS_TWO_CARDS:
        return straight_yellows + straight_reds + 2 * second_yellow_reds
    return straight_yellows + straight_reds + second_yellow_reds


def count_yellow_cards(events: list[dict[str, Any]]) -> int:
    """Count event-derived yellow cards at 90'+stoppage time.

    A second-yellow dismissal contributes one yellow; a straight red does
    not. Apply the same conservative event deduplication as the card target.
    """
    deduped = _deduplicate_card_events(events)
    return sum(
        1 for e in deduped
        if e["type_id"] in (YELLOW_CARD_EVENT_TYPE_ID, SECOND_YELLOW_RED_EVENT_TYPE_ID)
        and is_regulation_time(e["minute"])
    )


def count_total_cards_by_side(
    events: list[dict[str, Any]],
    home_team_id: int,
    away_team_id: int,
    convention: CardCountConvention,
) -> tuple[int | None, int | None]:
    """Como `count_total_cards`, separado por lado via `participant_id`.

    Devuelve (None, None) si algun evento de tarjeta (tras deduplicar) tiene
    un `participant_id` que no es ninguno de los dos equipos del partido --
    verificado contra la base real: ocurre en 0.14% de los eventos de
    tarjeta (1,133 de 794,745). En vez de asignarlo a un lado adivinando,
    se descarta el split para ESE partido (el total, ya validado por
    `count_total_cards`, no se ve afectado -- esto solo gobierna el reparto
    local/visitante).
    """
    deduped = _deduplicate_card_events(events)
    card_events = [
        e for e in deduped
        if e["type_id"] in (YELLOW_CARD_EVENT_TYPE_ID, RED_CARD_EVENT_TYPE_ID, SECOND_YELLOW_RED_EVENT_TYPE_ID)
        and is_regulation_time(e["minute"])
    ]
    for e in card_events:
        if e.get("participant_id") not in (home_team_id, away_team_id):
            return None, None

    home_events = [e for e in events if e.get("participant_id") == home_team_id]
    away_events = [e for e in events if e.get("participant_id") == away_team_id]
    return count_total_cards(home_events, convention), count_total_cards(away_events, convention)


def events_reliable_for_fixture(events: list[dict[str, Any]], home_goals: int | None, away_goals: int | None) -> bool:
    """Criterio de "cobertura de eventos completa" para un partido: la suma
    de eventos de gol (Goal + Own Goal + Penalty, type_id 14/15/16) coincide
    EXACTAMENTE con el marcador real.

    Justificacion: el marcador (`scores`) es la fuente mas confiable que
    tenemos -- nunca pasa por `ingest/normalize.py`, siempre es dato real.
    Si el feed de eventos reprodujo el marcador exacto, es una señal fuerte
    de que ese mismo feed tambien capturo el resto de los eventos del
    partido (tarjetas incluidas) de forma completa -- vienen del mismo
    proveedor y el mismo proceso de captura. Si el conteo de eventos de gol
    NO coincide con el marcador, el feed de eventos esta incompleto para
    ese partido y no se puede confiar en la ausencia de un evento de tarjeta
    como "cero real".

    Un cero derivado de eventos con esta cobertura verificada cuenta como
    EXPLICIT (regla 1 de Fase 3): es un cero realmente observado, no una
    inferencia estadistica de `ingest/normalize.py`.
    """
    if home_goals is None or away_goals is None:
        return False
    n_goal_events = sum(1 for e in events if e["type_id"] in GOAL_EVENT_TYPE_IDS and is_regulation_time(e["minute"]))
    return n_goal_events == home_goals + away_goals


def cards_regulation_total_from_events(
    events: list[dict[str, Any]],
    home_goals: int | None,
    away_goals: int | None,
    convention: CardCountConvention,
) -> int | None:
    """Target de tarjetas totales reconstruido desde `events`, no desde el
    agregado de `statistics`. None si la cobertura de eventos de ese
    partido no es confiable (`events_reliable_for_fixture`) -- nunca
    inventa un numero.

    A diferencia de `cards_regulation_total_from_aggregate`, funciona igual
    de bien para partidos AET/FTP (no hace falta excluirlos: `minute <= 90`
    ya filtra la prorroga dentro de `count_total_cards`).
    """
    if not events_reliable_for_fixture(events, home_goals, away_goals):
        return None
    return count_total_cards(events, convention)


def cards_target_uncertain(events_cards: int | None, aggregate_cards: int | None) -> bool:
    """True si AMBAS fuentes del target de tarjetas (`events` confiable y el
    agregado `explicit`) estan disponibles para el partido Y DIFIEREN entre
    si.

    Ruido de etiqueta irreducible, no limpieza pendiente (Paso 3 de
    reports/12_validacion_tarjetas.md): la revision manual de 20 casos
    discrepantes no encontro que ninguna fuente sea sistematicamente mas
    confiable -- ambas tienen huecos reales e independientes. Marcar estos
    partidos permite en Fase 5 separar cuanto error es del modelo y cuanto
    de la etiqueta (reportar metricas dos veces, ver
    `backtest.dual_reporting`), en vez de mezclarlos sin distincion.

    False (no "incierto") cuando falta cualquiera de las dos fuentes -- ahi
    no hay con que comparar, es un caso distinto a "las dos fuentes existen
    y no coinciden" (ej. los 2,608 partidos recuperados solo por `events`
    del Paso 4, que no tienen agregado con el cual contrastar).
    """
    if events_cards is None or aggregate_cards is None:
        return False
    return events_cards != aggregate_cards


def booking_points(events: list[dict[str, Any]], yellow_points: int = 10, red_points: int = 25) -> int:
    """Booking points a 90'+descuento. Convencion estandar de mercado: una
    expulsion por doble amarilla vale `red_points` en total (se "sube de
    categoria"), NO `yellow_points + red_points` -- por eso esto se calcula
    desde `events` (type 19/20/21 distinguibles) y no desde el agregado de
    `statistics`, que no puede distinguir una roja directa de una expulsion
    por doble amarilla.
    """
    straight_yellows = sum(
        1 for e in events if e["type_id"] == YELLOW_CARD_EVENT_TYPE_ID and is_regulation_time(e["minute"])
    )
    straight_reds = sum(
        1 for e in events if e["type_id"] == RED_CARD_EVENT_TYPE_ID and is_regulation_time(e["minute"])
    )
    second_yellow_reds = sum(
        1 for e in events if e["type_id"] == SECOND_YELLOW_RED_EVENT_TYPE_ID and is_regulation_time(e["minute"])
    )
    return straight_yellows * yellow_points + (straight_reds + second_yellow_reds) * red_points


def is_extra_time_state(state_short_name: str) -> bool:
    """True si el partido fue a prorroga (AET) o penales tras prorroga (FTP)."""
    return state_short_name in ("AET", "FTP")


def corners_regulation_total(
    home_value: int | None,
    home_source: str,
    away_value: int | None,
    away_source: str,
    state_short_name: str,
) -> int | None:
    """Target de corners totales (90'+descuento). None si el partido no es
    valido para este mercado -- nunca inventa un numero.

    Excluido (None) si: el partido fue a prorroga (`corners_target_available`),
    o si el dato de corners de cualquiera de los dos equipos no es
    `explicit` (`is_valid_target_source`) -- un corner real no registrado y
    rellenado en 0 por nuestra normalizacion NUNCA es un target valido.
    """
    if is_extra_time_state(state_short_name):
        return None
    if not (is_valid_target_source(home_source) and is_valid_target_source(away_source)):
        return None
    return home_value + away_value


def cards_regulation_total_from_aggregate(
    yellow_value: int | None,
    yellow_source: str,
    red_value: int | None,
    red_source: str,
    state_short_name: str,
) -> int | None:
    """Target de tarjetas totales (convencion SECOND_YELLOW_AS_TWO_CARDS,
    que es exactamente lo que ya calcula el agregado nativo de SportMonks --
    ver `CardCountConvention`) para partidos SIN prorroga, usando el
    agregado de `fixture_statistics` (type_id 84 + 83) en vez de eventos.

    Solo valido para partidos FT (sin prorroga): el agregado de
    `statistics` es el total del partido completo, incluiria prorroga en
    partidos AET/FTP -- para esos usar `count_total_cards` sobre `events`
    filtrados a tiempo regulamentario en su lugar. None si el partido no es
    valido para este mercado -- nunca inventa un numero.
    """
    if is_extra_time_state(state_short_name):  # misma regla que corners: sin AET/FTP
        return None
    if not (is_valid_target_source(yellow_source) and is_valid_target_source(red_source)):
        return None
    return yellow_value + red_value


def corners_target_available(state_short_name: str) -> bool:
    """False para partidos que fueron a prorroga (AET/FTP).

    El total de `statistics` (type_id 34) incluye la prorroga (es el total
    del partido completo, no solo 90'), y el desglose por periodo de
    corners NO es confiable para aislar el tiempo reglamentario (Fase 1.5:
    discrepancia media 2.26 corners entre `periods[].statistics` y el
    total). En vez de inventar un numero con un metodo que ya sabemos
    ruidoso, se excluye del target de corners -- son 842 de 207,992
    partidos (0.4%), no vale el riesgo de contaminar el target.
    """
    return not is_extra_time_state(state_short_name)
