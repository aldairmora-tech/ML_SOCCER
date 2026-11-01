"""Estimador de dispersion NB2 por metodo de momentos, walk-forward (Fase
4, paso 3): dado un vector de valores reales `y` y las medias condicionales
predichas `mu` (del modelo LightGBM, ajustado SOLO con datos <= T), estima
``alpha`` tal que Var(Y|mu) = mu + alpha*mu^2 (parametrizacion NB2 de
`models/count_lines.py`).

Metodo de momentos: E[(Y-mu)^2 - mu] = alpha * E[mu^2] (tomando esperanza
de ambos lados de la definicion de varianza condicional). Se estima con el
promedio muestral de los residuos DE LA VENTANA DE ENTRENAMIENTO (nunca del
bloque a predecir -- ver `models/count_model.py`).

No es un ajuste de maxima verosimilitud (mas caro, mas parametros a
converger por liga y ventana) -- es la aproximacion estandar y barata para
este uso: un unico escalar por liga y ventana, reestimado en cada paso del
walk-forward igual que `xi`/`home_advantage` en Dixon-Coles.
"""

from __future__ import annotations


def estimate_alpha_method_of_moments(y: list[float], mu: list[float]) -> float:
    """alpha = mean((y-mu)^2 - mu) / mean(mu^2), clampeado a >= 0 (NB2 no
    admite dispersion negativa -- si la muestra esta subdispersa respecto a
    Poisson, el modelo correcto ahi es Poisson puro, alpha=0, no una NB con
    parametro invalido)."""
    if not y or not mu:
        raise ValueError("y y mu no pueden estar vacios")
    if len(y) != len(mu):
        raise ValueError(f"y y mu deben tener el mismo largo: {len(y)} vs {len(mu)}")

    n = len(y)
    numerator = sum((yi - mui) ** 2 - mui for yi, mui in zip(y, mu)) / n
    denominator = sum(mui ** 2 for mui in mu) / n
    if denominator <= 0.0:
        return 0.0
    alpha = numerator / denominator
    return max(0.0, alpha)
