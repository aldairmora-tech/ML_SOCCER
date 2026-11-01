"""Probabilidad implicita des-vigorizada (PROMPT~1.MD), 3 metodos. Todas
las funciones toman una lista de probabilidades CRUDAS (`1/odds` para cada
resultado, sin normalizar -- suman mas de 1 por el margen del bookmaker,
el "overround") y devuelven probabilidades justas que suman exactamente 1.

**Multiplicativo**: normalizacion proporcional simple, reparte el margen
en proporcion a cada probabilidad cruda.

**Shin (1992/1993)**: modela una fraccion `z` de apostadores informados;
resuelve `z` tal que las probabilidades ajustadas sumen 1. Requiere
resolver `z` numericamente (no hay forma cerrada para 3+ resultados) --
biseccion, unica raiz en `[0, 1)` porque la suma es estrictamente
decreciente en `z` en ese rango.

**Potencia**: encuentra el exponente `k` tal que `sum(p_i^k) = 1`, y
devuelve `p_i^k`. Tambien biseccion (monotono en `k` para probabilidades
en `(0,1)`).
"""

from __future__ import annotations

import math


def devig_multiplicative(raw_probs: list[float]) -> list[float]:
    total = sum(raw_probs)
    return [p / total for p in raw_probs]


def devig_power(raw_probs: list[float], tol: float = 1e-10, max_iter: int = 200) -> list[float]:
    def total_at(k: float) -> float:
        return sum(p**k for p in raw_probs)

    if total_at(1.0) <= 1.0 + tol:
        return list(raw_probs)  # sin overround (o subround) -- no hay nada que corregir

    lo, hi = 1.0, 2.0
    while total_at(hi) > 1.0:
        hi *= 2
        if hi > 1e6:
            raise ValueError("devig_power no convergio -- probabilidades crudas fuera de rango esperado")

    for _ in range(max_iter):
        mid = (lo + hi) / 2
        if total_at(mid) > 1.0:
            lo = mid
        else:
            hi = mid
        if hi - lo < tol:
            break

    k = (lo + hi) / 2
    return [p**k for p in raw_probs]


def _shin_probs_for_z(raw_probs: list[float], overround: float, z: float) -> list[float]:
    if z <= 0.0:
        return [p / overround for p in raw_probs]
    return [
        (math.sqrt(z * z + 4 * (1 - z) * p * p / overround) - z) / (2 * (1 - z))
        for p in raw_probs
    ]


def devig_shin(raw_probs: list[float], tol: float = 1e-10, max_iter: int = 200) -> list[float]:
    overround = sum(raw_probs)
    if overround <= 1.0 + tol:
        return list(raw_probs)  # sin overround -- no hay nada que corregir

    def total_at(z: float) -> float:
        return sum(_shin_probs_for_z(raw_probs, overround, z))

    lo, hi = 0.0, 0.999999
    # total_at es estrictamente decreciente en z para overround > 1 -- si el
    # limite superior no alcanza (mercados con overround extremo), no hay
    # solucion valida de Shin y se avisa en vez de devolver un numero falso.
    if total_at(hi) > 1.0:
        raise ValueError("devig_shin no convergio -- overround demasiado alto para el rango de z soportado")

    for _ in range(max_iter):
        mid = (lo + hi) / 2
        if total_at(mid) > 1.0:
            lo = mid
        else:
            hi = mid
        if hi - lo < tol:
            break

    z = (lo + hi) / 2
    return _shin_probs_for_z(raw_probs, overround, z)
