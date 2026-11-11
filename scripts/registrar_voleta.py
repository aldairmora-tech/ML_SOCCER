"""Registra lo que el usuario jugo en una voleta: cuota por pata, casa, hora y stake.

Una pata sin cuota, casa y hora se trata como no jugada. Sin registro, una voleta no cuenta para ganancia.
Solo escribe en picks_log/voletas_<fecha>.json. Vuelve a correr settle_voletas para actualizar la ganancia.

Uso:
    python -m scripts.registrar_voleta --date 2026-11-06 --voleta mix-1 --cuotas 1.60 1.47 --casa 1xbet --hora 12:40 --stake 1
    python -m scripts.registrar_voleta --date 2026-11-06 --voleta mix-1 --cuotas 1.60 1.47 --casa 1xbet --hora 12:40 --total 2.30
"""

from __future__ import annotations

import argparse
import json
import sys
from math import prod
from pathlib import Path

PICKS_LOG_DIR = Path(__file__).resolve().parents[1] / "picks_log"


def registrar(data: dict, voleta_id: str, cuotas: list[float], casa: str, hora: str, stake: float | None = None, total: float | None = None) -> dict:
    voleta = next((v for v in data["voletas"] if v["id"] == voleta_id), None)
    if voleta is None:
        raise ValueError(f"No existe la voleta {voleta_id}. Hay: {[v['id'] for v in data['voletas']]}")
    if len(cuotas) != len(voleta["patas"]):
        raise ValueError(f"La voleta tiene {len(voleta['patas'])} patas y llegaron {len(cuotas)} cuotas")
    if any(c <= 1 for c in cuotas) or (total is not None and total <= 1):
        raise ValueError("Toda cuota debe ser mayor que 1")
    for pata, cuota in zip(voleta["patas"], cuotas):
        pata.update(cuota_jugada=cuota, casa=casa, hora_jugada=hora)
    # La casa puede pagar un total distinto al producto: manda lo que el usuario informa.
    voleta["cuota_total"] = total if total is not None else round(prod(cuotas), 3)
    if stake is not None:
        voleta["stake"] = stake
    return voleta


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", required=True)
    parser.add_argument("--voleta", required=True)
    parser.add_argument("--cuotas", required=True, nargs="+", type=float, help="una por pata, en el orden de la voleta")
    parser.add_argument("--casa", required=True)
    parser.add_argument("--hora", required=True, help="hora de Lima en que se jugo")
    parser.add_argument("--stake", type=float)
    parser.add_argument("--total", type=float, help="cuota total que pago la casa, si difiere del producto")
    args = parser.parse_args()
    path = PICKS_LOG_DIR / f"voletas_{args.date}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    try:
        v = registrar(data, args.voleta, args.cuotas, args.casa, args.hora, args.stake, args.total)
    except ValueError as exc:
        sys.exit(str(exc))
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{v['id']}: cuota total {v['cuota_total']}, stake {v['stake']}, casa {args.casa}, hora {args.hora}")


if __name__ == "__main__":
    main()
