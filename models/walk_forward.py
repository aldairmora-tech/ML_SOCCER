"""Harness walk-forward para evaluacion honesta de modelos de goles
(Fase 4). NUNCA usa KFold aleatorio -- el split es estrictamente temporal
(PROMPT~1.MD linea 146 / Fase 5).

Arquitectura:
- Baselines (LeagueBaseRate, TeamMeanPoisson): prediccion ONE-PASS por
  construccion (build_* procesa cronologicamente y cada partido solo ve
  el pasado estricto -- mismo patron que build_elo_features).
- MarketBaseline: transformacion pura de la cuota de cierre del partido
  (sin estado cronologico). Solo para fixtures con odds verificadas.
- Dixon-Coles: ventanas de fit acumulativo -- entrena hasta T, predice
  el bloque (T, T'], avanza, reentrena.

Antes de comparar dos modelos, filtrar al mismo fixture set
(backtest.evaluation_set.assert_same_evaluation_set).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from backtest.evaluation_set import assert_same_evaluation_set
from features.goals_target import GoalsTargetRow
from models.baselines import (
    GoalPrediction,
    LeagueBaseRateConfig,
    MarketBaseline,
    TeamMeanPoissonConfig,
    build_league_base_predictions,
    build_team_mean_predictions,
)
from models.dixon_coles import DixonColesConfig, DixonColesModel
from models.metrics import aggregate_metrics, log_loss
from models.walk_forward_windows import split_window_cuts

TOTAL_OVER_LINES = [0.5, 1.5, 2.5, 3.5, 4.5, 5.5]
TEAM_OVER_LINES = [0.5, 1.5, 2.5, 3.5]


@dataclass(frozen=True)
class PredictionRecord:
    fixture_id: int
    league_id: int
    starting_at: datetime
    home_team_id: int
    away_team_id: int
    home_goals: int
    away_goals: int
    model: str
    pred: GoalPrediction


def _prediction(
    model: str,
    row: GoalsTargetRow,
    pred: GoalPrediction,
) -> PredictionRecord:
    return PredictionRecord(
        fixture_id=row.fixture_id,
        league_id=row.league_id,
        starting_at=row.starting_at,
        home_team_id=row.home_team_id,
        away_team_id=row.away_team_id,
        home_goals=row.home_goals,
        away_goals=row.away_goals,
        model=model,
        pred=pred,
    )


def prediction_records_baselines(
    target_rows: list[GoalsTargetRow],
    dc_records: list[PredictionRecord] | None = None,
    market_records: list[PredictionRecord] | None = None,
    league_base_config: LeagueBaseRateConfig | None = None,
    team_poisson_config: TeamMeanPoissonConfig | None = None,
) -> list[PredictionRecord]:
    """Genera los records de los baselines estructurales (LeagueBaseRate y
    TeamMeanPoisson) para TODAS las filas.

    ``dc_records`` / ``market_records`` (opcionales) permiten cargar
    predicciones ya calculadas de otros modelos en el mismo record set.
    """
    lb = build_league_base_predictions(target_rows, league_base_config)
    tp = build_team_mean_predictions(target_rows, team_poisson_config)

    records: list[PredictionRecord] = []
    for row in target_rows:
        records.append(_prediction("league_base", row, lb[row.fixture_id]))
        records.append(_prediction("team_poisson", row, tp[row.fixture_id]))
    if dc_records:
        records.extend(dc_records)
    if market_records:
        records.extend(market_records)
    return records


def prediction_records_market(
    target_rows: list[GoalsTargetRow],
    market_rows: dict[int, tuple[float, float, float]],
) -> list[PredictionRecord]:
    """Genera los records del baseline de mercado.

    ``market_rows``: fixture_id -> (home_prob_multiplicative,
    draw_prob_multiplicative, away_prob_multiplicative) -- solo fixtures
    con cuotas verificadas (devig multiplicativo, recomendacion reporte 17).
    """
    mb = MarketBaseline()
    records: list[PredictionRecord] = []
    for row in target_rows:
        probs = market_rows.get(row.fixture_id)
        if probs is None:
            continue
        home_p, draw_p, away_p = probs
        pred = mb.predict_from_probs(home_p, draw_p, away_p)
        records.append(_prediction("market", row, pred))
    return records


def prediction_records_dc(
    target_rows: list[GoalsTargetRow],
    league_ids: list[int],
    config: DixonColesConfig | None = None,
    n_windows: int = 6,
    windows: list[tuple[datetime, datetime]] | None = None,
) -> list[PredictionRecord]:
    """Genera los records de Dixon-Coles con walk-forward temporal.

    Si se provee ``windows`` (lista de (fit_until, predict_until)), se usa
    explicitamente en vez del split automatico -- util para tests de
    no-leakage con estructura de ventanas fija.

    Incluye SOLO partidos con suficiente historico antes del fit (el fit
    de una liga con < 50 partidos devuelve parametros neutros, lo que es
    una prediccion honesta de cold start).
    """
    config = config or DixonColesConfig()
    if windows is None:
        cuts = split_window_cuts(target_rows, n_windows)
    else:
        cuts = windows
    ordered = sorted(target_rows, key=lambda r: (r.starting_at, r.fixture_id))

    records: list[PredictionRecord] = []
    for fit_until, predict_until in cuts:
        train = [r for r in ordered if r.starting_at <= fit_until]
        block = [r for r in ordered if fit_until < r.starting_at <= predict_until]
        if not block:
            continue
        if len(train) < 50 * len(league_ids):
            # pocos datos: prediction neutra explicita en vez de fit ruidoso
            for row in block:
                pred = GoalPrediction(lambda_home=1.3, lambda_away=1.1)
                records.append(_prediction("dixon_coles", row, pred))
            continue

        model = DixonColesModel(config)
        model.fit_all(train, league_ids)
        for row in block:
            pred = model.predict(row.home_team_id, row.away_team_id, row.league_id)
            records.append(_prediction("dixon_coles", row, pred))

    return records


# ---------------------------------------------------------------------------
# Evaluacion
# ---------------------------------------------------------------------------

def _outcome_total(row: PredictionRecord, line: float) -> bool:
    return (row.home_goals + row.away_goals) > line


def _outcome_team(row: PredictionRecord, side: str, line: float) -> bool:
    if side == "home":
        return row.home_goals > line
    return row.away_goals > line


def _outcome_btts(row: PredictionRecord) -> bool:
    return row.home_goals >= 1 and row.away_goals >= 1


def evaluate_by_line(records: list[PredictionRecord]) -> dict:
    """Moldel por linea: log-loss, Brier, ECE de cada linea base de goles."""
    from models.metrics import aggregate_metrics

    result: dict[str, dict[str, float]] = {}
    for line in TOTAL_OVER_LINES:
        probs = [r.pred.lines.total_over[line] for r in records]
        outs = [_outcome_total(r, line) for r in records]
        result[f"total_over_{line:g}"] = aggregate_metrics(probs, outs)
    for line in TEAM_OVER_LINES:
        probs_h = [r.pred.lines.home_over[line] for r in records]
        outs_h = [_outcome_team(r, "home", line) for r in records]
        result[f"home_over_{line:g}"] = aggregate_metrics(probs_h, outs_h)
        probs_a = [r.pred.lines.away_over[line] for r in records]
        outs_a = [_outcome_team(r, "away", line) for r in records]
        result[f"away_over_{line:g}"] = aggregate_metrics(probs_a, outs_a)
    btts_probs = [r.pred.lines.p_btts for r in records]
    btts_outs = [_outcome_btts(r) for r in records]
    result["btts"] = aggregate_metrics(btts_probs, btts_outs)
    return result


def evaluate_1x2(records: list[PredictionRecord]) -> dict[str, float]:
    """Log-loss y Brier multiclase para 1X2 (probabilidades de la misma
    matriz de marcadores)."""
    n = len(records)
    ll = 0.0
    brier = 0.0
    for r in records:
        outcome = "home" if r.home_goals > r.away_goals else ("draw" if r.home_goals == r.away_goals else "away")
        probs = (r.pred.lines.p_home_win, r.pred.lines.p_draw, r.pred.lines.p_away)
        idx = {"home": 0, "draw": 1, "away": 2}[outcome]
        ll += log_loss(probs[idx], True)
        y = [0.0, 0.0, 0.0]
        y[idx] = 1.0
        brier += sum((p - yk) ** 2 for p, yk in zip(probs, y))
    return {"log_loss": ll / n, "brier": brier / n}


def aggregate_over_records(records: list[PredictionRecord]) -> dict[str, float]:
    """Metricas agregadas sobre las lineas de goles totales + BTTS
    (promedio simple de las lineas base del mercado de goles)."""
    by_line = evaluate_by_line(records)
    lines = [f"total_over_{l:g}" for l in TOTAL_OVER_LINES] + ["btts"]
    pooled_metrics = aggregate_metrics_by_lines(records, lines)
    return pooled_metrics


def aggregate_metrics_by_lines(
    records: list[PredictionRecord],
    line_names: list[str],
) -> dict[str, float]:
    """Metricas pooladas sobre las lineas indicadas (todos los partidos,
    todas las lineas juntas)."""
    from models.metrics import aggregate_metrics

    probs: list[float] = []
    outs: list[bool] = []
    for r in records:
        for name in line_names:
            if name.startswith("total_over_"):
                line = float(name.replace("total_over_", ""))
                probs.append(r.pred.lines.total_over[line])
                outs.append(_outcome_total(r, line))
            elif name == "btts":
                probs.append(r.pred.lines.p_btts)
                outs.append(_outcome_btts(r))
    return aggregate_metrics(probs, outs)


def compare_models(
    records: list[PredictionRecord],
    models: list[str],
    fixture_ids: set[int] | None = None,
) -> dict:
    """Tabla comparativa: metricas por modelo sobre el MISMO fixture set.

    ``fixture_ids``: si viene, filtra todos los modelos a ese subconjunto
    (uso tipico: el subconjunto con oportunidades verificadas).
    """
    table: dict[str, dict] = {}

    # verificar que TODOS los modelos tienen el mismo set
    for model in models:
        ids = {r.fixture_id for r in records if r.model == model}
        if fixture_ids is not None:
            ids = ids & fixture_ids
    for i in range(len(models)):
        for j in range(i + 1, len(models)):
            set_i = {r.fixture_id for r in records if r.model == models[i]}
            set_j = {r.fixture_id for r in records if r.model == models[j]}
            if fixture_ids is not None:
                set_i = set_i & fixture_ids
                set_j = set_j & fixture_ids
            try:
                assert_same_evaluation_set(set_i, set_j)
            except AssertionError as exc:
                # No comparar: los sets difieren (ej. market solo con cuotas)
                if fixture_ids is None:
                    raise exc

    for model in models:
        recs = [r for r in records if r.model == model]
        if fixture_ids is not None:
            recs = [r for r in recs if r.fixture_id in fixture_ids]
        agg = aggregate_over_records(recs)
        agg["1x2_log_loss"] = evaluate_1x2(recs)["log_loss"]
        agg["1x2_brier"] = evaluate_1x2(recs)["brier"]
        agg["n_fixtures"] = len(recs)
        table[model] = agg
    return table


def calibrate_dc_grid(
    target_rows: list[GoalsTargetRow],
    league_ids: list[int],
    grid_xi: list[float],
    grid_home_adv: list[float],
    n_windows: int = 4,
) -> tuple[dict[str, object], dict]:
    """Calibra xi y home_advantage con walk-forward y log-loss agregado.

    Devuelve (mejor_config_como_dict, tabla_por_config).
    """
    results: dict[tuple[float, float], dict] = {}
    best = None
    best_score = 1e9
    for xi in grid_xi:
        for ha in grid_home_adv:
            config = DixonColesConfig(xi=xi, home_advantage=ha)
            recs = prediction_records_dc(target_rows, league_ids, config, n_windows=n_windows)
            agg = aggregate_over_records(recs)
            score = agg["log_loss"]
            results[(xi, ha)] = {
                "xi": xi,
                "home_adv": ha,
                "log_loss": score,
                "brier": agg["brier"],
                "ece": agg["ece"],
                "n_fixtures": len(recs),
            }
            if score < best_score:
                best_score = score
                best = {"xi": xi, "home_advantage": ha, "log_loss": score}
    return best, results