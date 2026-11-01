"""Capa de boosting residual sobre las lambdas de Dixon-Coles (Fase 4,
paso 4, PROMPT~1.MD linea 139): un LightGBM (objetivo Poisson) que corrige
la lambda base con señales que el modelo parametrico NO ve -- Elo, contexto
(descanso, congestion, tabla), arbitro (shrinkeado), H2H, y opcionalmente
mercado (dos configuraciones, ver `scripts/phase4c_residual_boost.py`).

Mecanismo: `lambda_corregida = base_lambda * exp(arboles(features))`. Se
implementa con el `init_score` de LightGBM (offset en la escala log del
link Poisson) -- el arbol NO reaprende la lambda desde cero, aprende
SOLO el residuo multiplicativo por encima de la base. Con 0 arboles (o
arboles que no aportan nada), `lambda_corregida == base_lambda` exacto
(verificado en tests/test_residual_boost.py).

Walk-forward identico al resto de Fase 4 (nunca KFold): entrena hasta T,
predice el bloque siguiente. Reusa `models.walk_forward_windows.split_window_cuts`.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import lightgbm as lgb
import numpy as np

from models.walk_forward_windows import split_window_cuts

DEFAULT_LGBM_PARAMS: dict = {
    "objective": "poisson",
    "num_leaves": 7,
    "min_data_in_leaf": 30,
    "learning_rate": 0.03,
    "num_iterations": 150,
    "lambda_l2": 1.0,  # regularizacion mas fuerte que count_model.py: el objetivo
    # explicito de esta capa es NO sobreajustar sobre una base ya razonable.
    "verbosity": -1,
    "deterministic": True,
    "force_row_wise": True,
    "num_threads": 1,
    "seed": 42,
    "feature_fraction_seed": 42,
    "bagging_seed": 42,
}


@dataclass(frozen=True)
class ResidualFeatureRow:
    fixture_id: int
    league_id: int
    starting_at: datetime
    team_id: int
    is_home: bool
    value: int
    base_lambda: float
    features: tuple[float, ...]


@dataclass(frozen=True)
class ResidualPredictionRecord:
    fixture_id: int
    league_id: int
    starting_at: datetime
    team_id: int
    is_home: bool
    value: int
    base_lambda: float
    corrected_lambda: float


@dataclass(frozen=True)
class ResidualBoostConfig:
    lgbm_params: dict = None  # type: ignore[assignment]

    def params(self) -> dict:
        return dict(self.lgbm_params) if self.lgbm_params is not None else dict(DEFAULT_LGBM_PARAMS)


class ResidualBoostModel:
    """LightGBM Poisson con `base_lambda` como offset (init_score en escala
    log). `predict_batch` devuelve la lambda YA corregida (base * exp(arboles)),
    no el residuo crudo -- para que el llamador nunca tenga que recordar
    aplicar el offset a mano."""

    def __init__(self, feature_names: tuple[str, ...], config: ResidualBoostConfig | None = None):
        self.feature_names = list(feature_names)
        self.config = config or ResidualBoostConfig()
        self.booster: lgb.Booster | None = None

    def fit(self, rows: list[ResidualFeatureRow]) -> None:
        x = np.array([list(r.features) for r in rows], dtype=np.float64)
        y = np.array([float(r.value) for r in rows], dtype=np.float64)
        init_score = np.log(np.maximum([r.base_lambda for r in rows], 1e-6))
        dataset = lgb.Dataset(x, label=y, feature_name=self.feature_names, init_score=init_score, free_raw_data=True)
        self.booster = lgb.train(self.config.params(), dataset)

    def predict_batch(self, base_lambdas: list[float], feature_rows: list[tuple[float, ...]]) -> list[float]:
        if self.booster is None:
            raise RuntimeError("ResidualBoostModel.fit() debe llamarse antes de predecir")
        x = np.array([list(f) for f in feature_rows], dtype=np.float64)
        # raw_score=True: SOLO la contribucion de los arboles (el init_score
        # de entrenamiento no viaja con el modelo, hay que sumarlo a mano
        # para cada fila nueva -- por eso se pasa `base_lambdas` explicito).
        tree_margin = self.booster.predict(x, raw_score=True)
        log_base = np.log(np.maximum(base_lambdas, 1e-6))
        corrected = np.exp(log_base + tree_margin)
        return [max(1e-6, float(c)) for c in corrected]

    def predict_one(self, base_lambda: float, features: tuple[float, ...]) -> float:
        return self.predict_batch([base_lambda], [features])[0]


def prediction_records_residual(
    rows: list[ResidualFeatureRow],
    n_windows: int = 6,
    windows: list[tuple[datetime, datetime]] | None = None,
    feature_names: tuple[str, ...] | None = None,
    config: ResidualBoostConfig | None = None,
    min_train_rows: int = 200,
) -> list[ResidualPredictionRecord]:
    """Walk-forward: entrena hasta `fit_until` (SOLO filas con starting_at
    <= fit_until), predice el bloque siguiente, reentrena."""
    if feature_names is None:
        n_features = len(rows[0].features) if rows else 0
        feature_names = tuple(f"f{i}" for i in range(n_features))

    cuts = windows if windows is not None else split_window_cuts(rows, n_windows)
    ordered = sorted(rows, key=lambda r: (r.starting_at, r.fixture_id))

    records: list[ResidualPredictionRecord] = []
    for fit_until, predict_until in cuts:
        train = [r for r in ordered if r.starting_at <= fit_until]
        block = [r for r in ordered if fit_until < r.starting_at <= predict_until]
        if not block or len(train) < min_train_rows:
            continue

        model = ResidualBoostModel(feature_names, config)
        model.fit(train)

        block_lambdas = model.predict_batch([r.base_lambda for r in block], [r.features for r in block])
        for r, corrected in zip(block, block_lambdas):
            records.append(
                ResidualPredictionRecord(
                    fixture_id=r.fixture_id, league_id=r.league_id, starting_at=r.starting_at,
                    team_id=r.team_id, is_home=r.is_home, value=r.value,
                    base_lambda=r.base_lambda, corrected_lambda=corrected,
                )
            )

    return records
