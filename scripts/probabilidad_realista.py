"""Probabilidad realista de una pata: modelo y mercado combinados con los coeficientes de scripts/experiment_combinadas_liga.py.

Metodo C4: bajo log-loss frente al modelo en 3 ventanas y su sesgo quedo bajo 2 puntos. Medido en totales de goles, corners, tarjetas Under y
ambos no marcan. Otros mercados usan la mezcla fija 0.25 modelo + 0.75 mercado, sin medicion propia. Corrige lo que se le muestra al usuario, no crea ganancia.
Sin mercado devuelve None: no hay correccion medida y no se inventa.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

PERFIL_PATH = Path(__file__).resolve().parents[1] / "picks_log" / "perfil_ligas_voleta.json"
FAMILIA = {("goals_total", "under"): "goles_under", ("goals_total", "over"): "goles_over", ("btts", "no"): "ambos_no",
           ("corners_total", "over"): "corners_over", ("corners_total", "under"): "corners_under", ("cards_total", "under"): "tarjetas_under"}


def cargar_perfil() -> dict:
    return json.loads(PERFIL_PATH.read_text(encoding="utf-8")) if PERFIL_PATH.exists() else {}


def _logit(p: float) -> float:
    p = min(max(p, 0.0001), 0.9999)
    return math.log(p / (1 - p))


def probabilidad_realista(mercado: str, seleccion: str, p_modelo: float, p_mercado: float | None, perfil: dict) -> float | None:
    if p_mercado is None or not 0 < p_mercado < 1:
        return None
    coef = perfil.get("coeficientes_c4", {}).get(FAMILIA.get((mercado, seleccion)))
    if not coef:
        return round(0.25 * p_modelo + 0.75 * p_mercado, 4)
    z = coef["intercepto"] + coef["modelo"] * _logit(p_modelo) + coef["mercado"] * _logit(p_mercado)
    return round(1 / (1 + math.exp(-z)), 4)
