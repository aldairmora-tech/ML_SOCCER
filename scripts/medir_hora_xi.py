"""Mide cuanto antes del partido publica la API el arbitro y el XI confirmado.

Consulta la API cada pocos minutos y anota solo los cambios: primer XI probable,
cada cambio de titulares, XI confirmado (metadata 572) y arbitro. La hora de
publicacion no queda en ningun historico, asi que solo se puede medir en vivo.

Solo lee la API y escribe picks_log/xi_timing_<fecha>.jsonl. Se puede reiniciar:
retoma el estado desde el archivo.

Uso:
    python -m scripts.medir_hora_xi --date 2026-11-05 --leagues 636 651 648 5 2286
    python -m scripts.medir_hora_xi --date 2026-11-05 --resumen
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx

from ingest.config import load_settings
from scripts.fixture_calendar import fetch_calendar
from scripts.fixture_status import summarize_fixture
from scripts.lima_day import in_lima_day, utc_dates_for_lima_day

PICKS_LOG_DIR = Path(__file__).resolve().parents[1] / "picks_log"
STARTER_TYPE_ID = 11
FIN_TRAS_INICIO_MIN = 15  # se sigue un poco despues del inicio: algunos partidos confirman tarde


def minutes_to_kickoff(starting_at: str, now: datetime) -> float:
    kickoff = datetime.strptime(starting_at, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    return round((kickoff - now).total_seconds() / 60, 1)


def snapshot(fx: dict) -> dict:
    """Lo que se compara entre consultas. Los titulares van ordenados: el orden de la API no importa."""
    summary = summarize_fixture(fx)
    starters = sorted(x["player_id"] for x in fx.get("lineups") or [] if x.get("type_id") == STARTER_TYPE_ID and x.get("player_id") is not None)
    return {"confirmado": summary["xi_confirmado"], "arbitro": summary["arbitro"], "titulares": starters}


def diff_events(previous: dict | None, current: dict) -> list[str]:
    """Eventos entre dos consultas. Sin consulta previa, solo lo que ya esta publicado."""
    prev = previous or {"confirmado": False, "arbitro": None, "titulares": []}
    events = []
    if current["titulares"] and not prev["titulares"]:
        events.append("xi_publicado")
    elif current["titulares"] != prev["titulares"] and current["titulares"]:
        events.append("xi_cambio")
    if current["confirmado"] and not prev["confirmado"]:
        events.append("xi_confirmado")
    if current["arbitro"] and current["arbitro"] != prev["arbitro"]:
        events.append("arbitro")
    return events


def load_state(path: Path) -> dict[int, dict]:
    state: dict[int, dict] = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            state[row["fixture_id"]] = row["estado"]
    return state


def poll_once(settings, date_str: str, leagues: list[int], path: Path, state: dict[int, dict]) -> tuple[int, float]:
    """Una consulta. Devuelve partidos vistos y minutos hasta el ultimo inicio."""
    dates = sorted(date.fromisoformat(d) for d in utc_dates_for_lima_day(date_str))
    rows = fetch_calendar(settings, dates[0], dates[-1], leagues, include="participants;referees;lineups;metadata")
    now = datetime.now(timezone.utc)
    seen, last = 0, float("-inf")
    with path.open("a", encoding="utf-8") as out:
        for fx in rows:
            if not in_lima_day(fx["starting_at"], date_str):
                continue
            seen += 1
            minutes = minutes_to_kickoff(fx["starting_at"], now)
            last = max(last, minutes)
            current = snapshot(fx)
            events = diff_events(state.get(fx["id"]), current)
            if events:
                out.write(json.dumps({
                    "fixture_id": fx["id"], "league_id": fx.get("league_id"), "partido": fx.get("name"),
                    "hora_utc": f"{now:%Y-%m-%d %H:%M:%S}", "minutos_antes": minutes, "eventos": events, "estado": current,
                }, ensure_ascii=False) + "\n")
                state[fx["id"]] = current
    return seen, last


def summarize(path: Path) -> dict:
    """Minutos antes del inicio del XI confirmado por partido, y cambios del XI probable al confirmado."""
    first_conf: dict[int, float] = {}
    first_ref: dict[int, float] = {}
    probable: dict[int, set] = {}
    final: dict[int, set] = {}
    late = 0
    for line in path.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        fid = row["fixture_id"]
        titulares = set(row["estado"]["titulares"])
        if "xi_publicado" in row["eventos"] and not row["estado"]["confirmado"]:
            probable[fid] = titulares
        if "xi_confirmado" in row["eventos"]:
            first_conf.setdefault(fid, row["minutos_antes"])
            final[fid] = titulares
        if "arbitro" in row["eventos"]:
            first_ref.setdefault(fid, row["minutos_antes"])
        late += row["minutos_antes"] < 0 and "xi_confirmado" in row["eventos"]
    changed = [len(probable[f] - final[f]) for f in final if f in probable and probable[f]]
    values = sorted(first_conf.values())
    return {
        "partidos_con_xi_confirmado": len(values),
        "minutos_antes_min": values[0] if values else None,
        "minutos_antes_mediana": values[len(values) // 2] if values else None,
        "minutos_antes_max": values[-1] if values else None,
        "confirmado_ya_iniciado": late,
        "confirmados_a_60_o_mas": sum(v >= 60 for v in values),
        "confirmados_a_45_o_mas": sum(v >= 45 for v in values),
        "confirmados_a_30_o_mas": sum(v >= 30 for v in values),
        "arbitro_con_datos": len(first_ref),
        "jugadores_que_cambian_de_probable_a_confirmado": changed,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", required=True)
    parser.add_argument("--leagues", nargs="+", type=int)
    parser.add_argument("--cada-min", type=float, default=3.0)
    parser.add_argument("--resumen", action="store_true")
    args = parser.parse_args()
    path = PICKS_LOG_DIR / f"xi_timing_{args.date}.jsonl"
    if args.resumen:
        print(json.dumps(summarize(path), indent=2, ensure_ascii=False))
        return
    if not args.leagues:
        parser.error("--leagues es obligatorio salvo con --resumen")
    settings = load_settings()
    state = load_state(path)
    while True:
        try:
            seen, last = poll_once(settings, args.date, args.leagues, path, state)
            print(f"{datetime.now():%H:%M} partidos={seen} ultimo_inicio_en={last:.0f} min", flush=True)
            if seen and last < -FIN_TRAS_INICIO_MIN:
                return
        except httpx.HTTPError as exc:
            # No se imprime el error completo: la URL lleva el token.
            print(f"{datetime.now():%H:%M} API fallo ({type(exc).__name__})", flush=True)
        time.sleep(timedelta(minutes=args.cada_min).total_seconds())


if __name__ == "__main__":
    main()
