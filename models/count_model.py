"""Modelo LightGBM de conteo para corners y tarjetas (Fase 4, paso 3):
media condicional por LightGBM (objetivo Poisson) + dispersion NB2
estimada por liga (metodo de momentos, `models/count_dispersion.py`) sobre
los residuos de la MISMA ventana de entrenamiento -- nunca del bloque a
predecir.

Una sola fila por (partido, equipo): ``is_home`` es una feature mas, no un
modelo separado -- el mismo booster aprende localia y fuerza propia/rival a
la vez sobre datos de ambos lados apilados (el doble de muestra que
entrenar 2 modelos separados).

Walk-forward: entrena hasta T, predice el bloque siguiente, reentrena.
Reusa `models.walk_forward_windows.split_window_cuts` (misma logica de
cortes que Dixon-Coles, generica sobre `starting_at`/`fixture_id`).
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime

import lightgbm as lgb
import numpy as np

from models.count_dispersion import estimate_alpha_method_of_moments
from models.walk_forward_windows import split_window_cuts

DEFAULT_LGBM_PARAMS: dict = {
    "objective": "poisson",
    "num_leaves": 15,
    "min_data_in_leaf": 20,
    "learning_rate": 0.05,
    "num_iterations": 200,
    "verbosity": -1,
    "deterministic": True,
    "force_row_wise": True,
    "num_threads": 1,
    "seed": 42,
    "feature_fraction_seed": 42,
    "bagging_seed": 42,
}


@dataclass(frozen=True)
class CountFeatureRow:
    fixture_id: int
    league_id: int
    starting_at: datetime
    team_id: int
    is_home: bool
    value: int
    features: tuple[float, ...]


@dataclass(frozen=True)
class CountPredictionRecord:
    fixture_id: int
    league_id: int
    starting_at: datetime
    team_id: int
    is_home: bool
    value: int
    mu: float
    alpha: float


@dataclass(frozen=True)
class CountModelConfig:
    lgbm_params: dict = None  # type: ignore[assignment]

    def params(self) -> dict:
        return dict(self.lgbm_params) if self.lgbm_params is not None else dict(DEFAULT_LGBM_PARAMS)


class CountModel:
    """Envoltorio de un booster LightGBM (objetivo Poisson) sobre un vector
    de features fijo, con prediccion de a una fila o en lote."""

    def __init__(self, feature_names: tuple[str, ...], config: CountModelConfig | None = None):
        self.feature_names = list(feature_names)
        self.config = config or CountModelConfig()
        self.booster: lgb.Booster | None = None

    def fit(self, rows: list[CountFeatureRow]) -> None:
        x = np.array([list(r.features) for r in rows], dtype=np.float64)
        y = np.array([float(r.value) for r in rows], dtype=np.float64)
        dataset = lgb.Dataset(x, label=y, feature_name=self.feature_names, free_raw_data=True)
        self.booster = lgb.train(self.config.params(), dataset)

    def predict_batch(self, feature_rows: list[tuple[float, ...]]) -> list[float]:
        if self.booster is None:
            raise RuntimeError("CountModel.fit() debe llamarse antes de predecir")
        x = np.array([list(f) for f in feature_rows], dtype=np.float64)
        preds = self.booster.predict(x)
        return [max(1e-6, float(p)) for p in preds]

    def predict_one(self, features: tuple[float, ...]) -> float:
        return self.predict_batch([features])[0]


def prediction_records_count(
    rows: list[CountFeatureRow],
    n_windows: int = 6,
    windows: list[tuple[datetime, datetime]] | None = None,
    feature_names: tuple[str, ...] | None = None,
    config: CountModelConfig | None = None,
    min_train_rows: int = 200,
) -> list[CountPredictionRecord]:
    """Genera records de prediccion con walk-forward temporal: entrena
    hasta ``fit_until`` (SOLO filas con starting_at <= fit_until), predice
    el bloque (fit_until, predict_until], reentrena para el siguiente
    bloque. La dispersion por liga se reestima en cada ventana con los
    residuos de ESA ventana de entrenamiento (nunca del bloque a predecir).
    """
    if feature_names is None:
        n_features = len(rows[0].features) if rows else 0
        feature_names = tuple(f"f{i}" for i in range(n_features))

    cuts = windows if windows is not None else split_window_cuts(rows, n_windows)
    ordered = sorted(rows, key=lambda r: (r.starting_at, r.fixture_id))

    records: list[CountPredictionRecord] = []
    for fit_until, predict_until in cuts:
        train = [r for r in ordered if r.starting_at <= fit_until]
        block = [r for r in ordered if fit_until < r.starting_at <= predict_until]
        if not block or len(train) < min_train_rows:
            continue

        model = CountModel(feature_names, config)
        model.fit(train)

        train_mu = model.predict_batch([r.features for r in train])
        mu_by_league: dict[int, list[float]] = defaultdict(list)
        y_by_league: dict[int, list[float]] = defaultdict(list)
        for r, mu in zip(train, train_mu):
            mu_by_league[r.league_id].append(mu)
            y_by_league[r.league_id].append(float(r.value))
        global_alpha = estimate_alpha_method_of_moments([float(r.value) for r in train], train_mu)
        alpha_by_league = {
            lid: estimate_alpha_method_of_moments(y_by_league[lid], mu_by_league[lid])
            for lid in mu_by_league
        }

        block_mu = model.predict_batch([r.features for r in block])
        for r, mu in zip(block, block_mu):
            alpha = alpha_by_league.get(r.league_id, global_alpha)
            records.append(
                CountPredictionRecord(
                    fixture_id=r.fixture_id, league_id=r.league_id, starting_at=r.starting_at,
                    team_id=r.team_id, is_home=r.is_home, value=r.value, mu=mu, alpha=alpha,
                )
            )

    return records
