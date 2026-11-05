"""Calendario de partidos de la API, para compararlo con la base.

Lo usan scripts/sync_fixture_results.py, que carga lo que falte, y
scripts/auditar_salud.py, que lo reporta. Un partido que nunca entro a la base
no aparece como NS ni como marcador raro: solo se ve comparando con la API.

Los errores de httpx traen la URL con el token: quien llame no debe imprimirlos.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

import httpx

FINAL_STATES = ("FT", "FTP", "AET")
DIAS_POR_TRAMO = 30


def fetch_calendar(settings, start: date, end: date, league_ids, include: str = "state") -> list[dict]:
    """Partidos de esas ligas entre dos fechas UTC, ambas incluidas."""
    filas: list[dict] = []
    tramo = start
    while tramo <= end:
        fin_tramo = min(tramo + timedelta(days=DIAS_POR_TRAMO - 1), end)
        pagina = 1
        while True:
            resp = httpx.get(
                settings.base_url + f"football/fixtures/between/{tramo}/{fin_tramo}",
                params={"api_token": settings.api_token, "include": include, "per_page": 50, "page": pagina,
                        "filters": "fixtureLeagues:" + ",".join(map(str, sorted(league_ids)))},
                timeout=60,
            )
            resp.raise_for_status()
            payload = resp.json()
            filas += payload.get("data") or []
            if not (payload.get("pagination") or {}).get("has_more"):
                break
            pagina += 1
        tramo = fin_tramo + timedelta(days=1)
    return filas


def partidos_ausentes(api_rows: list[dict], en_base: set[int], ligas: set[int], hasta: datetime) -> list[dict]:
    """Partidos terminados segun la API, antes de `hasta`, que la base no tiene.
    Un abandonado o suspendido no cuenta: tampoco se usa para entrenar."""
    corte = hasta.strftime("%Y-%m-%d %H:%M:%S")
    return [
        fx for fx in api_rows
        if fx.get("league_id") in ligas and fx["id"] not in en_base and fx.get("starting_at", "") < corte
        and (fx.get("state") or {}).get("short_name") in FINAL_STATES
    ]
