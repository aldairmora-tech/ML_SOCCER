from __future__ import annotations

from typing import Any


def is_second_leg(fixture: dict[str, Any]) -> bool:
    """True si el fixture es la ultima pierna de una eliminatoria a doble
    partido. Verificado con datos reales de Champions League: `leg` viene
    como string "N/M" y `aggregate_id` no es null en cruces de ida y vuelta;
    la ultima pierna es donde N == M (no siempre "2/2": alguna ronda podria
    tener mas piernas)."""
    if fixture.get("aggregate_id") is None:
        return False
    leg = fixture.get("leg")
    if not leg or "/" not in leg:
        return False
    current, total = leg.split("/", 1)
    return current.strip() == total.strip()


def neutral_venue(fixture: dict[str, Any], home_team_venue_id: int | None) -> bool | None:
    """True si el partido no se jugo en la sede habitual del equipo local.

    Devuelve None (desconocido) si falta el venue_id del fixture o el venue
    habitual del equipo local -- nunca asume neutral ni no-neutral sin dato,
    porque ambos casos son comunes (partidos viejos sin venue registrado).
    """
    fixture_venue_id = fixture.get("venue_id")
    if fixture_venue_id is None or home_team_venue_id is None:
        return None
    return fixture_venue_id != home_team_venue_id
