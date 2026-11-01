"""Tests de scripts/backtest_asian_handicap.py: parseo de los formatos de
linea, convencion de signo por casa, liquidacion (cuartos de linea y
devolucion) y la distribucion de diferencia de goles."""

import pytest

from scripts.backtest_asian_handicap import (
    detect_conventions,
    expected_profit,
    goal_diff_distribution,
    normalize_quote,
    parse_handicap,
    settle,
)


@pytest.mark.parametrize("raw,expected", [
    ("-0.25", -0.25), ("+1", 1.0), ("0", 0.0), ("+-0", 0.0),
    ("-0/0.5", -0.25), ("+0/0.5", 0.25), ("0, 0.5", 0.25), ("+0,-0.5", -0.25),
    ("-1.5/2", -1.75), ("+0.0/-0.5", -0.25), ("0, -0.5", -0.25),
])
def test_parse_handicap(raw, expected):
    assert parse_handicap(raw) == pytest.approx(expected)


@pytest.mark.parametrize("raw", [None, "-", "+", "0-0.5"])
def test_parse_handicap_unparseable(raw):
    assert parse_handicap(raw) is None


def test_normalize_quote_conventions():
    # local: igual en ambas convenciones
    assert normalize_quote("Home", -0.5, "home") == ("home", -0.5)
    assert normalize_quote("1", -0.5, "own") == ("home", -0.5)
    # visitante: "home" = handicap del local; "own" = el suyo
    assert normalize_quote("Away", -0.5, "home") == ("away", -0.5)
    assert normalize_quote("2", +0.5, "own") == ("away", -0.5)
    assert normalize_quote("X", 0.0, "home") is None


def test_detect_conventions_per_bookmaker():
    quotes = {}
    for i in range(60):
        # casa 1: "home" (fila Away con el mismo handicap del local)
        quotes[(i, 1, 2024)] = {("Home", -0.5): 1.95, ("Away", -0.5): 1.95, ("Home", -1.0): 2.6, ("Away", -1.0): 1.55}
        # casa 2: "own" (fila Away con su propio handicap)
        quotes[(i, 2, 2024)] = {("Home", -0.5): 1.95, ("Away", 0.5): 1.95, ("Home", -1.0): 2.6, ("Away", 1.0): 1.55}
    conv = detect_conventions(quotes)
    assert conv[(1, "Home/Away", 2024)] == "home"
    assert conv[(2, "Home/Away", 2024)] == "own"


def test_detect_conventions_needs_enough_pairs():
    quotes = {(i, 1, 2024): {("Home", -0.5): 1.95, ("Away", -0.5): 1.95} for i in range(10)}
    assert detect_conventions(quotes) == {}


@pytest.mark.parametrize("diff,h,side,expected", [
    (1, -0.5, "home", 1.0),     # local -0.5 gana 1-0
    (0, -0.5, "home", -1.0),
    (0, 0.0, "home", 0.0),      # devolucion
    (1, -1.0, "home", 0.0),     # devolucion a -1
    (1, -0.75, "home", 0.5),    # mitad -0.5 gana, mitad -1 devuelve
    (0, -0.25, "home", -0.5),   # mitad 0 devuelve, mitad -0.5 pierde
    (0, -0.25, "away", 0.5),    # visitante +0.25 con empate: mitad gana, mitad devuelve
    (-1, 0.5, "away", 1.0),     # handicap del local +0.5 -> visitante -0.5, gana 0-1
    (0, 0.5, "away", -1.0),
])
def test_settle(diff, h, side, expected):
    assert settle(diff, h, side, odds=2.0) == pytest.approx(expected)


def test_distribution_sums_to_one_and_ev_of_fair_line():
    dist = goal_diff_distribution(1.4, 1.1)
    assert sum(dist.values()) == pytest.approx(1.0)
    p_home = sum(p for d, p in dist.items() if d > 0)
    assert expected_profit(dist, -0.5, "home", 1 / p_home) == pytest.approx(0.0, abs=1e-12)


def test_distribution_tau_only_touches_low_scores():
    single = goal_diff_distribution(1.4, 1.1, rho=-0.1, tau_applications=1)
    none = goal_diff_distribution(1.4, 1.1, rho=0.0)
    # rho<0 sube los empates 0-0/1-1 respecto de Poisson independiente
    assert single[0] > none[0]
    assert goal_diff_distribution(1.4, 1.1, rho=-0.1)[0] > single[0]  # produccion = tau 2 veces
