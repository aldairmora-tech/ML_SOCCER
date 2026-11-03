import pytest

from features.targets import (
    CardCountConvention,
    booking_points,
    cards_regulation_total_from_aggregate,
    cards_regulation_total_from_events,
    cards_target_uncertain,
    corners_regulation_total,
    corners_target_available,
    count_total_cards,
    events_reliable_for_fixture,
    is_valid_target_source,
    regulation_goals,
)


def test_is_valid_target_source_only_explicit_is_valid():
    assert is_valid_target_source("explicit") is True
    assert is_valid_target_source("inferred_zero") is False
    assert is_valid_target_source("missing") is False


def test_regulation_goals_sums_only_1st_and_2nd_half():
    # Partido real con prorroga (fixture 19845567, Conference League AET):
    # CURRENT=3 away, pero el mercado de 90' liquida en 2 (1ST_HALF 0 + 2ND_HALF 2).
    scores = [
        {"description": "1ST_HALF", "score": {"goals": 0, "participant": "away"}},
        {"description": "2ND_HALF", "score": {"goals": 2, "participant": "away"}},
        {"description": "ET", "score": {"goals": 1, "participant": "away"}},
        {"description": "ET_1ST_HALF", "score": {"goals": 0, "participant": "away"}},
        {"description": "ET_2ND_HALF", "score": {"goals": 1, "participant": "away"}},
        {"description": "CURRENT", "score": {"goals": 3, "participant": "away"}},
    ]
    assert regulation_goals(scores, "away") == 2


def test_regulation_goals_equals_current_when_no_extra_time():
    scores = [
        {"description": "1ST_HALF", "score": {"goals": 1, "participant": "home"}},
        {"description": "2ND_HALF", "score": {"goals": 1, "participant": "home"}},
        {"description": "CURRENT", "score": {"goals": 2, "participant": "home"}},
    ]
    assert regulation_goals(scores, "home") == 2


def test_regulation_goals_new_format_uses_2nd_half_only():
    # Formato de la API desde ~sept 2026 (fixture 19745001, Valladolid 4-3 Leganes):
    # 2ND_HALF ya es el acumulado; sumarlo al 1ST_HALF daba 7-4.
    scores = [
        {"description": "1ST_HALF", "score": {"goals": 3, "participant": "home"}},
        {"description": "1ST_HALF", "score": {"goals": 1, "participant": "away"}},
        {"description": "2ND_HALF", "score": {"goals": 4, "participant": "home"}},
        {"description": "2ND_HALF", "score": {"goals": 3, "participant": "away"}},
        {"description": "CURRENT", "score": {"goals": 4, "participant": "home"}},
        {"description": "CURRENT", "score": {"goals": 3, "participant": "away"}},
        {"description": "2ND_HALF_ONLY", "score": {"goals": 1, "participant": "home"}},
        {"description": "2ND_HALF_ONLY", "score": {"goals": 2, "participant": "away"}},
    ]
    assert regulation_goals(scores, "home") == 4
    assert regulation_goals(scores, "away") == 3


def test_regulation_goals_returns_none_when_halves_missing():
    assert regulation_goals([{"description": "CURRENT", "score": {"goals": 2, "participant": "home"}}], "home") is None


def test_count_total_cards_second_yellow_as_two_cards_default_convention():
    # Fixture real 19845567: Larne (home) tuvo 2 amarillas rectas (71', 119')
    # + 1 doble-amarilla/roja (87') -- SportMonks lo cuenta como 3 amarillas
    # + 1 roja (verificado contra el agregado de la API). Solo tiempo
    # regulamentario: excluye el evento de 119' (extra time).
    events = [
        {"type_id": 19, "minute": 71},   # amarilla recta, regulacion
        {"type_id": 21, "minute": 87},   # segunda amarilla / roja, regulacion
        {"type_id": 19, "minute": 119},  # amarilla recta, PRORROGA -- excluida
    ]
    total = count_total_cards(events, CardCountConvention.SECOND_YELLOW_AS_TWO_CARDS)
    assert total == 3  # 1 amarilla recta (71') + 2 por la doble amarilla (87', cuenta amarilla+roja) = 3


def test_count_total_cards_second_yellow_as_red_only_convention():
    events = [
        {"type_id": 19, "minute": 71},
        {"type_id": 21, "minute": 87},
    ]
    total = count_total_cards(events, CardCountConvention.SECOND_YELLOW_AS_RED_ONLY)
    assert total == 2  # 1 amarilla + 1 (la doble amarilla cuenta como 1 sola tarjeta)


def test_count_total_cards_second_yellow_always_counts_as_two_cards_even_with_own_prior_yellow():
    # Paso 1 (reports/12_validacion_tarjetas.md) probo la hipotesis
    # contraria (deduplicar la amarilla del type21 si el jugador ya tenia
    # su propio type19) y la DESCARTO: medida contra los 77,514 partidos
    # comparables, esa hipotesis empeoraba el % de coincidencia exacta
    # (77.86% -> 76.97%). El fixture 358120 (ver test de abajo) muestra por
    # que: un type19 temprano + un type21 muy despues son dos incidentes
    # disciplinarios genuinamente distintos, no un duplicado. El type21
    # siempre suma +2 bajo esta convencion, sin condicionar a un type19
    # previo del mismo jugador.
    events = [
        {"type_id": 19, "minute": 71, "player_name": "Montel Gibson"},
        {"type_id": 21, "minute": 87, "player_name": "Montel Gibson"},
    ]
    total = count_total_cards(events, CardCountConvention.SECOND_YELLOW_AS_TWO_CARDS)
    assert total == 3  # 1 amarilla propia (71') + 2 (amarilla+roja implicitas, 87')


def test_count_total_cards_real_fixture_19845567_larne_vs_lincoln():
    # Fixture real (AET, Betfred/Conference League). El evento de 119' es
    # prorroga, excluido. El evento de 90' cuenta (limite inclusive de
    # tiempo reglamentario). Sin duplicados de fila en este fixture.
    events = [
        {"type_id": 19, "minute": 71, "player_name": "Montel Gibson"},
        {"type_id": 19, "minute": 73, "player_name": "Matthew Lusty"},
        {"type_id": 19, "minute": 80, "player_name": "Bernardo Lopes\xa0"},
        {"type_id": 21, "minute": 87, "player_name": "Montel Gibson"},
        {"type_id": 19, "minute": 90, "player_name": "Chris Gallagher"},
        {"type_id": 19, "minute": 90, "player_name": "Nico Clara Pinto"},
        {"type_id": 19, "minute": 119, "player_name": "Jaylan Hankins"},  # prorroga, excluido
    ]
    total = count_total_cards(events, CardCountConvention.SECOND_YELLOW_AS_TWO_CARDS)
    # 5 amarillas rectas en regulacion (Gibson, Lusty, Lopes, Gallagher, Pinto)
    # + 2 (amarilla+roja implicitas de Gibson, 87') = 7. El agregado de la
    # API reporta 8 -- la diferencia restante (-1) es Causa 2 (omision del
    # agregado o del feed de eventos), medida por separado en Validacion A.
    assert total == 7


def test_count_total_cards_real_fixture_19433617_off_by_one_vs_aggregate():
    # Fixture real (FT, sin prorroga). Con la formula final (type21 siempre
    # +2), este fixture SI diverge del agregado (agregado=9, events=10,
    # +1) -- es el caso que la hipotesis del Paso 1 "arreglaba" a costa de
    # romper 19845567 y 358120. Se documenta ambos lados: no hay formula
    # que acierte los 3 fixtures reales investigados a la vez.
    events = [
        {"type_id": 19, "minute": 4, "player_name": "Daniel Elfadli"},
        {"type_id": 19, "minute": 39, "player_name": "Philipp Treu"},
        {"type_id": 19, "minute": 43, "player_name": "Philipp Lienhart"},
        {"type_id": 21, "minute": 51, "player_name": "Daniel Elfadli"},
        {"type_id": 19, "minute": 63, "player_name": "Luka Vuskovic"},
        {"type_id": 19, "minute": 77, "player_name": "Daniel Heuer Fernandes"},
        {"type_id": 19, "minute": 87, "player_name": "Merlin Polzin"},
        {"type_id": 19, "minute": 90, "player_name": "Patrick Osterhage"},
        {"type_id": 19, "minute": 90, "player_name": "Alexander R�ssing-Lelesiit"},
    ]
    total = count_total_cards(events, CardCountConvention.SECOND_YELLOW_AS_TWO_CARDS)
    assert total == 10  # 8 amarillas rectas + 2 (amarilla+roja implicitas de Elfadli) -- agregado real dice 9


def test_count_total_cards_real_fixture_358120_matches_aggregate_with_original_formula():
    # Fixture real (FT, Liga Portugal). Joao Afonso tiene su amarilla propia
    # al 24' y la expulsion (type21) al 90' -- 66 minutos aparte, evidencia
    # de que son dos incidentes reales distintos. Con la formula final
    # (type21 siempre +2) el total coincide EXACTO con el agregado (8=8) --
    # el dato que llevo a descartar la hipotesis del Paso 1.
    events = [
        {"type_id": 19, "minute": 24, "player_name": "Joao Afonso"},
        {"type_id": 19, "minute": 27, "player_name": "T. Phete"},
        {"type_id": 19, "minute": 58, "player_name": "Cafe"},
        {"type_id": 19, "minute": 73, "player_name": "Yohan Tavares"},
        {"type_id": 19, "minute": 85, "player_name": "Diego Carlos"},
        {"type_id": 19, "minute": 90, "player_name": "Dalbert"},
        {"type_id": 21, "minute": 90, "player_name": "Joao Afonso"},
    ]
    total = count_total_cards(events, CardCountConvention.SECOND_YELLOW_AS_TWO_CARDS)
    assert total == 8  # 6 amarillas rectas + 2 (amarilla+roja implicitas de Afonso) -- agregado real dice 8


def test_count_total_cards_real_fixture_19433540_no_second_yellow_involved():
    # Fixture real (FT). Sin ningun evento type21 -- la convencion de doble
    # amarilla no aplica. Este es el fixture donde el AGREGADO es el que
    # esta mal (omite un evento real): events cuenta 5, agregado cuenta 4.
    # No se "corrige" aqui -- se documenta como evidencia de Causa 2
    # (Correccion 1 del usuario: el agregado tambien puede estar mal, y en
    # la direccion mas grave -- omitir una tarjeta real, no inventarla).
    events = [
        {"type_id": 20, "minute": 19, "player_name": "Jens Castrop"},
        {"type_id": 19, "minute": 28, "player_name": "Dayot Upamecano"},
        {"type_id": 19, "minute": 38, "player_name": "Luis D�az"},
        {"type_id": 19, "minute": 73, "player_name": "Tom Bischof"},
        {"type_id": 19, "minute": 75, "player_name": "Eugen Polanski"},
    ]
    total = count_total_cards(events, CardCountConvention.SECOND_YELLOW_AS_TWO_CARDS)
    assert total == 5  # 4 amarillas + 1 roja; agregado real dice 4 (omite 1 evento)


def test_count_total_cards_deduplicates_exact_duplicate_event_rows():
    # Paso 3 (revision manual): hallazgo real -- fixture 409033 tiene la
    # misma amarilla de Dejan Lekic al 67' registrada DOS VECES en `events`
    # (event_id distinto, mismo type_id/minute/player_name). Sin dedup, esto
    # infla el conteo en 1 tarjeta fantasma.
    events = [
        {"type_id": 19, "minute": 67, "player_name": "Dejan Lekic"},
        {"type_id": 19, "minute": 67, "player_name": "Dejan Lekic"},  # duplicado exacto
        {"type_id": 19, "minute": 70, "player_name": "Emmanuel Culio"},
    ]
    total = count_total_cards(events, CardCountConvention.SECOND_YELLOW_AS_TWO_CARDS)
    assert total == 2  # NO 3


def test_count_total_cards_does_not_deduplicate_two_different_players_same_minute():
    # Dos jugadores DISTINTOS amonestados en el mismo minuto (legitimo, ej.
    # una tangana en el descuento) -- NO debe deduplicarse solo por
    # coincidir minute/type_id.
    events = [
        {"type_id": 19, "minute": 90, "player_name": "Player A"},
        {"type_id": 19, "minute": 90, "player_name": "Player B"},
    ]
    total = count_total_cards(events, CardCountConvention.SECOND_YELLOW_AS_TWO_CARDS)
    assert total == 2


def test_count_total_cards_does_not_deduplicate_events_without_player_name():
    # Sin player_name no se puede distinguir duplicado real de dos tarjetas
    # distintas sin nombre capturado -- comportamiento conservador: no borra.
    events = [
        {"type_id": 19, "minute": 45},
        {"type_id": 19, "minute": 45},
    ]
    total = count_total_cards(events, CardCountConvention.SECOND_YELLOW_AS_TWO_CARDS)
    assert total == 2


def test_count_total_cards_deduplicates_unnamed_event_against_sole_named_match():
    # Hallazgo real (investigacion cierre anomalia tarjetas, fixture
    # 19432136): el mismo evento llega dos veces en `events` -- una vez sin
    # `player_name` resuelto (None) y otra vez, mismo type_id/minute/
    # participant_id, ya con el nombre. 434 de 470 grupos (fixture, type_id,
    # minute, participant_id) con mezcla None+named en 7 ligas v1 tienen
    # EXACTAMENTE 1 nombre distinto -- fuerte evidencia de reemision del
    # mismo evento, no una segunda tarjeta sin nombre. Con un solo nombre
    # distinto en el grupo, es seguro colapsar el/los None contra el named.
    events = [
        {"type_id": 19, "minute": 16, "participant_id": 56, "player_name": None},
        {"type_id": 19, "minute": 16, "participant_id": 56, "player_name": "Jaden Heskey"},
    ]
    total = count_total_cards(events, CardCountConvention.SECOND_YELLOW_AS_TWO_CARDS)
    assert total == 1


def test_count_total_cards_does_not_deduplicate_unnamed_event_when_group_has_two_distinct_names():
    # Cuando el grupo (type_id, minute, participant_id) tiene 2+ nombres
    # DISTINTOS ademas del None, no se puede saber a cual de ellos
    # corresponde el evento sin nombre -- se mantiene conservador y no se
    # borra nada (mismo principio que ya regia para "sin player_name").
    events = [
        {"type_id": 19, "minute": 90, "participant_id": 56, "player_name": None},
        {"type_id": 19, "minute": 90, "participant_id": 56, "player_name": "Player A"},
        {"type_id": 19, "minute": 90, "participant_id": 56, "player_name": "Player B"},
    ]
    total = count_total_cards(events, CardCountConvention.SECOND_YELLOW_AS_TWO_CARDS)
    assert total == 3


def test_count_total_cards_does_not_deduplicate_unnamed_event_across_different_participants():
    # El None de un equipo no se cruza contra el named de OTRO participant_id
    # -- el agrupamiento es por (type_id, minute, participant_id), no solo
    # (type_id, minute).
    events = [
        {"type_id": 19, "minute": 90, "participant_id": 56, "player_name": None},
        {"type_id": 19, "minute": 90, "participant_id": 21, "player_name": "Oliver Arblaster"},
    ]
    total = count_total_cards(events, CardCountConvention.SECOND_YELLOW_AS_TWO_CARDS)
    assert total == 2


def test_count_total_cards_excludes_extra_time_events():
    events = [
        {"type_id": 19, "minute": 45},
        {"type_id": 19, "minute": 90},   # descuento de la 2da parte, cuenta
        {"type_id": 19, "minute": 105},  # prorroga, no cuenta
    ]
    assert count_total_cards(events, CardCountConvention.SECOND_YELLOW_AS_TWO_CARDS) == 2


def test_booking_points_second_yellow_counts_as_red_value_only():
    # Convencion estandar de mercado: la doble amarilla vale 25 puntos en
    # total, NO 10 (amarilla) + 25 (roja) = 35.
    events = [
        {"type_id": 19, "minute": 20},   # amarilla recta -> 10
        {"type_id": 21, "minute": 60},   # doble amarilla -> 25 (no 35)
        {"type_id": 20, "minute": 80},   # roja directa -> 25
    ]
    assert booking_points(events) == 10 + 25 + 25


def test_booking_points_excludes_extra_time():
    events = [{"type_id": 19, "minute": 100}]
    assert booking_points(events) == 0


def test_corners_target_available_false_for_extra_time_states():
    assert corners_target_available("AET") is False
    assert corners_target_available("FTP") is False


def test_corners_target_available_true_for_regular_full_time():
    assert corners_target_available("FT") is True


def test_corners_regulation_total_sums_home_and_away_when_both_explicit():
    assert corners_regulation_total(6, "explicit", 4, "explicit", "FT") == 10


def test_corners_regulation_total_none_when_any_side_not_explicit():
    # ESTO ES LA REGLA (1): un target construido desde inferred_zero/missing
    # debe fallar/excluirse, nunca colarse como si fuera dato real.
    assert corners_regulation_total(6, "explicit", 0, "inferred_zero", "FT") is None
    assert corners_regulation_total(6, "explicit", None, "missing", "FT") is None


def test_corners_regulation_total_none_for_extra_time_even_if_explicit():
    assert corners_regulation_total(6, "explicit", 4, "explicit", "AET") is None


def test_cards_regulation_total_from_aggregate_sums_yellow_and_red_when_explicit():
    assert cards_regulation_total_from_aggregate(3, "explicit", 1, "explicit", "FT") == 4


def test_cards_regulation_total_from_aggregate_none_when_not_explicit():
    assert cards_regulation_total_from_aggregate(3, "inferred_zero", 1, "explicit", "FT") is None


def test_cards_regulation_total_from_aggregate_none_for_extra_time():
    assert cards_regulation_total_from_aggregate(3, "explicit", 1, "explicit", "FTP") is None


def test_events_reliable_when_goal_event_count_matches_score():
    events = [
        {"type_id": 14, "minute": 10},
        {"type_id": 14, "minute": 50},
        {"type_id": 15, "minute": 70},  # autogol, tambien cuenta como gol
    ]
    assert events_reliable_for_fixture(events, home_goals=2, away_goals=1) is True


def test_events_unreliable_when_goal_event_count_does_not_match_score():
    events = [{"type_id": 14, "minute": 10}]  # 1 solo evento de gol
    assert events_reliable_for_fixture(events, home_goals=2, away_goals=1) is False  # marcador dice 3


def test_events_unreliable_when_score_missing():
    assert events_reliable_for_fixture([], home_goals=None, away_goals=None) is False


def test_events_reliable_only_counts_regulation_time_goal_events():
    events = [
        {"type_id": 14, "minute": 10},
        {"type_id": 14, "minute": 105},  # prorroga -- no cuenta para el marcador de 90'
    ]
    assert events_reliable_for_fixture(events, home_goals=1, away_goals=0) is True


def test_cards_regulation_total_from_events_returns_none_when_unreliable():
    events = [{"type_id": 14, "minute": 10}]  # 1 evento de gol, marcador dice 2 -- no confiable
    result = cards_regulation_total_from_events(
        events, home_goals=2, away_goals=0, convention=CardCountConvention.SECOND_YELLOW_AS_TWO_CARDS
    )
    assert result is None


def test_cards_regulation_total_from_events_counts_cards_when_reliable():
    events = [
        {"type_id": 14, "minute": 10},
        {"type_id": 19, "minute": 30},  # amarilla
        {"type_id": 20, "minute": 60},  # roja directa
    ]
    result = cards_regulation_total_from_events(
        events, home_goals=1, away_goals=0, convention=CardCountConvention.SECOND_YELLOW_AS_TWO_CARDS
    )
    assert result == 2  # 1 amarilla + 1 roja


def test_cards_regulation_total_from_events_zero_cards_is_a_legitimate_explicit_zero():
    # Cobertura de eventos confiable (goles coinciden) pero SIN ningun
    # evento de tarjeta -- debe ser 0 legitimo, no None.
    events = [{"type_id": 14, "minute": 10}]
    result = cards_regulation_total_from_events(
        events, home_goals=1, away_goals=0, convention=CardCountConvention.SECOND_YELLOW_AS_TWO_CARDS
    )
    assert result == 0


def test_cards_regulation_total_from_events_works_for_extra_time_matches():
    # A diferencia de la version por agregado, esta SI funciona en AET/FTP
    # (no necesita excluirlos): minute<=90 ya filtra la prorroga.
    events = [
        {"type_id": 14, "minute": 10},
        {"type_id": 14, "minute": 105},  # gol de prorroga, no cuenta para "regulation"
        {"type_id": 19, "minute": 110},  # amarilla de prorroga, no cuenta
    ]
    # marcador real (90') = 1-0, aunque el partido siguio a prorroga
    result = cards_regulation_total_from_events(
        events, home_goals=1, away_goals=0, convention=CardCountConvention.SECOND_YELLOW_AS_TWO_CARDS
    )
    assert result == 0  # confiable (1 evento de gol en regulacion == marcador 1) y sin tarjetas en regulacion


def test_cards_target_uncertain_true_when_events_and_aggregate_disagree():
    # Paso 3 de reports/12_validacion_tarjetas.md: ~20% de los partidos con
    # ambas fuentes disponibles discrepan, y ninguna fuente gana
    # sistematicamente -- ruido de etiqueta irreducible, no limpieza pendiente.
    assert cards_target_uncertain(events_cards=6, aggregate_cards=5) is True


def test_cards_target_uncertain_false_when_events_and_aggregate_agree():
    assert cards_target_uncertain(events_cards=5, aggregate_cards=5) is False


def test_cards_target_uncertain_false_when_events_not_available():
    # Sin ambas fuentes no hay discrepancia que medir -- no es "incierto",
    # es "sin segunda fuente para verificar" (los 2,608 partidos recuperados
    # solo por events, Paso 4).
    assert cards_target_uncertain(events_cards=None, aggregate_cards=5) is False


def test_cards_target_uncertain_false_when_aggregate_not_available():
    assert cards_target_uncertain(events_cards=5, aggregate_cards=None) is False
