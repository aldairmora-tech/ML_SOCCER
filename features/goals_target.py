"""Materializa el target de goles APROBADO (N=207,991 -- ver
reports/11_definicion_targets.md) como una lista de filas reusable por
cualquier feature/modelo que necesite el resultado de un partido (ej. Elo,
Dixon-Coles).

`fixtures.home_goals`/`fixtures.away_goals` YA es el valor de 90'+descuento
para TODA la base: se corrigio retroactivamente para los 842 partidos
AET/FTP que Fase 2 habia persistido con `CURRENT` (incluye prorroga) --
ver `scripts/phase3_fix_et_goals.py`. Por eso, a diferencia del target de
tarjetas, esto NO excluye AET/FTP: el valor de 90' ya esta en la columna
para esos partidos tambien.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class GoalsTargetRow:
    fixture_id: int
    league_id: int
    starting_at: datetime
    home_team_id: int
    away_team_id: int
    home_goals: int
    away_goals: int
    season_id: int | None


def build_goals_target(conn) -> list[GoalsTargetRow]:
    rows = conn.execute(
        """
        SELECT fixture_id, league_id, starting_at, home_team_id, away_team_id, home_goals, away_goals, season_id
        FROM fixtures
        WHERE home_goals IS NOT NULL AND away_goals IS NOT NULL
        """
    ).fetchall()
    return [
        GoalsTargetRow(
            fixture_id=fixture_id,
            league_id=league_id,
            starting_at=starting_at,
            home_team_id=home_team_id,
            away_team_id=away_team_id,
            home_goals=home_goals,
            away_goals=away_goals,
            season_id=season_id,
        )
        for fixture_id, league_id, starting_at, home_team_id, away_team_id, home_goals, away_goals, season_id in rows
    ]
