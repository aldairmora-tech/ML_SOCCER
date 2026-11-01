"""Estilo y disciplina (PROMPT~1.MD): ratio córners/tiros, tarjetas por
falta, faltas recibidas, y tendencia de córners concedidos por el RIVAL.

Capa DERIVADA sobre Forma ya construida (córners/tiros/tarjetas/faltas,
`features/build_form_features.py`) -- combina valores YA calculados con
la garantía anti-fuga de esa capa, sin agregar estado cronológico propio.
No hay historial que mutar acá, así que no aplica el test de "mutar un
partido futuro" -- la garantía la heredan los 4 insumos.

"Faltas recibidas" de un equipo se aproxima con `value_against_rate` de
su propia fila en la familia faltas (las faltas que el RIVAL le comete en
ese partido) -- no hace falta un `type_id` nuevo (`Fouls Drawn`), Forma ya
resuelve for/against por lado.

CONFIRMADO (pedido explicito del usuario): cada ratio de esta familia
(`corners_per_shot`, `cards_per_foul`) es un RATIO DE SUMAS PONDERADAS
dentro de la ventana, NO un promedio de ratios partido a partido -- un
partido de 2 tiros no pesa igual que uno de 20. No hace falta acumular
numerador/denominador aca: `corners_row.value_for_rate` y
`shots_row.value_for_rate` YA son medias ponderadas exponencialmente
(`features/temporal_window.TemporalHistory`, `Σw_t*x_t / Σw_t`) sobre la
MISMA secuencia de partidos con los MISMOS pesos por fecha -- al dividir
`corners_value_for_rate / shots_value_for_rate`, el denominador de peso
`Σw_t` se cancela algebraicamente, y el resultado es exactamente
`Σw_t*corners_t / Σw_t*shots_t` (ratio de sumas ponderadas), no
`mean(corners_t/shots_t)`. Verificado empiricamente en
`tests/test_build_form_features.py::test_value_for_rate_ratio_equals_ratio_of_sums_not_average_of_per_match_ratios`
con un caso donde ambos ratios difieren notablemente (2.55 vs. 0.545).
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class StyleInputRow:
    """Vista minima de un `FormFeatureRow` -- solo lo que esta familia
    necesita, para no acoplarse a la forma completa del dataclass de Forma."""

    fixture_id: int
    team_id: int
    league_id: int
    value_for_rate: float
    value_against_rate: float = 0.0


@dataclass(frozen=True)
class StyleFeatureRow:
    fixture_id: int
    league_id: int
    team_id: int
    corners_per_shot: float | None
    cards_per_foul: float | None
    fouls_drawn_proxy: float
    opponent_corners_conceded_rate: float | None


def _safe_ratio(numerator: float, denominator: float) -> float | None:
    if denominator == 0:
        return None
    return numerator / denominator


def build_style_features(
    corners_by_key: dict[tuple[int, int], StyleInputRow],
    shots_by_key: dict[tuple[int, int], StyleInputRow],
    cards_by_key: dict[tuple[int, int], StyleInputRow],
    fouls_by_key: dict[tuple[int, int], StyleInputRow],
) -> list[StyleFeatureRow]:
    # agrupar corners por fixture para poder encontrar "el otro equipo" de cada partido
    corners_by_fixture: dict[int, list[StyleInputRow]] = {}
    for (fixture_id, _team_id), row in corners_by_key.items():
        corners_by_fixture.setdefault(fixture_id, []).append(row)

    output: list[StyleFeatureRow] = []
    for key, corners_row in corners_by_key.items():
        fixture_id, team_id = key
        shots_row = shots_by_key.get(key)
        cards_row = cards_by_key.get(key)
        fouls_row = fouls_by_key.get(key)

        corners_per_shot = _safe_ratio(corners_row.value_for_rate, shots_row.value_for_rate) if shots_row else None
        cards_per_foul = _safe_ratio(cards_row.value_for_rate, fouls_row.value_for_rate) if (cards_row and fouls_row) else None
        fouls_drawn_proxy = fouls_row.value_against_rate if fouls_row else 0.0

        opponent_corners_conceded_rate = None
        for other in corners_by_fixture.get(fixture_id, []):
            if other.team_id != team_id:
                opponent_corners_conceded_rate = other.value_against_rate
                break

        output.append(
            StyleFeatureRow(
                fixture_id=fixture_id,
                league_id=corners_row.league_id,
                team_id=team_id,
                corners_per_shot=corners_per_shot,
                cards_per_foul=cards_per_foul,
                fouls_drawn_proxy=fouls_drawn_proxy,
                opponent_corners_conceded_rate=opponent_corners_conceded_rate,
            )
        )

    return output
