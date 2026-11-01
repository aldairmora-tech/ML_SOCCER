"""Calibracion final (Fase 4, paso 5, PROMPT~1.MD linea 140): isotonica o
Platt, ajustada en un bloque de validacion temporal SEPARADO del bloque de
test -- nunca se ajusta y se evalua sobre las mismas filas. Si calibrar
cada linea por separado rompe la monotonia entre lineas de un mismo
partido (P(>0.5) >= P(>1.5) >= ...), se proyecta al vector monotono mas
cercano (PAVA / isotonic regression sobre el EJE de lineas, no sobre
probabilidad-vs-resultado).

Dos calibradores distintos, mismo contrato:
    - "isotonic": regresion isotonica (no parametrica, sklearn) de
      probabilidad predicha -> tasa real observada.
    - "platt": escala logistica de 2 parametros (a, b) sobre el logit de
      la probabilidad predicha -- mas rigida, menos propensa a sobreajustar
      con poca muestra de validacion que la isotonica.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression

_EPS = 1e-6


def _logit(p: float) -> float:
    p = min(max(p, _EPS), 1.0 - _EPS)
    return math.log(p / (1.0 - p))


def _sigmoid(x: float) -> float:
    return 1.0 / (1.0 + math.exp(-x))


class LineCalibrator:
    """Calibra las probabilidades predichas de UNA linea de UN mercado.

    ``fit`` se llama SOLO con el bloque de validacion (nunca con el mismo
    bloque que despues se evalua); ``calibrate`` se aplica al bloque de
    test, disjunto en el tiempo.
    """

    def __init__(self, method: str = "isotonic"):
        if method not in ("isotonic", "platt"):
            raise ValueError(f"method debe ser 'isotonic' o 'platt', recibido: {method}")
        self.method = method
        self._isotonic: IsotonicRegression | None = None
        self._platt: LogisticRegression | None = None

    def fit(self, probs: list[float], outcomes: list[bool]) -> None:
        y = np.array([1.0 if o else 0.0 for o in outcomes])
        if self.method == "isotonic":
            self._isotonic = IsotonicRegression(y_min=0.0, y_max=1.0, out_of_bounds="clip")
            self._isotonic.fit(np.array(probs), y)
        else:
            x = np.array([_logit(p) for p in probs]).reshape(-1, 1)
            self._platt = LogisticRegression()
            self._platt.fit(x, y)

    def calibrate(self, probs: list[float]) -> list[float]:
        if self.method == "isotonic":
            if self._isotonic is None:
                raise RuntimeError("LineCalibrator.fit() debe llamarse antes de calibrate()")
            out = self._isotonic.predict(np.array(probs))
            return [min(1.0, max(0.0, float(p))) for p in out]
        if self._platt is None:
            raise RuntimeError("LineCalibrator.fit() debe llamarse antes de calibrate()")
        x = np.array([_logit(p) for p in probs]).reshape(-1, 1)
        out = self._platt.predict_proba(x)[:, 1]
        return [min(1.0, max(0.0, float(p))) for p in out]

    def calibrate_one(self, p: float) -> float:
        return self.calibrate([p])[0]


def enforce_monotonic_line_probs(line_probs: dict[float, float]) -> dict[float, float]:
    """Proyecta un vector linea->probabilidad al vector NO CRECIENTE (en
    orden de linea ascendente) mas cercano en L2, via regresion isotonica
    (PAVA) -- exactamente el "requisito duro" del brief (P(>0.5) >= P(>1.5)
    >= ...), aplicado DESPUES de calibrar cada linea por separado (lo que
    puede romper la relacion entre lineas aunque cada calibracion individual
    sea correcta).

    Si el vector ya es monotono, la proyeccion lo deja intacto (PAVA es
    identidad sobre una secuencia ya valida).
    """
    ordered_lines = sorted(line_probs.keys())
    values = np.array([line_probs[l] for l in ordered_lines])
    iso = IsotonicRegression(y_min=0.0, y_max=1.0, increasing=False, out_of_bounds="clip")
    x = np.arange(len(values))
    projected = iso.fit_transform(x, values)
    return {line: float(p) for line, p in zip(ordered_lines, projected)}


def calibrate_line_vector(
    raw_probs: dict[float, float],
    calibrators: dict[float, LineCalibrator],
) -> dict[float, float]:
    """Calibra cada linea con su propio `LineCalibrator` y despues fuerza
    la monotonia entre lineas del resultado. Lineas sin calibrador propio
    en ``calibrators`` se dejan sin calibrar (solo entran a la proyeccion
    de monotonia junto con las demas)."""
    calibrated = {}
    for line, p in raw_probs.items():
        cal = calibrators.get(line)
        calibrated[line] = cal.calibrate_one(p) if cal is not None else p
    return enforce_monotonic_line_probs(calibrated)
