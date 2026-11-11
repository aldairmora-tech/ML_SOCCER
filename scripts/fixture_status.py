"""Estado de cada partido al generar los entregables: arbitro y XI inicial.

Sirve para decidir una corrida manual cerca del partido. Se consulta la API al
generar el HTML, no al predecir, para detectar lo publicado despues.

OJO: el XI se muestra, pero el modelo aun no lo recibe en vivo. Ninguna corrida
carga alineaciones de partidos sin jugar, asi que las ligas con variables de XI
predicen con xi_available=0. Volver a correr hoy solo cambia el arbitro.

OJO: `lineups` trae 11 titulares horas antes del partido, pero son PROBABLES. Solo
el metadata type_id 572 (`confirmed`) dice si son oficiales: contar 11 jugadores
marcaba como confirmados partidos que faltaban 9 horas para empezar.
"""

from __future__ import annotations

import json
from datetime import date, datetime
from html import escape
from pathlib import Path

import httpx

from scripts.fixture_calendar import fetch_calendar
from scripts.lima_day import in_lima_day, utc_dates_for_lima_day

REPO_ROOT = Path(__file__).resolve().parents[1]
ARTIFACTS_DIR = REPO_ROOT / "artifacts"

STARTER_TYPE_ID = 11
MAIN_REFEREE_TYPE_ID = 6
XI_COMPLETO = 11
LINEUP_CONFIRMED_METADATA_TYPE_ID = 572

ESTADO_CSS = """
.estado { display:flex; flex-wrap:wrap; gap:6px; margin:8px 0; }
.estado span { padding:3px 9px; border-radius:8px; font-size:12px; font-weight:600; background:var(--card); border:1px solid var(--line); }
.estado .ok { color:var(--ink); }
.estado .falta { background:var(--warn-bg); border-color:var(--warn); color:var(--warn); }
"""


def summarize_fixture(fx: dict) -> dict:
    """Arbitro principal y titulares por equipo de una fila de la API."""
    teams = {(p.get("meta") or {}).get("location"): p.get("id") for p in fx.get("participants") or []}
    starters = [x for x in fx.get("lineups") or [] if x.get("type_id") == STARTER_TYPE_ID]
    confirmed = next((m.get("values") or {} for m in fx.get("metadata") or [] if m.get("type_id") == LINEUP_CONFIRMED_METADATA_TYPE_ID), {})
    return {
        "xi_confirmado": confirmed.get("confirmed") is True,
        "arbitro": next((r.get("referee_id") for r in fx.get("referees") or [] if r.get("type_id") == MAIN_REFEREE_TYPE_ID), None),
        "xi_local": sum(x.get("team_id") == teams.get("home") for x in starters),
        "xi_visita": sum(x.get("team_id") == teams.get("away") for x in starters),
    }


def fetch_status(settings, date_str: str, league_ids) -> dict[int, dict] | None:
    """Estado por fixture_id del dia de Lima. None si la API falla: el HTML lo
    dice y se genera igual. No imprime el error, porque trae la URL con el token."""
    try:
        dates = sorted(date.fromisoformat(d) for d in utc_dates_for_lima_day(date_str))
        rows = fetch_calendar(settings, dates[0], dates[-1], league_ids, include="participants;referees;lineups;metadata")
    except (httpx.HTTPError, ValueError) as exc:
        print(f"ADVERTENCIA: no se pudo consultar arbitro y XI ({type(exc).__name__}).")
        return None
    return {fx["id"]: summarize_fixture(fx) for fx in rows if in_lima_day(fx["starting_at"], date_str)}


def leagues_using_xi(league_ids) -> set[int]:
    """Ligas cuyo modelo de produccion tiene variables de XI, segun su manifest."""
    found = set()
    for league_id in league_ids:
        for path in ARTIFACTS_DIR.glob(f"*_{league_id}_manifest.json"):
            markets = json.loads(path.read_text(encoding="utf-8")).get("markets", {})
            if any(str(f).startswith("xi_") for m in markets.values() for f in m.get("feature_names") or []):
                found.add(league_id)
    return found


def needs_rerun(match: dict, status: dict | None) -> bool:
    """El arbitro se anuncio o cambio despues de predecir. Solo si la prediccion lo registro."""
    if not status or not status["arbitro"] or "referee_id" not in match:
        return False
    return match["referee_id"] != status["arbitro"]


def status_chips(match: dict, status: dict | None, uses_xi: bool = False) -> str:
    if status is None:
        return "<div class='estado'><span class='falta'>Arbitro y XI sin consultar</span></div>"
    chips = []
    if not status["arbitro"]:
        chips.append("<span class='falta'>Arbitro sin anunciar</span>")
    elif needs_rerun(match, status):
        chips.append("<span class='falta'>Arbitro anunciado despues de predecir: volver a correr</span>")
    else:
        chips.append("<span class='ok'>Arbitro anunciado</span>")

    home, away = status["xi_local"], status["xi_visita"]
    if status["xi_confirmado"]:
        chips.append("<span class='ok'>XI confirmado</span>")
    elif home or away:
        chips.append("<span class='falta'>XI sin confirmar (hay uno probable)</span>")
    else:
        chips.append("<span class='falta'>XI sin publicar</span>")
    if uses_xi:
        chips.append("<span class='ok'>Liga con variables de XI en el modelo</span>")
    return f"<div class='estado'>{''.join(chips)}</div>"


def status_note(matches: list[dict], statuses: dict[int, dict] | None, league_ids_note: str = "", now: datetime | None = None) -> str:
    """Resumen de cabecera, con los partidos que conviene volver a correr."""
    now = now or datetime.now()
    if statuses is None:
        return ("<div class='note warn'><b>Arbitro y XI sin consultar:</b> la API no respondio al generar este HTML. "
                "No asumas que estan confirmados.</div>")
    states = [statuses.get(m["fixture_id"]) for m in matches]
    known = [s for s in states if s]
    n_ref = sum(bool(s["arbitro"]) for s in known)
    n_xi = sum(s["xi_confirmado"] for s in known)
    rerun = [m for m in matches if needs_rerun(m, statuses.get(m["fixture_id"]))]
    rerun_html = ""
    if rerun:
        names = ", ".join(f"{escape(m['home_name'])} vs {escape(m['away_name'])} ({m['fixture_id']})" for m in rerun)
        rerun_html = f"<br><b>Conviene volver a correr:</b> {names}. {escape(league_ids_note)}"
    return (f"<div class='note'><b>Estado a las {now:%H:%M} (Lima):</b> arbitro anunciado en {n_ref} de {len(matches)} partidos, "
            f"XI confirmado en {n_xi} de {len(matches)}. Volver a correr hoy solo aprovecha el arbitro, que afecta a tarjetas: "
            f"el XI se muestra, pero el modelo todavia no lo recibe en vivo.{rerun_html}</div>")
