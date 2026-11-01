"""Metricas para evaluacion de probabilidades binarias: log-loss, Brier,
ECE (error de calibracion esperado). Uso compartido por el harness
walk-forward de Fase 4 (los pasos 3-5 de Fase 5 agregaran AUC y los
diagramas de fiabilidad, PROMPT~1.MD linea 147).
"""
from __future__ import annotations

import math


def log_loss(p: float, outcome: bool) -> float:
    p = min(max(p, 1e-15), 1.0 - 1e-15)
    y = 1.0 if outcome else 0.0
    return -(y * math.log(p) + (1.0 - y) * math.log(1.0 - p))


def brier(p: float, outcome: bool) -> float:
    y = 1.0 if outcome else 0.0
    return (p - y) ** 2


def ece(probabilities: list[float], outcomes: list[bool], n_bins: int = 10) -> float:
    """Expected Calibration Error: |media(p) - media(y)| ponderado por
    bucket, con media de p DENTRO del bucket como referencia (misma
    definicion que la ECE de Fase 3, `scripts/phase3_market_method_comparison.py`
    -- ver reports/18, nota metodologica: NO usar el punto medio del bucket).
    """
    if not probabilities:
        return 0.0
    bins: dict[int, list[tuple[float, float]]] = {}
    for p, y in zip(probabilities, outcomes):
        idx = min(n_bins - 1, int(p * n_bins))
        bins.setdefault(idx, []).append((p, 1.0 if y else 0.0))

    n = len(probabilities)
    total = 0.0
    for idx, items in bins.items():
        n_bin = len(items)
        avg_p = sum(p for p, _ in items) / n_bin
        avg_y = sum(y for _, y in items) / n_bin
        total += (n_bin / n) * abs(avg_p - avg_y)
    return total


def roc_auc(probabilities: list[float], outcomes: list[bool]) -> float:
    """AUC via el estadistico de Mann-Whitney U (equivalente exacto a
    integrar la curva ROC, con el promedio de rangos estandar para
    empates -- mismo resultado que `sklearn.metrics.roc_auc_score`,
    verificado en tests/test_metrics.py).

    Lanza ValueError si falta alguna de las dos clases (AUC no esta
    definido sin al menos un positivo y un negativo) o si la entrada esta
    vacia -- nunca devuelve un 0.5 inventado para tapar el caso degenerado.
    """
    n = len(probabilities)
    if n == 0:
        raise ValueError("probabilities/outcomes no pueden estar vacios")
    n_pos = sum(1 for o in outcomes if o)
    n_neg = n - n_pos
    if n_pos == 0 or n_neg == 0:
        raise ValueError("AUC no esta definido sin ejemplos de ambas clases")

    # rango promedio (1-indexado) por valor de probabilidad, con empates
    # resueltos por el promedio de las posiciones que ocupan (regla
    # estandar de Mann-Whitney con empates).
    order = sorted(range(n), key=lambda i: probabilities[i])
    ranks = [0.0] * n
    i = 0
    while i < n:
        j = i
        while j < n and probabilities[order[j]] == probabilities[order[i]]:
            j += 1
        avg_rank = (i + 1 + j) / 2.0  # posiciones (i+1)..j, 1-indexadas
        for k in range(i, j):
            ranks[order[k]] = avg_rank
        i = j

    sum_ranks_pos = sum(ranks[i] for i in range(n) if outcomes[i])
    u_statistic = sum_ranks_pos - n_pos * (n_pos + 1) / 2.0
    return u_statistic / (n_pos * n_neg)


def aggregate_metrics(
    probabilities: list[float],
    outcomes: list[bool],
) -> dict[str, float | None]:
    """Metricas agregadas de una lista de predicciones binarias.

    ``auc`` es None cuando falta alguna de las dos clases en la muestra
    (AUC no esta definido en ese caso) -- nunca un 0.5 inventado.
    """
    ll = sum(log_loss(p, y) for p, y in zip(probabilities, outcomes)) / len(probabilities)
    br = sum(brier(p, y) for p, y in zip(probabilities, outcomes)) / len(probabilities)
    try:
        auc = roc_auc(probabilities, outcomes)
    except ValueError:
        auc = None
    return {
        "log_loss": ll,
        "brier": br,
        "auc": auc,
        "ece": ece(probabilities, outcomes),
    }