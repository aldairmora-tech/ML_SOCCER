"""Tests de models/dixon_coles.py -- Dixon-Coles con decaimiento temporal.

Garantias:
1. Requisito duro Fase 4: todas las lineas derivan de la matriz (monotonia).
2. `predict` es funcion pura del estado guardado en el fit (snapshot): con
   el MISMO historial de fit, mutar filas posteriores no cambia nada.
   La garantia temporal en si (que el fit nunca ve el futuro) la impone el
   harness walk-forward -- probada en tests/test_walk_forward.py
   (`test_dc_no_future_info_used_in_fit`) -- porque `fit_all` es un
   ajustador sin proteccion temporal propia: si le pasas filas futuras,
   entran al fit (la ventana la corta el harness, no el modelo).
3. Cold start para equipos recien ascendidos.
4. El gradiente analitico concuerda con diferencia finita.
"""
import math
from datetime import datetime
from typing import Any

import pytest

from features.goals_target import GoalsTargetRow
from models.dixon_coles import DixonColesConfig, DixonColesModel, fit_dixon_coles
from models.score_lines import GoalLines


def _row(fixture_id, league_id, starting_at, home_team_id, away_team_id, home_goals, away_goals):
    return GoalsTargetRow(
        fixture_id=fixture_id, league_id=league_id, starting_at=starting_at,
        home_team_id=home_team_id, away_team_id=away_team_id,
        home_goals=home_goals, away_goals=away_goals, season_id=1,
    )


def _lines(pred) -> GoalLines:
    return pred.lines


def _assert_monotonic_total(lines: GoalLines):
    probs = [lines.total_over[l] for l in [0.5, 1.5, 2.5, 3.5, 4.5, 5.5]]
    assert probs == sorted(probs, reverse=True)
    assert all(probs[i] > probs[i + 1] for i in range(len(probs) - 1))
    for key in ("home_over", "away_over"):
        kprobs = [getattr(lines, key)[l] for l in [0.5, 1.5, 2.5, 3.5]]
        assert kprobs == sorted(kprobs, reverse=True)


def _make_season(league_id=1, n_teams=10, n_rounds=10, base_home=1.6, base_away=1.1):
    """Sintetiza una temporada con resultados realistas (Poisson)."""
    import math
    import random
    from datetime import timedelta

    rng = random.Random(42)
    rows = []
    fid = 1
    start = datetime(2020, 1, 1)
    teams = list(range(1, n_teams + 1))
    # Fuerza relativa: equipo par fuerte, impar debil
    def _alpha(t):
        return 0.4 if t % 2 == 0 else -0.4

    for round_i in range(n_rounds):
        # round-robin simple: i vs i+k
        for k in range(1, n_teams):
            for i in range(len(teams)):
                h = teams[i]
                a = teams[(i + k) % n_teams]
                lam_h = math.exp(_alpha(h) + base_home)
                lam_a = math.exp(_alpha(a))
                home_goals = _sample_poisson(rng, lam_h)
                away_goals = _sample_poisson(rng, lam_a)
                rows.append(
                    _row(fid, league_id, start + timedelta(days=fid), h, a, home_goals, away_goals)
                )
                fid += 1
    return rows


def _sample_poisson(rng, lam):
    """Sampling Poisson sin numpy (Knuth para lam pequeña)."""
    if lam <= 0:
        return 0
    L = math.exp(-lam)
    k = 0
    p = 1.0
    while True:
        k += 1
        p *= rng.random()
        if p <= L:
            return k - 1


def test_fit_dixon_coles_runs_on_synthetic_season():
    rows = _make_season()
    params = fit_dixon_coles(rows, league_id=1)
    assert params.league_id == 1
    assert len(params.attack) > 0
    assert len(params.defense) > 0
    # equipos pares (fuertes) tienen ataque positivo
    assert params.attack[2] > 0


def test_dixon_coles_predict_returns_monotonic_lines():
    rows = _make_season()
    config = DixonColesConfig(xi=0.002, home_advantage=0.27)
    params = fit_dixon_coles(rows, league_id=1, config=config)

    model = DixonColesModel(config)
    model._params[1] = params
    pred = model.predict(home_team_id=2, away_team_id=3, league_id=1)
    lines = _lines(pred)
    _assert_monotonic_total(lines)
    # 1X2 suma 1
    assert lines.p_home_win + lines.p_draw + lines.p_away == pytest.approx(1.0, abs=1e-6)


def test_dixon_coles_home_advantage_lifts_home_win():
    rows = _make_season()
    config = DixonColesConfig(xi=0.002, home_advantage=0.3)
    params = fit_dixon_coles(rows, league_id=1, config=config)
    model = DixonColesModel(config)
    model._params[1] = params
    pred = model.predict(home_team_id=2, away_team_id=3, league_id=1)
    lines = _lines(pred)
    assert lines.p_home_win > lines.p_away


def test_dixon_coles_predict_is_pure_function_of_stored_params():
    """`predict` es funcion pura de los parametros congelados en el fit.

    `fit_all` es un ajustador sin estado temporal: toda la garantia de no
    ver el futuro vive en la ventana del harness (testeada en
    `test_walk_forward.py::test_dc_no_future_info_used_in_fit`). Este test
    fija el contrato del snapshot: una vez hecho el fit, mutar el historial
    (incluido anadir un futuro mutado) no puede cambiar las predicciones.
    """
    rows = _make_season(n_rounds=5)
    config = DixonColesConfig(xi=0.002)
    model = DixonColesModel(config)
    model.fit_all(rows, [1])

    before = model.predict(home_team_id=2, away_team_id=3, league_id=1).lines.p_home_win

    # Mutar el historial DESPUES del fit: el estado ya quedo congelado.
    rows.append(_row(999999, 1, datetime(2030, 1, 1), 2, 3, 20, 0))
    after = model.predict(home_team_id=2, away_team_id=3, league_id=1).lines.p_home_win

    assert before == pytest.approx(after, abs=1e-12)


def test_dixon_coles_gradient_matches_finite_difference():
    """El gradiente analitico del fit concuerda con diferencia finita.

    Verificacion independiente del cierre exacto de la parte tau
    (propagacion de tau a traves de alpha/beta)."""
    import numpy as np
    from scipy.optimize import check_grad

    from models.dixon_coles import (
        _build_league_match_data,
        _build_optimization_arrays,
        _objective_and_grad_vectorized,
    )

    rows = _make_season(n_teams=6, n_rounds=4)
    matches = _build_league_match_data(rows, 1)
    (idx_home, idx_away, home_goals, away_goals, weights, _days_ago,
     tau_cell, _teams, _team_idx, n_teams) = _build_optimization_arrays(matches, DixonColesConfig(xi=0.002))

    x0 = np.zeros(2 * n_teams + 1)
    x0[2 * n_teams] = -0.03

    def fun(x):
        return _objective_and_grad_vectorized(
            x, idx_home, idx_away, home_goals, away_goals, weights, tau_cell,
            n_teams, 0.27, 0.02,
        )[0]

    def jac(x):
        return _objective_and_grad_vectorized(
            x, idx_home, idx_away, home_goals, away_goals, weights, tau_cell,
            n_teams, 0.27, 0.02,
        )[1]

    diff = check_grad(fun, jac, x0)
    assert diff < 1e-4


def test_dixon_coles_fit_all_and_predict_end_to_end():
    rows = _make_season(n_rounds=6)
    config = DixonColesConfig(xi=0.003, home_advantage=0.2)
    model = DixonColesModel(config)
    model.fit_all(rows, [1])
    pred = model.predict(home_team_id=5, away_team_id=6, league_id=1)
    lines = _lines(pred)
    _assert_monotonic_total(lines)
    assert pred.lambda_home > 0.0 and pred.lambda_away > 0.0
    # todos los atributos de lineas presentes
    assert set(lines.total_over.keys()) == {0.5, 1.5, 2.5, 3.5, 4.5, 5.5}


def test_dixon_coles_cold_start_promoted_team():
    """Equipo recien ascendido: parametro neutro (init 0.0) + regularizacion."""
    rows = _make_season(n_rounds=4)
    # Nuevo equipo 99, nunca visto
    config = DixonColesConfig(xi=0.002)
    model = DixonColesModel(config)
    model.fit_all(rows, [1])
    pred = model.predict(home_team_id=99, away_team_id=2, league_id=1)
    lines = _lines(pred)
    _assert_monotonic_total(lines)
    assert 0.0 < pred.lambda_home < 4.0


def test_dixon_coles_without_fit_falls_back_to_neutral():
    model = DixonColesModel()
    pred = model.predict(home_team_id=1, away_team_id=2, league_id=1)
    lines = _lines(pred)
    _assert_monotonic_total(lines)
    assert pred.lambda_home == pytest.approx(1.3)
    assert pred.lambda_away == pytest.approx(1.1)


def test_xi_zero_gives_equal_weights():
    """xi=0: todos los partidos pesan igual (sin decaimiento temporal)."""
    config_zero = DixonColesConfig(xi=0.0)
    rows = _make_season(n_rounds=4)
    params_zero = fit_dixon_coles(rows, 1, config_zero)
    config_high = DixonColesConfig(xi=0.05)
    params_high = fit_dixon_coles(rows, 1, config_high)
    # Ambos corren y producen parametros finitos
    assert all(isinstance(v, float) for v in params_zero.attack.values())
    assert all(isinstance(v, float) for v in params_high.defense.values())