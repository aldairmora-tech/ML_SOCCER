"""Tests de models/walk_forward.py -- harness temporal de Fase 4.

Garantias del harness:
1. Jamas KFold aleatorio: split estrictamente temporal.
2. Los records de cada modelo mantienen monotonia (requisito duro).
3. La comparacion contra el mercado usa la disciplina de
   backtest.evaluation_set.assert_same_evaluation_set.
4. Dixon-Coles no usa informacion futura en su fit (test de mutacion).
"""
import math
from datetime import datetime

import pytest

from features.goals_target import GoalsTargetRow
from models.dixon_coles import DixonColesConfig
from models.walk_forward import (
    compare_models,
    evaluate_1x2,
    evaluate_by_line,
    prediction_records_baselines,
    prediction_records_dc,
    prediction_records_market,
)


def _row(fixture_id, league_id, starting_at, home, away, hg, ag):
    return GoalsTargetRow(
        fixture_id=fixture_id, league_id=league_id, starting_at=starting_at,
        home_team_id=home, away_team_id=away,
        home_goals=hg, away_goals=ag, season_id=1,
    )


def _make_rows(n=300, league_id=1, seed=7):
    """Serie temporal simple (cada equipo anota mas que el anterior)."""
    import math
    import random
    from datetime import timedelta

    rng = random.Random(seed)
    start = datetime(2020, 1, 1)
    rows = []
    for i in range(n):
        fid = i + 1
        date = start + timedelta(days=i)
        home = (i % 14) + 1
        away = (i % 14 + 5) % 14 + 1
        if abs(home - away) < 1:
            away = away % 14 + 1
        lam_h = 1.0 + (home % 5) * 0.2
        lam_a = 1.0 + (away % 5) * 0.1
        hg = _sample_poisson(rng, lam_h)
        ag = _sample_poisson(rng, lam_a)
        rows.append(_row(fid, league_id, date, home, away, hg, ag))
    return rows


def _sample_poisson(rng, lam):
    if lam <= 0:
        return 0
    L = math.exp(-lam)
    k, p = 0, 1.0
    while True:
        k += 1
        p *= rng.random()
        if p <= L:
            return k - 1


def test_walk_forward_records_have_monotonic_lines():
    rows = _make_rows(n=400)
    lb_recs = prediction_records_baselines(rows)
    dc_config = DixonColesConfig(xi=0.002, home_advantage=0.27)
    dc_recs = prediction_records_dc(rows, [1], dc_config, n_windows=3)

    all_recs = lb_recs + dc_recs
    for rec in all_recs:
        lines = rec.pred.lines
        total = [lines.total_over[l] for l in [0.5, 1.5, 2.5, 3.5, 4.5, 5.5]]
        assert all(total[i] > total[i + 1] for i in range(len(total) - 1))


def test_walk_forward_baseline_covers_every_fixture():
    rows = _make_rows(n=200)
    recs = prediction_records_baselines(rows)
    models = {r.model for r in recs}
    assert models == {"league_base", "team_poisson"}
    assert len(recs) == 2 * len(rows)


def test_walk_forward_dc_covers_subset_and_runs():
    rows = _make_rows(n=600)
    dc_config = DixonColesConfig(xi=0.002)
    recs = prediction_records_dc(rows, [1], dc_config, n_windows=3)
    n_recs = len(recs)
    # la prediccion no cubre el primer bloque de fit (nada que predecir antes)
    assert n_recs < len(rows)
    assert n_recs > 0


def test_evaluate_by_line_and_1x2_run():
    rows = _make_rows(n=250)
    recs = prediction_records_baselines(rows)
    lb_recs = [r for r in recs if r.model == "league_base"]
    by_line = evaluate_by_line(lb_recs)
    for name, metrics in by_line.items():
        assert 0.0 <= metrics["log_loss"]
        assert 0.0 <= metrics["brier"] <= 1.01
        assert 0.0 <= metrics["ece"] <= 1.0
    m1x2 = evaluate_1x2(lb_recs)
    assert m1x2["log_loss"] > 0.0


def test_compare_models_require_same_evaluation_set():
    rows = _make_rows(n=200)
    recs = prediction_records_baselines(rows)
    # mercado solo en un fixture
    recs.append(_rec_from_row(rows[0], "market"))
    # el modelo de mercado solo tiene 1 fixture -- comparar con league_base (200)
    # debe fallar (EvaluationSetMismatchError) o filtrarse con fixture_ids
    from backtest.evaluation_set import EvaluationSetMismatchError

    with pytest.raises(EvaluationSetMismatchError):
        compare_models(recs, ["league_base", "market"])

    # filtrando al set comun si/no hay solapamiento -> error sigue pasando
    # si no hay fixtures en comun minimo (market != league_base sets)
    all_ids = {r.fixture_id for r in recs}
    table = compare_models(recs, ["league_base", "team_poisson"], fixture_ids=all_ids)
    assert "league_base" in table and "team_poisson" in table


def _rec_from_row(row, model):
    from models.baselines import GoalPrediction
    from models.walk_forward import PredictionRecord

    return PredictionRecord(
        fixture_id=row.fixture_id, league_id=row.league_id, starting_at=row.starting_at,
        home_team_id=row.home_team_id, away_team_id=row.away_team_id,
        home_goals=row.home_goals, away_goals=row.away_goals,
        model=model, pred=GoalPrediction(lambda_home=1.2, lambda_away=1.0),
    )


def test_market_records_only_for_fixtures_with_odds():
    rows = _make_rows(n=120)
    market_probs = {rows[0].fixture_id: (0.45, 0.28, 0.27)}
    recs = prediction_records_market(rows, market_probs)
    assert len(recs) == 1
    assert recs[0].model == "market"


def test_walk_forward_is_chronological_not_random():
    """El primer corte de fit deja la primera fraccion SIN prediccion DC
    (la historia completa debe caber antes del corte)."""
    rows = _make_rows(n=1000)
    dc_config = DixonColesConfig(xi=0.002)
    recs = prediction_records_dc(rows, [1], dc_config, n_windows=4)
    dates = sorted(r.starting_at for r in recs)
    span = (rows[-1].starting_at - rows[0].starting_at).days
    # la primera prediccion debe estar bien despues del inicio (25% de fit)
    first_pred = dates[0]
    assert (first_pred - rows[0].starting_at).days > span * 0.2


def test_dc_no_future_info_used_in_fit():
    """Mutar un partido futuro no puede cambiar la prediccion de un
    partido anterior -- con ventanas EXPLICITAS para que la estructura de
    fit no cambie entre las dos corridas."""
    rows = _make_rows(n=800, seed=3)
    dc_config = DixonColesConfig(xi=0.002)
    # ventanas fijas: fit<=2020-09-01, prediccion (sep, dic]; luego fit<=dic, pred (dic, mar]
    from datetime import timedelta

    start = rows[0].starting_at
    w1 = (start + timedelta(days=240), start + timedelta(days=350))
    w2 = (start + timedelta(days=350), start + timedelta(days=470))
    windows = [w1, w2]

    # correr el harness con filas normales y con la ultima fila mutada
    future_idx = int(len(rows) * 0.7)  # una fila del medio, luego de las ventanas
    rows_base = rows[:future_idx]
    from dataclasses import replace
    mutated_row = replace(rows[future_idx], home_goals=12, away_goals=0)

    recs1 = prediction_records_dc(rows_base, [1], dc_config, windows=windows)
    recs2 = prediction_records_dc(rows_base + [mutated_row], [1], dc_config, windows=windows)

    # fixtures comunes predichos en la primer ventana (fit hasta w1) -- el
    # partido mutado (despues de w1 y w2) no puede influirlos
    by1 = {r.fixture_id: r for r in recs1}
    by2 = {r.fixture_id: r for r in recs2}
    common = set(by1) & set(by2)
    assert common, "debe haber fixtures comunes entre las dos corridas"
    for fid in common:
        p1 = by1[fid].pred
        p2 = by2[fid].pred
        assert p1.lambda_home == pytest.approx(p2.lambda_home, abs=1e-9)
        assert p1.lambda_away == pytest.approx(p2.lambda_away, abs=1e-9)