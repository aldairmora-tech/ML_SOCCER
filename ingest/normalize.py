from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any


class StatValueSource(str, Enum):
    EXPLICIT = "explicit"
    INFERRED_ZERO = "inferred_zero"
    MISSING = "missing"


@dataclass(frozen=True)
class NormalizedStat:
    value: int | None
    source: StatValueSource


def normalize_stat_value(
    raw_value: int | None,
    coverage_pct: float | None,
    threshold: float = 50.0,
) -> NormalizedStat:
    """Decide que hacer cuando un type_id de estadistica no aparece en un partido.

    Regla (Fase 1.5): `statistics[]` NO omite ceros de forma consistente --
    a veces trae el type_id explicito con value 0, a veces lo omite. La sola
    ausencia no alcanza para distinguir "0 real" de "esta liga no trackea
    esto". Se usa en cambio `coverage_pct`: el % de partidos de esa
    liga-temporada (reports/03_cobertura_ligas.csv) donde esa familia de
    estadistica si aparece. Por encima del umbral, la ausencia se trata como
    0 inferido; si no, como dato realmente ausente (None) -- nunca como 0
    silencioso sin dejar rastro de la inferencia.
    """
    if raw_value is not None:
        return NormalizedStat(value=raw_value, source=StatValueSource.EXPLICIT)
    if coverage_pct is not None and coverage_pct >= threshold:
        return NormalizedStat(value=0, source=StatValueSource.INFERRED_ZERO)
    return NormalizedStat(value=None, source=StatValueSource.MISSING)


def deduplicate_event_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Elimina filas de `events` que son duplicados EXACTOS del mismo evento
    (mismo fixture_id, type_id, minute, participant_id y player_name, con
    `event_id` distinto -- el feed de la API re-emite el mismo evento con un
    id nuevo; verificado en fixtures reales, ver Paso 3 de
    reports/12_validacion_tarjetas.md). No es un bug de nuestra ingesta
    (delete-then-insert por fixture ya la hace idempotente): la API misma
    trae el duplicado dentro del array `events` de un unico fetch. Aplica a
    CUALQUIER type_id, no solo a tarjetas -- el problema es de la tabla
    entera (confirmado tambien en goles, type_id=14).

    Solo deduplica filas con `player_name` no vacio -- sin nombre no se
    puede distinguir "duplicado" de "dos eventos distintos sin nombre
    capturado" (ej. corners, que nunca traen player_name), y el default
    conservador es no borrar nada.
    """
    seen: set[tuple[Any, Any, Any, Any, str]] = set()
    deduped: list[dict[str, Any]] = []
    for row in rows:
        player = row.get("player_name")
        if not player:
            deduped.append(row)
            continue
        key = (row.get("fixture_id"), row.get("type_id"), row.get("minute"), row.get("participant_id"), player)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(row)
    return deduped
