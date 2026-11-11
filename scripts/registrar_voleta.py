"""Registra lo que el usuario jugo en una voleta, en un solo paso.

Basta la cuota total que muestra la casa. Las cuotas por pata son opcionales: si llegan, se guarda cada una y la ganancia
usa el total informado o, si no hay, su producto. Sin --hora se guarda la hora de Lima del registro y se marca como tal,
para no hacerla pasar por la hora en que se jugo.

Una voleta queda en uno de tres estados: registrada (jugada=True, con cuota), no jugada (jugada=False, el usuario dijo que
no la jugo) o sin registro (jugada ausente). Solo las registradas cuentan para ganancia real y para la comparacion con el
cierre. --pendientes lista las que siguen sin registro, para pedirlas.

Solo escribe en picks_log/voletas_<fecha>.json. Vuelve a correr settle_voletas para actualizar la ganancia.

Uso:
    python -m scripts.registrar_voleta --date 2026-11-08 --voleta 8-1 --total 2.05          # casa 1xbet por defecto
    python -m scripts.registrar_voleta --date 2026-11-08 --voleta 8-1 --cuotas 1.40 1.47 --casa 1xbet --hora 12:40 --stake 5
    python -m scripts.registrar_voleta --date 2026-11-08 --voleta 8-2 --no-jugo
    python -m scripts.registrar_voleta --pendientes --desde 2026-11-09
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from math import prod
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.lima_day import LIMA_OFFSET

PICKS_LOG_DIR = Path(__file__).resolve().parents[1] / "picks_log"
CASA_USUARIO = "1xbet"  # el usuario juega sus voletas en 1xbet (dicho el 2026-11-11)
ARCHIVO_FECHA = re.compile(r"^voletas_(\d{4}-\d{2}-\d{2})\.json$")


def hora_lima_ahora() -> str:
    return (datetime.now(timezone.utc) + LIMA_OFFSET).strftime("%H:%M")


def _buscar(data: dict, voleta_id: str) -> dict:
    voleta = next((v for v in data["voletas"] if v["id"] == voleta_id), None)
    if voleta is None:
        raise ValueError(f"No existe la voleta {voleta_id}. Hay: {[v['id'] for v in data['voletas']]}")
    return voleta


def registrar(data: dict, voleta_id: str, cuotas: list[float] | None, casa: str, hora: str | None = None,
              stake: float | None = None, total: float | None = None, ahora: str | None = None) -> dict:
    voleta = _buscar(data, voleta_id)
    if not cuotas and total is None:
        raise ValueError("Falta la cuota: pasa --total (la que muestra la casa) o --cuotas una por pata")
    if cuotas and len(cuotas) != len(voleta["patas"]):
        raise ValueError(f"La voleta tiene {len(voleta['patas'])} patas y llegaron {len(cuotas)} cuotas")
    if any(c <= 1 for c in cuotas or []) or (total is not None and total <= 1):
        raise ValueError("Toda cuota debe ser mayor que 1")
    if not casa:
        raise ValueError("Falta la casa")
    hora_auto = hora is None
    hora = hora or ahora or hora_lima_ahora()
    for i, pata in enumerate(voleta["patas"]):
        pata.update(cuota_jugada=cuotas[i] if cuotas else None, casa=casa, hora_jugada=hora)
    # La casa puede pagar un total distinto al producto: manda lo que el usuario informa.
    voleta["cuota_total"] = total if total is not None else round(prod(cuotas), 3)
    voleta.update(jugada=True, casa=casa, hora_jugada=hora, hora_es_registro=hora_auto)
    if stake is not None:
        voleta["stake"] = stake
    return voleta


def marcar_no_jugada(data: dict, voleta_id: str) -> dict:
    voleta = _buscar(data, voleta_id)
    for pata in voleta["patas"]:
        pata.update(cuota_jugada=None, casa=None, hora_jugada=None)
    voleta.update(cuota_total=None, jugada=False, casa=None, hora_jugada=None, hora_es_registro=None)
    return voleta


def pendientes(directorio: Path, desde: str | None = None) -> list[tuple[str, str, str | None]]:
    """(fecha, id, liga) de las voletas finales sin registro ni marca de no jugada."""
    out = []
    for path in sorted(directorio.glob("voletas_*.json")):
        m = ARCHIVO_FECHA.match(path.name)
        if not m or (desde and m.group(1) < desde):
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        for v in data.get("voletas", []):
            if v.get("jugada") is None and not v.get("cuota_total"):
                out.append((m.group(1), v["id"], v.get("liga")))
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--date")
    parser.add_argument("--voleta")
    parser.add_argument("--total", type=float, help="cuota total que muestra la casa; basta con esta")
    parser.add_argument("--cuotas", nargs="+", type=float, help="opcional: una por pata, en el orden de la voleta")
    parser.add_argument("--casa", default=CASA_USUARIO, help=f"casa donde se jugo (por defecto {CASA_USUARIO})")
    parser.add_argument("--hora", help="hora de Lima en que se jugo; sin ella se guarda la hora del registro")
    parser.add_argument("--stake", type=float)
    parser.add_argument("--no-jugo", action="store_true", help="el usuario no jugo esta voleta")
    parser.add_argument("--pendientes", action="store_true", help="lista voletas finales sin registro")
    parser.add_argument("--desde", help="con --pendientes: primera fecha a revisar")
    args = parser.parse_args()

    if args.pendientes:
        faltan = pendientes(PICKS_LOG_DIR, args.desde)
        for fecha, vid, liga in faltan:
            print(f"{fecha}  {vid}  {liga or ''}")
        print(f"{len(faltan)} voletas sin registro" + (f" desde {args.desde}" if args.desde else ""))
        return
    if not args.date or not args.voleta:
        sys.exit("Faltan --date y --voleta")
    path = PICKS_LOG_DIR / f"voletas_{args.date}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    try:
        if args.no_jugo:
            v = marcar_no_jugada(data, args.voleta)
        else:
            v = registrar(data, args.voleta, args.cuotas, args.casa, args.hora, args.stake, args.total)
    except ValueError as exc:
        sys.exit(str(exc))
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.no_jugo:
        print(f"{v['id']}: marcada como no jugada")
    else:
        hora = f"{v['hora_jugada']} (hora del registro)" if v["hora_es_registro"] else v["hora_jugada"]
        print(f"{v['id']}: cuota total {v['cuota_total']}, stake {v.get('stake')}, casa {v['casa']}, hora {hora}")


if __name__ == "__main__":
    main()
