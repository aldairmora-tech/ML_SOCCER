"""Extractores de estadisticas por equipo/partido desde `fixture_statistics`,
para alimentar el motor generico de Forma (`features/build_form_features.py`).
Cada funcion devuelve `list[TeamStatMatchRow]` -- una fila por partido con
el valor a cada lado, o `None` cuando no hay observacion valida.

`type_id` verificados contra la tabla `types` real (nunca hardcodeados sin
chequear, PROMPT~1.MD):
    Corners=34, Yellowcards=84, Redcards=83, Shots Total=42,
    Shots On Target=86, Ball Possession %=45, Fouls=56.

POLITICA DE VALIDEZ: se exige `explicit` A SECAS -- igual que el target
(`features.targets.is_valid_target_source`), NO como se documentaba antes
acá. `inferred_zero` es admisible EN PRINCIPIO como feature de entrada
(sigue siendo cierto para otras señales), pero para estas 6 variables
especificamente se PROBO y se descarto por evidencia (Fase 3,
reports/15_sesgo_retrospectivo_forma.md): `resolve_coverage_row`
(`scripts/phase2_bulk_ingest.py`) cae a un promedio de liga calculado SOLO
sobre las "ultimas 5 temporadas" medidas en Fase 1.4, y lo aplica a TODAS
las temporadas viejas de esa liga que no estan en el CSV de cobertura --
etiquetando como `inferred_zero` (cobertura >=50%) temporadas donde la
cobertura explicita real era de apenas 1-2%. Confirmado con la serie
anual real: `explicit` es plana en todo el periodo para las 5 variables de
`fixture_statistics`; `explicit+inferred_zero` salta de ~0 a su nivel real
recien hacia 2016-2018 -- es un bug de ingesta, no dato real. Aplica a
corners/tarjetas/tiros/tiros-a-puerta/faltas por igual (posesion ya
exigia `explicit` a secas por un motivo aparte -- ver mas abajo -- y por
eso fue la unica que no mostro el problema).

No se excluyen partidos AET/FTP (a diferencia de los targets de córners y
tarjetas): para una FEATURE de forma, el pequeño sesgo de incluir minutos
de prorroga en ~0.4% de los partidos (842 de 207,992) es una
simplificacion aceptable -- no exige la misma precision que un target.
"""

from __future__ import annotations

from features.build_form_features import TeamStatMatchRow

VALID_SOURCES = ("explicit",)


def _build_single_type_stat_rows(conn, type_id: int) -> list[TeamStatMatchRow]:
    rows = conn.execute(
        """
        SELECT f.fixture_id, f.league_id, f.season_id, f.starting_at,
               f.home_team_id, f.away_team_id,
               hs.value, hs.value_source, aws.value, aws.value_source
        FROM fixtures f
        LEFT JOIN fixture_statistics hs ON f.fixture_id = hs.fixture_id AND hs.type_id = ? AND hs.location = 'home'
        LEFT JOIN fixture_statistics aws ON f.fixture_id = aws.fixture_id AND aws.type_id = ? AND aws.location = 'away'
        """,
        [type_id, type_id],
    ).fetchall()
    result = []
    for fixture_id, league_id, season_id, starting_at, home_team_id, away_team_id, hv, hs, av, avs in rows:
        home_value = float(hv) if (hv is not None and hs in VALID_SOURCES) else None
        away_value = float(av) if (av is not None and avs in VALID_SOURCES) else None
        result.append(
            TeamStatMatchRow(
                fixture_id=fixture_id, league_id=league_id, season_id=season_id, starting_at=starting_at,
                home_team_id=home_team_id, away_team_id=away_team_id,
                home_value=home_value, away_value=away_value,
            )
        )
    return result


def build_corners_stat_rows(conn) -> list[TeamStatMatchRow]:
    return _build_single_type_stat_rows(conn, type_id=34)


def build_shots_stat_rows(conn) -> list[TeamStatMatchRow]:
    return _build_single_type_stat_rows(conn, type_id=42)


def build_shots_on_target_stat_rows(conn) -> list[TeamStatMatchRow]:
    return _build_single_type_stat_rows(conn, type_id=86)


def build_possession_stat_rows(conn) -> list[TeamStatMatchRow]:
    return _build_single_type_stat_rows(conn, type_id=45)


def build_shots_insidebox_stat_rows(conn) -> list[TeamStatMatchRow]:
    """Shots Insidebox (type_id=49) -- proxy de calidad/ubicacion de tiro
    (reports/41 lo subestimaba en 56.4% por promediar 2000-2026; por anio,
    cobertura v1 >=90% desde 2017, ver reports/52)."""
    return _build_single_type_stat_rows(conn, type_id=49)


def build_shots_outsidebox_stat_rows(conn) -> list[TeamStatMatchRow]:
    """Shots Outsidebox (type_id=50) -- mismo perfil de cobertura que 49."""
    return _build_single_type_stat_rows(conn, type_id=50)


def build_passes_stat_rows(conn) -> list[TeamStatMatchRow]:
    """Passes (type_id=80) -- candidato para corners (reports/53): volumen
    de pases como proxy de tempo/control sostenido. Cobertura v1 >=90%
    desde 2017."""
    return _build_single_type_stat_rows(conn, type_id=80)


def build_successful_passes_stat_rows(conn) -> list[TeamStatMatchRow]:
    """Successful Passes (type_id=81). Mismo perfil de cobertura que 80."""
    return _build_single_type_stat_rows(conn, type_id=81)


def build_successful_passes_pct_stat_rows(conn) -> list[TeamStatMatchRow]:
    """Successful Passes % (type_id=82) -- precision de pase. Mismo perfil
    de cobertura que 80/81."""
    return _build_single_type_stat_rows(conn, type_id=82)


def build_accurate_crosses_stat_rows(conn) -> list[TeamStatMatchRow]:
    """Accurate Crosses (type_id=99) -- calidad de centro, DISTINTO de
    Total Crosses (type_id=98, ya rechazado en reports/43: volumen, no
    precision). Cobertura v1 >=88% desde 2018."""
    return _build_single_type_stat_rows(conn, type_id=99)


def build_fouls_stat_rows(conn) -> list[TeamStatMatchRow]:
    return _build_single_type_stat_rows(conn, type_id=56)


def build_cards_stat_rows(conn, cards_target_rows=None) -> list[TeamStatMatchRow]:
    """Tarjetas POR EQUIPO (amarillas + rojas de ese lado) -- distinto del
    target aprobado de tarjetas (`features/cards_target.py`, que es el
    TOTAL del partido combinando ambos equipos, con la reconciliacion
    events-vs-agregado del Paso 1-8). Cuando el target tiene split por lado,
    ese valor prevalece. Si no hay target completo, conserva el dato
    explícito por lado cuando yellow+red estén ambos disponibles; nunca
    completa un lado ausente con cero.
    """
    rows = conn.execute(
        """
        SELECT f.fixture_id, f.league_id, f.season_id, f.starting_at,
               f.home_team_id, f.away_team_id,
               hy.value, hy.value_source, hr.value, hr.value_source,
               ay.value, ay.value_source, ar.value, ar.value_source
        FROM fixtures f
        LEFT JOIN fixture_statistics hy ON f.fixture_id = hy.fixture_id AND hy.type_id = 84 AND hy.location = 'home'
        LEFT JOIN fixture_statistics hr ON f.fixture_id = hr.fixture_id AND hr.type_id = 83 AND hr.location = 'home'
        LEFT JOIN fixture_statistics ay ON f.fixture_id = ay.fixture_id AND ay.type_id = 84 AND ay.location = 'away'
        LEFT JOIN fixture_statistics ar ON f.fixture_id = ar.fixture_id AND ar.type_id = 83 AND ar.location = 'away'
        """
    ).fetchall()
    result = []
    if cards_target_rows is None:
        from features.cards_target import build_cards_target

        cards_target_rows = build_cards_target(conn)
    target_by_fixture = {r.fixture_id: r for r in cards_target_rows}
    for fixture_id, league_id, season_id, starting_at, home_team_id, away_team_id, hy, hys, hr, hrs, ay, ays, ar, ars in rows:
        home_yellow_ok = hy is not None and hys in VALID_SOURCES
        home_red_ok = hr is not None and hrs in VALID_SOURCES
        away_yellow_ok = ay is not None and ays in VALID_SOURCES
        away_red_ok = ar is not None and ars in VALID_SOURCES
        home_value = float(hy + hr) if (home_yellow_ok and home_red_ok) else None
        away_value = float(ay + ar) if (away_yellow_ok and away_red_ok) else None
        target = target_by_fixture.get(fixture_id)
        if target is not None:
            if target.home_cards is not None:
                home_value = float(target.home_cards)
            if target.away_cards is not None:
                away_value = float(target.away_cards)
        result.append(
            TeamStatMatchRow(
                fixture_id=fixture_id, league_id=league_id, season_id=season_id, starting_at=starting_at,
                home_team_id=home_team_id, away_team_id=away_team_id,
                home_value=home_value, away_value=away_value,
            )
        )
    return result
