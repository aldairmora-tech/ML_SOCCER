"""Materializa el target de corners (Fase 4, paso 3), con split
local/visitante -- necesario para las lineas por equipo (>2.5 ... >7.5) y
como target por lado para el modelo de conteo, ademas del total ya usado
en `features/targets.py::corners_regulation_total`.

Reusa exactamente el criterio ya aprobado en Fase 3
(`corners_regulation_total`, `corners_target_available`,
`is_valid_target_source`): sin prorroga, y solo cuando AMBOS lados tienen
dato `explicit` de `fixture_statistics` type_id=34. No reinventa el
criterio de validez, solo expone el split ademas del total.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from features.targets import corners_regulation_total, corners_target_available, is_valid_target_source


@dataclass(frozen=True)
class CornersTargetRow:
    fixture_id: int
    league_id: int
    starting_at: datetime
    home_team_id: int
    away_team_id: int
    home_corners: int
    away_corners: int
    corners_total: int


def _fetch_fixture_rows(conn) -> list[tuple[Any, ...]]:
    return conn.execute(
        """
        SELECT f.fixture_id, f.league_id, f.starting_at, f.home_team_id, f.away_team_id,
               f.state_short_name,
               h.value, h.value_source, a.value, a.value_source
        FROM fixtures f
        LEFT JOIN fixture_statistics h ON f.fixture_id = h.fixture_id AND h.type_id = 34 AND h.location = 'home'
        LEFT JOIN fixture_statistics a ON f.fixture_id = a.fixture_id AND a.type_id = 34 AND a.location = 'away'
        """
    ).fetchall()


def build_corners_target(conn) -> list[CornersTargetRow]:
    rows: list[CornersTargetRow] = []
    for (
        fixture_id, league_id, starting_at, home_team_id, away_team_id,
        state, home_value, home_source, away_value, away_source,
    ) in _fetch_fixture_rows(conn):
        if not corners_target_available(state):
            continue
        if home_value is None or away_value is None:
            continue
        if not (is_valid_target_source(home_source) and is_valid_target_source(away_source)):
            continue
        total = corners_regulation_total(home_value, home_source, away_value, away_source, state)
        if total is None:
            continue
        rows.append(
            CornersTargetRow(
                fixture_id=fixture_id,
                league_id=league_id,
                starting_at=starting_at,
                home_team_id=home_team_id,
                away_team_id=away_team_id,
                home_corners=int(home_value),
                away_corners=int(away_value),
                corners_total=int(total),
            )
        )
    return rows
