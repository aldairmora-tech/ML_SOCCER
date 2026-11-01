"""Backtest historico de ROI (SIN leakage) para los 7 modelos independientes
V1 (scripts/predict_per_league.py: 8, 9, 636, 672, 968, 82, 779).

Los artefactos de produccion en artifacts/ estan ajustados con TODO el
historico disponible (ver manifests, "excluded_seasons": [] en todos).
Correr prediccion con esos artefactos sobre partidos pasados seria
leakage (el modelo ya "vio" ese resultado al entrenar) y daria un ROI
artificialmente bueno. Este script en cambio:

1. Parte el historico de cada liga en un corte temporal (--cutoff).
2. REENTRENA Dixon-Coles / TeamMeanPoisson / LightGBM-NB de corners y
   tarjetas usando SOLO partidos con starting_at <= cutoff (nunca toca el
   resultado de un partido posterior al ajustar).
3. Predice los partidos posteriores al cutoff con esos modelos
   "congelados" en el corte.
4. Aplica la MISMA regla de seleccion (EV>0 sobre cuota cruda promedio,
   min_bookmakers=3) que scripts/generate_picks_per_league.py, usando las
   cuotas historicas reales ya en la tabla `odds` (no API en vivo).
5. Liquida contra el resultado real ya en la base (goles de
   GoalsTargetRow, conteo real de corners/tarjetas de CountFeatureRow.value)
   y reporta ROI agregado, por mercado y por liga -- mismo formato que
   scripts/analyze_settlement_history.py.

Limitacion conocida: un solo corte (no walk-forward multi-ventana) -- un
unico "entrenar hasta T, probar despues de T", igual de honesto respecto a
leakage pero con una sola muestra de corte, no varias ventanas rotando.

Uso:
    python scripts/backtest_historical_roi_v1.py --cutoff 2025-10-24
"""

from __future__ import annotations

import argparse
import json
import math
from collections import defaultdict
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from statistics import median

import duckdb

from models.baselines import GoalPrediction, MarketBaseline, TeamMeanPoisson, TeamMeanPoissonConfig
from models.count_dispersion import estimate_alpha_method_of_moments
from models.count_lines import build_count_matrix, derive_count_lines_from_matrix
from models.count_model import CountModel
from models.dixon_coles import DixonColesConfig, DixonColesModel, fit_dixon_coles
from models.residual_boost import ResidualBoostModel
from scripts.clean_league_data import load_clean_fixtures
from scripts.predict_per_league import LEAGUE_REGISTRY, _score_matrix_with_tau, load_manifest
from scripts.train_bundesliga_production import RESIDUAL_FEATURE_NAMES as GENERIC_RESIDUAL_FEATURE_NAMES
from scripts.train_bundesliga_production import build_residual_rows as build_generic_residual_rows
from scripts.train_cards_single_league import SIDE_LINES as CARDS_SIDE_LINES
from scripts.train_cards_single_league import TOTAL_LINES as CARDS_TOTAL_LINES
from scripts.train_corners_single_league import SIDE_LINES as CORNERS_SIDE_LINES
from scripts.train_corners_single_league import TOTAL_LINES as CORNERS_TOTAL_LINES
from scripts.train_goals_single_league import to_target_rows

REPO_ROOT = Path(__file__).resolve().parents[1]
DB_PATH = REPO_ROOT / "data" / "football.duckdb"

V1_LEAGUE_IDS = [8, 9, 636, 672, 968, 82, 779]
MIN_BOOKMAKERS = 3
PROB_SHRINKAGE = 0.0  # 0.0 = sin cambios (p_modelo crudo). >0 = recalibracion hacia el mercado, ver shrink_goal_lines/shrink_count_lines.


def shrink_prob(p_model: float, p_market: float | None, strength: float) -> float:
    """Encoge p_modelo hacia la probabilidad implicita del mercado (sin
    des-vigorizar) para corregir la sobreconfianza sistematica medida en el
    backtest (gap +6 a +9pp en los 3 mercados). strength=0 -> p_model sin
    tocar; strength=1 -> se reemplaza enteramente por p_market. Si no hay
    cuota de mercado para ese lado/linea, no se puede encoger -- se devuelve
    p_model intacto (ese candidato no se filtra aca, solo no se corrige)."""
    if strength <= 0.0 or p_market is None:
        return p_model
    return (1.0 - strength) * p_model + strength * p_market


# ---------------------------------------------------------------------------
# Cuotas historicas (misma query que generate_picks_per_league.py)
# ---------------------------------------------------------------------------

# Cuotas 1X2 (2026-10-30, picks_log/DIAGNOSTICO_TOP5_1XBET_2026-10-30.md):
# - hasta ~2022 SportMonks las etiqueta "1"/"X"/"2", despues "Home"/"Draw"/"Away".
#   Antes solo se leian las segundas, asi que todo backtest de 1X2 perdia 2017-2022.
# - Marathonbet (casa 16) tiene cuotas 1X2 corruptas entre 2021-08 y 2022-04:
#   apostar al favorito con ella da +6% a +26% por mes (el resto de las ~45 casas,
#   -3% a -10%). Se excluye en ese periodo.
X12_LABEL_SQL = "CASE WHEN label IN ('Home','1') THEN 'home' WHEN label IN ('Draw','X') THEN 'draw' ELSE 'away' END"
X12_FILTER_SQL = (
    "market_id = 1 AND label IN ('Home','Draw','Away','1','X','2') AND value > 1.0 "
    "AND NOT (bookmaker_id = 16 AND fixture_id IN (SELECT fixture_id FROM fixtures "
    "WHERE starting_at >= '2021-08-01' AND starting_at < '2022-05-01'))"
)


def load_1x2_odds(conn, fixture_id: int) -> dict:
    rows = conn.execute(
        f"SELECT {X12_LABEL_SQL} AS side, avg(value), count(DISTINCT bookmaker_id) FROM odds "
        f"WHERE fixture_id = ? AND {X12_FILTER_SQL} GROUP BY 1",
        [fixture_id],
    ).fetchall()
    return {side: {"odds": float(a), "n_bookmakers": int(n)} for side, a, n in rows}


def load_over_under_odds(conn, fixture_id: int, market_id: int, lines: list[float]) -> dict:
    line_strs = {f"{line:g}": line for line in lines}
    rows = conn.execute(
        "SELECT total, label, avg(value), count(DISTINCT bookmaker_id) FROM odds "
        "WHERE fixture_id = ? AND market_id = ? AND label IN ('Over','Under') GROUP BY 1, 2",
        [fixture_id, market_id],
    ).fetchall()
    out: dict[float, dict] = {}
    for total_str, label, a, n in rows:
        line = line_strs.get(total_str)
        if line is None:
            continue
        out.setdefault(line, {})[label.lower()] = {"odds": float(a), "n_bookmakers": int(n)}
    return out


DEFAULT_SHRINKAGE_BY_MARKET = {"goals": 0.0, "corners": 0.0, "cards": 0.0}


def build_candidates(
    fixture_id: int, league_id: int, pred: dict, odds_1x2: dict, odds_corners: dict, odds_cards: dict,
    shrinkage_by_market: dict[str, float] = None, exclude_1x2_sides: tuple[str, ...] = (),
    exclude_corners_sides: tuple[str, ...] = (), exclude_cards_sides: tuple[str, ...] = (),
    min_ev: float = 0.0,
) -> list[dict]:
    """``min_ev``: umbral de EV para quedar en ``candidates`` (default 0.0,
    igual que siempre -- NO cambia el comportamiento por defecto). Pasar un
    numero muy negativo (ej. -1.0) vuelca TODAS las combinaciones
    lado/linea evaluadas con cuota disponible, ganen o no el filtro EV>0 --
    usado para analisis de calibracion (scripts/analyze_calibration.py),
    que necesita la poblacion completa, no solo los picks seleccionados,
    para no medir calibracion sobre una muestra ya sesgada por el filtro."""
    """``exclude_1x2_sides``: lados de 1X2 a NUNCA seleccionar aunque EV>0
    (ej. "draw" -- en La Liga el modelo sobreestima la probabilidad de
    empate especificamente en los casos donde diverge del mercado: ROI
    -45.7% en empates vs +9.1% en locales, viendo por lado por separado)."""
    shrinkage_by_market = shrinkage_by_market or DEFAULT_SHRINKAGE_BY_MARKET
    candidates = []
    g = pred["goals"]
    probs_1x2 = {"home": g["p_home_win"], "draw": g["p_draw"], "away": g["p_away_win"]}
    # Des-vigorizar antes de encoger: la cuota cruda (1/cuota) sobreestima la
    # probabilidad real por el margen de la casa (home+draw+away suman >100%).
    # Encoger hacia ESE numero infla el objetivo tanto como el modelo lo
    # infla -- se cancela poco (ver sweep shrinkage=0.3..0.7 con ROI casi
    # plano). Normalizar por la suma de los 3 lados da la probabilidad de
    # mercado real (sin vig), que es el objetivo correcto para recalibrar.
    # El shrinkage es POR MERCADO: en La Liga, encoger corners hacia el
    # mercado arregla el ROI (gap de escala), pero empeora goles (ahi el
    # error no es de escala -- shrinkage=0 es mejor para goles).
    shrink_goals = shrinkage_by_market.get("goals", 0.0)
    shrink_corners = shrinkage_by_market.get("corners", 0.0)
    shrink_cards = shrinkage_by_market.get("cards", 0.0)

    raw_implied_1x2 = {s: 1.0 / odds_1x2[s]["odds"] for s in ("home", "draw", "away") if odds_1x2.get(s)}
    vig_sum_1x2 = sum(raw_implied_1x2.values()) or 1.0
    favorite_side = None
    if all(
        odds_1x2.get(s) and odds_1x2[s]["n_bookmakers"] >= MIN_BOOKMAKERS
        for s in ("home", "draw", "away")
    ):
        favorite_side = min(("home", "draw", "away"), key=lambda s: odds_1x2[s]["odds"])
    for side in ("home", "draw", "away"):
        if side in exclude_1x2_sides:
            continue
        o = odds_1x2.get(side)
        if o is None or o["n_bookmakers"] < MIN_BOOKMAKERS:
            continue
        p_market_devig = raw_implied_1x2.get(side, 1.0 / o["odds"]) / vig_sum_1x2
        p = shrink_prob(probs_1x2[side], p_market_devig, shrink_goals)
        ev = p * o["odds"] - 1.0
        if ev > min_ev:
            candidates.append({
                "fixture_id": fixture_id, "league_id": league_id, "market": "1X2 (goles)", "seleccion": side,
                "linea": None, "p_modelo": p, "cuota": o["odds"], "ev": ev,
                # Metadatos de diagnóstico; no participan en la selección del pick.
                "favorite_side": favorite_side, "is_favorite": side == favorite_side if favorite_side else None,
            })
    for market_name, pred_block, lines, odds_lines, shrink, exclude_sides in (
        ("Corners Over/Under", pred["corners"], CORNERS_TOTAL_LINES, odds_corners, shrink_corners, exclude_corners_sides),
        ("Cards Over/Under", pred["cards"], CARDS_TOTAL_LINES, odds_cards, shrink_cards, exclude_cards_sides),
    ):
        for line in lines:
            o = odds_lines.get(line)
            if o is None:
                continue
            p_over_raw = pred_block["total_over"][line]
            over_o, under_o = o.get("over"), o.get("under")
            vig_sum_line = (1.0 / over_o["odds"] if over_o else 0.0) + (1.0 / under_o["odds"] if under_o else 0.0)
            if "over" not in exclude_sides and over_o and over_o["n_bookmakers"] >= MIN_BOOKMAKERS:
                p_over_devig = (1.0 / over_o["odds"]) / vig_sum_line if vig_sum_line else 1.0 / over_o["odds"]
                p_over = shrink_prob(p_over_raw, p_over_devig, shrink)
                ev_over = p_over * over_o["odds"] - 1.0
                if ev_over > min_ev:
                    candidates.append({
                        "fixture_id": fixture_id, "league_id": league_id, "market": market_name,
                        "seleccion": f"Over {line}", "linea": line, "p_modelo": p_over, "cuota": over_o["odds"], "ev": ev_over,
                    })
            if "under" not in exclude_sides and under_o and under_o["n_bookmakers"] >= MIN_BOOKMAKERS:
                p_under_devig = (1.0 / under_o["odds"]) / vig_sum_line if vig_sum_line else 1.0 / under_o["odds"]
                p_under = shrink_prob(1.0 - p_over_raw, p_under_devig, shrink)
                ev_under = p_under * under_o["odds"] - 1.0
                if ev_under > min_ev:
                    candidates.append({
                        "fixture_id": fixture_id, "league_id": league_id, "market": market_name,
                        "seleccion": f"Under {line}", "linea": line, "p_modelo": p_under, "cuota": under_o["odds"], "ev": ev_under,
                    })
    return candidates


# ---------------------------------------------------------------------------
# Re-entrenamiento con corte temporal, por liga
# ---------------------------------------------------------------------------

def load_1x2_odds_batch(conn, fixture_ids: list[int]) -> dict[int, dict]:
    if not fixture_ids:
        return {}
    placeholders = ",".join("?" * len(fixture_ids))
    rows = conn.execute(
        f"SELECT fixture_id, {X12_LABEL_SQL} AS side, avg(value), count(DISTINCT bookmaker_id) FROM odds "
        f"WHERE fixture_id IN ({placeholders}) AND {X12_FILTER_SQL} GROUP BY 1, 2",
        fixture_ids,
    ).fetchall()
    out: dict[int, dict] = defaultdict(dict)
    for fid, side, avg_odds, n in rows:
        out[fid][side] = {"odds": float(avg_odds), "n_bookmakers": int(n)}
    return out


def build_market_lambda_by_fixture(conn, fixture_ids: list[int]) -> dict[int, tuple[float, float]]:
    """Para cada fixture con cuota 1X2 verificada en los 3 lados, el lambda
    home/away IMPLICITO del mercado (MarketBaseline: el punto de la grilla
    Poisson que reproduce las probabilidades de-vigorizadas de la cuota).
    Esto convierte "cuota cruda" en una señal en la MISMA escala que
    base_lambda del Dixon-Coles, para que el residual booster la use como
    feature (no solo para comparar al final, como hace shrink_prob)."""
    odds_batch = load_1x2_odds_batch(conn, fixture_ids)
    mb = MarketBaseline()
    out: dict[int, tuple[float, float]] = {}
    for fid, sides in odds_batch.items():
        if not all(s in sides and sides[s]["n_bookmakers"] >= MIN_BOOKMAKERS for s in ("home", "draw", "away")):
            continue
        pred = mb.predict_from_odds(sides["home"]["odds"], sides["draw"]["odds"], sides["away"]["odds"])
        out[fid] = (pred.lambda_home, pred.lambda_away)
    return out


def _augment_with_market_feature(rows, market_lambda_by_fixture: dict[int, tuple[float, float]]):
    out = []
    for r in rows:
        mkt = market_lambda_by_fixture.get(r.fixture_id)
        if mkt is None:
            own_mkt_lambda, opp_mkt_lambda = math.nan, math.nan
        else:
            lam_home, lam_away = mkt
            own_mkt_lambda = lam_home if r.is_home else lam_away
            opp_mkt_lambda = lam_away if r.is_home else lam_home
        out.append(replace(r, features=r.features + (own_mkt_lambda, opp_mkt_lambda)))
    return out


def _fit_dc_with_residual(
    conn, target_rows, train_rows, train_ids, test_ids, league_id: int, dc_config: DixonColesConfig, residual_feature_names,
    market_aware: bool = False,
) -> dict[int, dict]:
    """DC (xi + home_advantage, SOLO con TRAIN) + residual LightGBM (arbitro,
    SOT, H2H, elo, forma -- mismo set que Bundesliga, league-agnostico)
    reentrenado tambien SOLO con TRAIN. Devuelve lines por fixture_id de TEST.

    ``market_aware``: agrega 2 features (lambda implicito del mercado 1X2,
    propio/rival) al residual -- el booster aprende CUANDO confiar en su
    propia senial vs. acercarse al mercado, en vez de un shrinkage fijo
    (que en La Liga empeoraba el ROI de goles -- ver backtest)."""
    dc_params = fit_dixon_coles(train_rows, league_id, dc_config)
    dc_model = DixonColesModel(dc_config)
    dc_model._params = {league_id: dc_params}

    residual_rows_all = build_generic_residual_rows(conn, target_rows, league_id, dc_model)
    residual_feature_names = tuple(residual_feature_names)
    if market_aware:
        market_lambda_by_fixture = build_market_lambda_by_fixture(conn, [r.fixture_id for r in target_rows])
        residual_rows_all = _augment_with_market_feature(residual_rows_all, market_lambda_by_fixture)
        residual_feature_names = residual_feature_names + ("market_lambda_own", "market_lambda_opp")

    residual_train = [r for r in residual_rows_all if r.fixture_id in train_ids]
    residual_test = [r for r in residual_rows_all if r.fixture_id in test_ids]
    residual_model = ResidualBoostModel(residual_feature_names)
    residual_model.fit(residual_train)
    corrected = residual_model.predict_batch([r.base_lambda for r in residual_test], [r.features for r in residual_test])

    by_fixture: dict[int, dict] = defaultdict(dict)
    for r, lam in zip(residual_test, corrected):
        by_fixture[r.fixture_id]["home" if r.is_home else "away"] = lam
    out: dict[int, dict] = {}
    for fixture_id, lams in by_fixture.items():
        if "home" not in lams or "away" not in lams:
            continue
        matrix = _score_matrix_with_tau(lams["home"], lams["away"], dc_params.rho)
        out[fixture_id] = GoalPrediction(lambda_home=lams["home"], lambda_away=lams["away"], score_matrix=matrix, rho=dc_params.rho)
    return out


def predict_goals_test(
    conn, league_id: int, manifest: dict, cutoff: datetime, target_rows, train_rows, test_rows,
    force_goals_residual: bool = False, goals_residual_market_aware: bool = False,
) -> dict[int, GoalPrediction]:
    """Prediccion del modelo de goles de produccion (entrenado solo con
    TRAIN) para cada partido de TEST, completa (lambdas + matriz de
    marcadores), no solo las lineas -- la usan mercados que necesitan la
    distribucion de diferencia de goles (scripts/backtest_asian_handicap.py)."""
    train_ids = {r.fixture_id for r in train_rows}
    test_ids = {r.fixture_id for r in test_rows}
    g_cfg = manifest["markets"]["goals"]
    preds: dict[int, GoalPrediction] = {}

    if g_cfg["model"] == "team_poisson":
        tp_config = TeamMeanPoissonConfig(**g_cfg["config"])
        tp_model = TeamMeanPoisson(tp_config)
        for row in target_rows:  # cronologico: predice ANTES de actualizar con el resultado real
            if row.starting_at > cutoff and row.fixture_id in test_ids:
                preds[row.fixture_id] = tp_model.predict(row.home_team_id, row.away_team_id, row.league_id, row.starting_at)
            tp_model.update(row)

    elif g_cfg["model"] == "dixon_coles":
        dc_config = DixonColesConfig(**g_cfg["config"])
        if force_goals_residual:
            preds = _fit_dc_with_residual(
                conn, target_rows, train_rows, train_ids, test_ids, league_id, dc_config, GENERIC_RESIDUAL_FEATURE_NAMES,
                market_aware=goals_residual_market_aware,
            )
        else:
            dc_params = fit_dixon_coles(train_rows, league_id, dc_config)
            dc_model = DixonColesModel(dc_config)
            dc_model._params = {league_id: dc_params}
            for row in test_rows:
                preds[row.fixture_id] = dc_model.predict(row.home_team_id, row.away_team_id, league_id)

    elif g_cfg["model"] == "dixon_coles_residual":
        dc_config = DixonColesConfig(**g_cfg["dc_config"])
        preds = _fit_dc_with_residual(
            conn, target_rows, train_rows, train_ids, test_ids, league_id, dc_config, g_cfg["residual_feature_names"]
        )
    else:
        raise ValueError(f"Modelo de goles desconocido: {g_cfg['model']}")
    return preds


def backtest_league(
    conn, league_id: int, cutoff: datetime, shrinkage_by_market: dict[str, float] = None,
    force_goals_residual: bool = False, goals_residual_market_aware: bool = False,
    exclude_1x2_sides: tuple[str, ...] = (), exclude_corners_sides: tuple[str, ...] = (), exclude_cards_sides: tuple[str, ...] = (),
    test_end: datetime | None = None,
    corners_override: tuple | None = None, cards_override: tuple | None = None,
    min_ev: float = 0.0,
    as_of: datetime | None = None,
) -> tuple[list[dict], dict]:
    """``as_of``: conservar los partidos YA JUGADOS de una temporada en curso
    (ver clean_league_data.load_clean_fixtures). Sin el, en ligas de
    temporada calendario (Argentina, Brasil, ...) la ventana mas reciente
    pierde la temporada actual entera.

    ``force_goals_residual``: si el manifest de la liga usa Dixon-Coles
    PURO (sin residual, ej. La Liga), probar de todas formas la capa
    residual (xi + arbitro + SOT + H2H, mismo set generico de
    train_bundesliga_production.py) para ver si corrige el sesgo
    direccional que el shrinkage no corrige en el mercado de goles -- NO
    cambia el manifest de produccion, es solo para este backtest."""
    shrinkage_by_market = shrinkage_by_market or DEFAULT_SHRINKAGE_BY_MARKET
    manifest = load_manifest(league_id)
    reg = LEAGUE_REGISTRY[league_id]
    dw = manifest["data_window"]

    df = load_clean_fixtures(conn, league_id=league_id, min_season=dw["min_season"], exclude_seasons=dw["excluded_seasons"], as_of=as_of)
    target_rows = sorted(to_target_rows(df), key=lambda r: (r.starting_at, r.fixture_id))

    train_rows = [r for r in target_rows if r.starting_at <= cutoff]
    test_rows = [r for r in target_rows if r.starting_at > cutoff and (test_end is None or r.starting_at <= test_end)]
    train_ids = {r.fixture_id for r in train_rows}
    test_ids = {r.fixture_id for r in test_rows}
    stats = {"n_train": len(train_rows), "n_test": len(test_rows)}
    if len(test_rows) < 10 or len(train_rows) < 50:
        return [], stats

    goals_pred_by_fixture = {
        fixture_id: pred.lines
        for fixture_id, pred in predict_goals_test(
            conn, league_id, manifest, cutoff, target_rows, train_rows, test_rows,
            force_goals_residual=force_goals_residual, goals_residual_market_aware=goals_residual_market_aware,
        ).items()
    }

    def _count_market_predictions(market_key: str, builder, total_lines: list[float], side_lines: list[float], feature_names_override=None) -> dict[int, dict]:
        rows = builder(conn, target_rows, league_id, None, None) if market_key == "cards" else builder(conn, target_rows, league_id, None)
        train_subset = [r for r in rows if r.fixture_id in train_ids]
        test_subset = [r for r in rows if r.fixture_id in test_ids]
        feature_names = tuple(feature_names_override) if feature_names_override else tuple(manifest["markets"][market_key]["feature_names"])
        model = CountModel(feature_names)
        model.fit(train_subset)
        train_mu = model.predict_batch([r.features for r in train_subset])
        alpha = estimate_alpha_method_of_moments([float(r.value) for r in train_subset], train_mu)
        test_mu = model.predict_batch([r.features for r in test_subset])

        by_fixture_feat: dict[int, dict] = defaultdict(dict)
        by_fixture_actual: dict[int, dict] = defaultdict(dict)
        referee_rate_idx = feature_names.index("referee_card_rate") if market_key == "cards" and "referee_card_rate" in feature_names else None
        referee_effective_idx = feature_names.index("referee_effective_sample") if market_key == "cards" and "referee_effective_sample" in feature_names else None
        train_referee_rates: dict[int, float] = {}
        if referee_rate_idx is not None:
            for r in train_subset:
                value = float(r.features[referee_rate_idx])
                if math.isfinite(value):
                    train_referee_rates[r.fixture_id] = value
        train_referee_rate_median = median(train_referee_rates.values()) if train_referee_rates else None
        for r, mu in zip(test_subset, test_mu):
            side = "home" if r.is_home else "away"
            by_fixture_feat[r.fixture_id][side] = mu
            by_fixture_actual[r.fixture_id][side] = r.value
            if referee_rate_idx is not None:
                by_fixture_feat[r.fixture_id]["referee_card_rate"] = float(r.features[referee_rate_idx])
            if referee_effective_idx is not None:
                by_fixture_feat[r.fixture_id]["referee_effective_sample"] = float(r.features[referee_effective_idx])

        out: dict[int, dict] = {}
        for fixture_id, mus in by_fixture_feat.items():
            if "home" not in mus or "away" not in mus:
                continue
            matrix = build_count_matrix(mus["home"], alpha, mus["away"], alpha)
            lines = derive_count_lines_from_matrix(matrix, total_lines, side_lines)
            actual = by_fixture_actual[fixture_id]
            out[fixture_id] = {
                "total_over": lines.total_over,
                "actual_total": actual.get("home", 0) + actual.get("away", 0),
                "referee_card_rate": mus.get("referee_card_rate"),
                "referee_effective_sample": mus.get("referee_effective_sample"),
                "referee_rate_train_median": train_referee_rate_median,
            }
        return out

    corners_builder = corners_override[0] if corners_override else reg["corners_builder"]
    corners_feat_override = corners_override[1] if corners_override else None
    cards_builder = cards_override[0] if cards_override else reg["cards_builder"]
    cards_feat_override = cards_override[1] if cards_override else None
    corners_pred_by_fixture = _count_market_predictions("corners", corners_builder, CORNERS_TOTAL_LINES, CORNERS_SIDE_LINES, corners_feat_override)
    cards_pred_by_fixture = _count_market_predictions("cards", cards_builder, CARDS_TOTAL_LINES, CARDS_SIDE_LINES, cards_feat_override)

    actual_goals_by_fixture = {r.fixture_id: (r.home_goals, r.away_goals) for r in test_rows}

    candidates: list[dict] = []
    common_fixture_ids = set(goals_pred_by_fixture) | set(corners_pred_by_fixture) | set(cards_pred_by_fixture)
    for fixture_id in common_fixture_ids:
        pred = {
            "goals": goals_pred_by_fixture.get(fixture_id),
            "corners": corners_pred_by_fixture.get(fixture_id),
            "cards": cards_pred_by_fixture.get(fixture_id),
        }
        if pred["goals"] is None or pred["corners"] is None or pred["cards"] is None:
            continue  # requiere los 3 mercados completos, igual que produccion sirve esta liga
        pred_block = {
            "goals": {"p_home_win": pred["goals"].p_home_win, "p_draw": pred["goals"].p_draw, "p_away_win": pred["goals"].p_away},
            "corners": {"total_over": pred["corners"]["total_over"]},
            "cards": {"total_over": pred["cards"]["total_over"]},
        }
        odds_1x2 = load_1x2_odds(conn, fixture_id)
        odds_corners = load_over_under_odds(conn, fixture_id, 67, CORNERS_TOTAL_LINES)
        odds_cards = load_over_under_odds(conn, fixture_id, 255, CARDS_TOTAL_LINES)
        fixture_candidates = build_candidates(
            fixture_id, league_id, pred_block, odds_1x2, odds_corners, odds_cards, shrinkage_by_market,
            exclude_1x2_sides, exclude_corners_sides, exclude_cards_sides, min_ev=min_ev,
        )

        home_g, away_g = actual_goals_by_fixture[fixture_id]
        actual_outcome_1x2 = "home" if home_g > away_g else ("away" if home_g < away_g else "draw")
        actual_corners_total = corners_pred_by_fixture[fixture_id]["actual_total"]
        actual_cards_total = cards_pred_by_fixture[fixture_id]["actual_total"]

        for c in fixture_candidates:
            if c["market"] == "Cards Over/Under":
                # La tasa del árbitro es la feature prepartido del modelo,
                # construida con su historial anterior al fixture.
                c["referee_card_rate"] = cards_pred_by_fixture[fixture_id].get("referee_card_rate")
                c["referee_effective_sample"] = cards_pred_by_fixture[fixture_id].get("referee_effective_sample")
                c["referee_rate_train_median"] = cards_pred_by_fixture[fixture_id].get("referee_rate_train_median")
            if c["market"] == "1X2 (goles)":
                gano = c["seleccion"] == actual_outcome_1x2
            elif c["market"] == "Corners Over/Under":
                gano = (actual_corners_total > c["linea"]) if c["seleccion"].startswith("Over") else (actual_corners_total < c["linea"])
            else:
                gano = (actual_cards_total > c["linea"]) if c["seleccion"].startswith("Over") else (actual_cards_total < c["linea"])
            c["gano"] = gano
            c["profit"] = (c["cuota"] - 1.0) if gano else -1.0
            candidates.append(c)

    return candidates, stats


def summarize(picks: list[dict]) -> dict:
    n = len(picks)
    wins = sum(1 for p in picks if p["gano"])
    stake = float(n)
    profit = sum(p["profit"] for p in picks)
    roi = (profit / stake * 100.0) if stake else 0.0
    return {"n": n, "wins": wins, "losses": n - wins, "stake": stake, "profit": profit, "roi_pct": roi}


def print_table(title: str, groups: dict[str, list[dict]]) -> None:
    print(f"\n{title}")
    print(f"{'grupo':<24} {'n':>6} {'G/P':>9} {'profit':>10} {'ROI':>9}")
    for key in sorted(groups, key=lambda k: -summarize(groups[k])["n"]):
        s = summarize(groups[key])
        print(f"{key:<24} {s['n']:>6} {s['wins']:>3}/{s['losses']:<3} {s['profit']:>+9.2f}u {s['roi_pct']:>+8.2f}%")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cutoff", required=True, help="YYYY-MM-DD -- entrena solo con partidos hasta esta fecha, prueba en los posteriores")
    parser.add_argument("--test-end", default=None, help="YYYY-MM-DD -- acota el final de la ventana de test (para que no se solape con otra ventana ya usada).")
    parser.add_argument("--league-ids", default=",".join(str(l) for l in V1_LEAGUE_IDS), help="Lista separada por comas de league_id (deben existir en predict_per_league.LEAGUE_REGISTRY). Default: las 7 V1.")
    parser.add_argument("--shrinkage", type=float, default=0.0, help="Default global para los 3 mercados (lo sobreescriben --shrinkage-goals/corners/cards si se pasan).")
    parser.add_argument("--shrinkage-goals", type=float, default=None)
    parser.add_argument("--shrinkage-corners", type=float, default=None)
    parser.add_argument("--shrinkage-cards", type=float, default=None)
    parser.add_argument("--tag", default=None, help="Sufijo del archivo de salida en picks_log/ (default: las league_ids + shrinkage).")
    parser.add_argument("--force-goals-residual", action="store_true", help="Probar capa residual (xi+arbitro+SOT+H2H) en ligas con DC puro, ej. La Liga.")
    parser.add_argument("--goals-residual-market-aware", action="store_true", help="Con --force-goals-residual: agrega lambda implicito del mercado 1X2 como feature del residual.")
    parser.add_argument("--exclude-1x2-sides", default="", help="Lados de 1X2 separados por coma a excluir siempre del filtro EV>0 (ej. 'draw').")
    parser.add_argument("--exclude-corners-sides", default="", help="'over'/'under' separados por coma a excluir en Corners.")
    parser.add_argument("--exclude-cards-sides", default="", help="'over'/'under' separados por coma a excluir en Cards.")
    parser.add_argument("--include-in-progress", action="store_true", help="Incluir los partidos ya jugados de temporadas en curso (por defecto se descarta la temporada entera).")
    parser.add_argument("--min-ev", type=float, default=0.0, help="Umbral de EV para quedar en el output (default 0.0 = comportamiento normal). Pasar algo muy negativo (ej. -1.0) para volcar TODAS las combinaciones evaluadas, usado por scripts/analyze_calibration.py.")
    args = parser.parse_args()
    cutoff = datetime.strptime(args.cutoff, "%Y-%m-%d")
    league_ids = [int(x) for x in args.league_ids.split(",")]
    shrinkage_by_market = {
        "goals": args.shrinkage_goals if args.shrinkage_goals is not None else args.shrinkage,
        "corners": args.shrinkage_corners if args.shrinkage_corners is not None else args.shrinkage,
        "cards": args.shrinkage_cards if args.shrinkage_cards is not None else args.shrinkage,
    }
    exclude_1x2_sides = tuple(s for s in args.exclude_1x2_sides.split(",") if s)
    exclude_corners_sides = tuple(s for s in args.exclude_corners_sides.split(",") if s)
    exclude_cards_sides = tuple(s for s in args.exclude_cards_sides.split(",") if s)
    test_end = datetime.strptime(args.test_end, "%Y-%m-%d") if args.test_end else None

    conn = duckdb.connect(str(DB_PATH), read_only=True)

    all_picks: list[dict] = []
    per_league_stats = {}
    for league_id in league_ids:
        print(f"== Liga {league_id}: reentrenando hasta {args.cutoff}, prediciendo despues (shrinkage={shrinkage_by_market}, exclude_1x2={exclude_1x2_sides}, exclude_corners={exclude_corners_sides}, exclude_cards={exclude_cards_sides}) ==")
        picks, stats = backtest_league(
            conn, league_id, cutoff, shrinkage_by_market=shrinkage_by_market,
            force_goals_residual=args.force_goals_residual, goals_residual_market_aware=args.goals_residual_market_aware,
            exclude_1x2_sides=exclude_1x2_sides, exclude_corners_sides=exclude_corners_sides, exclude_cards_sides=exclude_cards_sides,
            test_end=test_end, min_ev=args.min_ev,
            as_of=datetime.now() if args.include_in_progress else None,
        )
        per_league_stats[league_id] = stats
        print(f"   train={stats['n_train']} test={stats['n_test']} -> {len(picks)} picks EV>0 con cuota verificada")
        all_picks.extend(picks)

    print("\n" + "=" * 78)
    print(f"Backtest historico -- corte {args.cutoff}, shrinkage={shrinkage_by_market} (reentrenado sin leakage)")
    print("=" * 78)
    overall = summarize(all_picks)
    print(f"TOTAL: {overall['wins']}/{overall['losses']} (G/P) | profit {overall['profit']:+.2f}u | ROI {overall['roi_pct']:+.2f}%  (n={overall['n']})")

    by_market: dict[str, list[dict]] = defaultdict(list)
    by_league: dict[str, list[dict]] = defaultdict(list)
    for p in all_picks:
        by_market[p["market"]].append(p)
        by_league[f"liga {p['league_id']}"].append(p)
    print_table("Por mercado:", by_market)
    print_table("Por liga:", by_league)

    tag = args.tag or f"{'-'.join(args.league_ids.split(','))}_sh{args.shrinkage:g}"
    out_path = REPO_ROOT / "picks_log" / f"backtest_historico_{tag}_{args.cutoff}.json"
    out_path.write_text(
        json.dumps({"cutoff": args.cutoff, "shrinkage": args.shrinkage, "per_league_stats": per_league_stats, "overall": overall, "picks": all_picks}, indent=2, default=str),
        encoding="utf-8",
    )
    print(f"\nDetalle guardado en {out_path}")


if __name__ == "__main__":
    main()
