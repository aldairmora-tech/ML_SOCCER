"""Dia calendario de Lima/Peru para los scripts diarios.

`--date` significa el dia de Lima, no el dia UTC: fixtures.starting_at y la API
estan en UTC, asi que un partido de las 20:30 de Lima figura con la fecha UTC
siguiente. Filtrar por fecha UTC deja esos partidos fuera (hallazgo 2026-11-04:
Universitario-Sport Boys y otros 3 no se habrian predicho).
"""

from __future__ import annotations

from datetime import datetime, timedelta

LIMA_OFFSET = timedelta(hours=-5)  # America/Lima, UTC-5 todo el anio (sin horario de verano)


def lima_day_window(date_str: str) -> tuple[datetime, datetime]:
    """[inicio, fin) del dia de Lima, en UTC sin zona (como fixtures.starting_at)."""
    start = datetime.strptime(date_str, "%Y-%m-%d") - LIMA_OFFSET
    return start, start + timedelta(days=1)


def utc_dates_for_lima_day(date_str: str) -> list[str]:
    """Las 2 fechas UTC que hay que pedirle a /fixtures/between para cubrir el dia de Lima."""
    start, end = lima_day_window(date_str)
    return [start.date().isoformat(), end.date().isoformat()]


def in_lima_day(starting_at_utc: str, date_str: str) -> bool:
    start, end = lima_day_window(date_str)
    return start <= datetime.strptime(starting_at_utc[:19], "%Y-%m-%d %H:%M:%S") < end
