"""Experimento 2026-10-28: modelo DISTINTO para goles -- LightGBM-NB2
(el mismo enfoque ya usado en produccion para Corners/Cards,
`models/count_model.py` + `models/count_lines.py`), nunca antes probado
para goles, donde el pipeline actual solo usa team_poisson o Dixon-Coles
(Poisson bivariado independiente con matriz de marcador fija).

Diferencia de fondo: en vez de una matriz de marcador Poisson con
correccion tau de bajo puntaje (Dixon-Coles), este modelo aprende
mu_home/mu_away directamente con un booster LightGBM (objetivo Poisson,
igual que corners/cards) sobre features de forma/Elo/contexto/H2H, y
permite sobredispersion NB2 (alpha estimado por metodo de momentos sobre
los residuos de entrenamiento) en vez de asumir varianza=media (Poisson
puro). Reusa el feature set ya construido para el residual de Dixon-Coles
(scripts/train_goals_residual_single_league.py::build_feature_tables /
residual_features) -- mismo insumo, booster distinto.

Validacion: mismas 3 ventanas disjuntas que el resto del proyecto
(scripts/experiment_goals_over_under.py), evaluando EV>0 contra las cuotas
reales de Goals Over/Under (market_id=80) -- nunca contra el backtest del
modelo actual.

Uso:
    python scripts/experiment_goals_lgbm_nb.py --league-id 345
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime

import duckdb

from features.build_elo_features import build_elo_features
from features.build_context_features import ContextMatchRow, build_context_features
from features.build_form_features import FormConfig, build_form_features, goals_target_to_stat_rows
from features.build_h2h_features import H2HConfig, H2HMatchRow, build_h2h_features
from features.elo import EloConfig
from features.team_match_stats import build_possession_stat_rows, build_shots_on_target_stat_rows
from features.build_lineup_features import XIConfig, build_xi_features, load_lineup_inputs
from models.count_dispersion import estimate_alpha_method_of_moments
from models.count_lines import build_count_matrix, derive_count_lines_from_matrix
from models.count_model import CountFeatureRow, CountModel, DEFAULT_LGBM_PARAMS
from scripts.clean_league_data import load_clean_fixtures
from scripts.experiment_goals_over_under import GOAL_LINES, MIN_BOOKMAKERS, load_goals_ou_odds
from scripts.train_goals_residual_single_league import GOALS_FORM_PRIOR
from scripts.train_goals_single_league import to_target_rows

REPO_ROOT_DB = "data/football.duckdb"

WINDOWS = [
    ("2019-10-24", "2021-10-24", "W0"),
    ("2021-10-24", "2023-10-24", "W1"),
    ("2023-10-24", "2025-10-24", "W2"),
]

BASE_FEATURE_NAMES = (
    "elo_diff", "opp_elo", "rest_days", "matches_last_14d", "league_position",
    "is_first_match_of_season", "h2h_goals_for_rate", "h2h_effective_sample", "is_home",
    "own_goals_for_rate", "own_goals_against_rate", "opp_goals_for_rate", "opp_goals_against_rate",
)

LGBM_PRESETS = {
    "default": dict(DEFAULT_LGBM_PARAMS),
    "reg": dict(DEFAULT_LGBM_PARAMS, num_leaves=7, min_data_in_leaf=40, learning_rate=0.03, num_iterations=150),
    "reg2": dict(DEFAULT_LGBM_PARAMS, num_leaves=5, min_data_in_leaf=60, learning_rate=0.02, num_iterations=100),
}


def build_feature_tables_v2(conn, target_rows, league_id: int, half_life_days: float, extra_feature: str | None):
    elo_by_fixture = {f.fixture_id: (f.home_elo_prior, f.away_elo_prior) for f in build_elo_features(target_rows, EloConfig())}

    ctx_rows = [
        ContextMatchRow(
            fixture_id=r.fixture_id, league_id=r.league_id, season_id=r.season_id,
            starting_at=r.starting_at, home_team_id=r.home_team_id, away_team_id=r.away_team_id,
            home_goals=r.home_goals, away_goals=r.away_goals, is_cup_competition=False,
        )
        for r in target_rows
    ]
    ctx_by_key = {(f.fixture_id, f.team_id): f for f in build_context_features(ctx_rows)}

    h2h_rows = [
        H2HMatchRow(fixture_id=r.fixture_id, league_id=r.league_id, starting_at=r.starting_at,
                     home_team_id=r.home_team_id, away_team_id=r.away_team_id,
                     home_goals=r.home_goals, away_goals=r.away_goals)
        for r in target_rows
    ]
    h2h_by_key = {(f.fixture_id, f.team_id): f for f in build_h2h_features(h2h_rows, H2HConfig())}

    goals_form = build_form_features(
        goals_target_to_stat_rows(target_rows), elo_by_fixture,
        FormConfig(half_life_days=half_life_days, season_reset_retain_fraction=0.5, absolute_cold_start_prior=GOALS_FORM_PRIOR),
    )
    goals_by_key = {(f.fixture_id, f.team_id): f for f in goals_form}

    extra_by_key = {}
    if extra_feature in ("sot", "possession"):
        allowed_ids = {r.fixture_id for r in target_rows}
        if extra_feature == "sot":
            stat_rows = [r for r in build_shots_on_target_stat_rows(conn) if r.league_id == league_id and r.fixture_id in allowed_ids]
            cfg = FormConfig(half_life_days=half_life_days, season_reset_retain_fraction=0.5, absolute_cold_start_prior=4.0)
        else:
            stat_rows = [r for r in build_possession_stat_rows(conn) if r.league_id == league_id and r.fixture_id in allowed_ids]
            cfg = FormConfig(half_life_days=half_life_days, season_reset_retain_fraction=0.5, absolute_cold_start_prior=50.0)
        extra_form = build_form_features(stat_rows, elo_by_fixture, cfg)
        extra_by_key = {(f.fixture_id, f.team_id): f for f in extra_form}
    elif extra_feature == "xi":
        lineup_rows, quality_rows, fixture_rows = load_lineup_inputs(conn)
        xi_rows = build_xi_features(lineup_rows, quality_rows, fixture_rows, XIConfig())
        allowed_ids = {r.fixture_id for r in target_rows}
        extra_by_key = {(f.fixture_id, f.team_id): f for f in xi_rows if f.fixture_id in allowed_ids}
    return elo_by_fixture, ctx_by_key, h2h_by_key, goals_by_key, extra_by_key


def residual_features_v2(fixture_id, team_id, opp_id, is_home, elo_by_fixture, ctx_by_key, h2h_by_key, goals_by_key, extra_by_key, extra_feature):
    own_ctx = ctx_by_key.get((fixture_id, team_id))
    if own_ctx is None:
        return None
    own_elo, away_elo = elo_by_fixture.get(fixture_id, (1500.0, 1500.0))
    own_elo_val = own_elo if is_home else away_elo
    opp_elo_val = away_elo if is_home else own_elo
    h2h = h2h_by_key.get((fixture_id, team_id))
    own_g = goals_by_key.get((fixture_id, team_id))
    opp_g = goals_by_key.get((fixture_id, opp_id))
    feats = (
        own_elo_val - opp_elo_val, opp_elo_val,
        float(own_ctx.rest_days) if own_ctx.rest_days is not None else 7.0,
        float(own_ctx.matches_last_14_days), float(own_ctx.league_position_before),
        1.0 if own_ctx.is_first_match_of_season else 0.0,
        h2h.h2h_goals_for_rate if h2h else 1.3, h2h.h2h_effective_sample if h2h else 0.0,
        1.0 if is_home else 0.0,
        own_g.value_for_rate if own_g else GOALS_FORM_PRIOR,
        own_g.value_against_rate if own_g else GOALS_FORM_PRIOR,
        opp_g.value_for_rate if opp_g else GOALS_FORM_PRIOR,
        opp_g.value_against_rate if opp_g else GOALS_FORM_PRIOR,
    )
    if extra_feature in ("sot", "possession"):
        own_e = extra_by_key.get((fixture_id, team_id))
        opp_e = extra_by_key.get((fixture_id, opp_id))
        default_extra = 50.0 if extra_feature == "possession" else 4.0
        feats = feats + (
            own_e.value_for_rate if own_e else default_extra,
            opp_e.value_against_rate if opp_e else default_extra,
        )
    elif extra_feature == "xi":
        own_xi = extra_by_key.get((fixture_id, team_id))
        if own_xi is not None and own_xi.xi_available:
            feats = feats + (
                own_xi.xi_continuity, own_xi.xi_delta, own_xi.xi_attenuation,
                own_xi.xi_usual_absent_weight, float(own_xi.xi_new_starters_count),
            )
        else:
            feats = feats + (0.5, 0.0, 0.0, 0.0, 0.0)
    return feats


def build_goals_count_rows(target_rows, league_id: int, feature_tables, extra_feature: str | None) -> list[CountFeatureRow]:
    elo_by_fixture, ctx_by_key, h2h_by_key, goals_by_key, extra_by_key = feature_tables
    rows: list[CountFeatureRow] = []
    for r in target_rows:
        for team_id, opp_id, own_goals, is_home in (
            (r.home_team_id, r.away_team_id, r.home_goals, True),
            (r.away_team_id, r.home_team_id, r.away_goals, False),
        ):
            feats = residual_features_v2(r.fixture_id, team_id, opp_id, is_home, elo_by_fixture, ctx_by_key, h2h_by_key, goals_by_key, extra_by_key, extra_feature)
            if feats is None:
                continue
            rows.append(
                CountFeatureRow(
                    fixture_id=r.fixture_id, league_id=league_id, starting_at=r.starting_at,
                    team_id=team_id, is_home=is_home, value=own_goals, features=feats,
                )
            )
    return rows


def run_window(conn, league_id: int, rows: list[CountFeatureRow], cutoff: datetime, test_end: datetime, label: str, feature_names: tuple, lgbm_preset: str, quiet: bool = False):
    train = [r for r in rows if r.starting_at <= cutoff]
    block = [r for r in rows if cutoff < r.starting_at <= test_end]
    if len(block) < 20 or len(train) < 100:
        if not quiet:
            print(f"  {label}: muy pocas filas (train={len(train)} block={len(block)}), se salta")
        return None

    from models.count_model import CountModelConfig

    model = CountModel(feature_names, CountModelConfig(lgbm_params=LGBM_PRESETS[lgbm_preset]))
    model.fit(train)

    train_mu = model.predict_batch([r.features for r in train])
    alpha = estimate_alpha_method_of_moments([float(r.value) for r in train], train_mu)

    block_mu = model.predict_batch([r.features for r in block])
    mu_by_key = {(r.fixture_id, r.is_home): mu for r, mu in zip(block, block_mu)}
    value_by_key = {(r.fixture_id, r.is_home): r.value for r in block}

    fixture_ids = {r.fixture_id for r in block}
    picks = []
    for fixture_id in fixture_ids:
        mu_h, mu_a = mu_by_key.get((fixture_id, True)), mu_by_key.get((fixture_id, False))
        if mu_h is None or mu_a is None:
            continue
        actual_total = value_by_key[(fixture_id, True)] + value_by_key[(fixture_id, False)]
        matrix = build_count_matrix(mu_h, alpha, mu_a, alpha, max_count=10)
        lines = derive_count_lines_from_matrix(matrix, GOAL_LINES, [])

        odds_lines = load_goals_ou_odds(conn, fixture_id)
        for line in GOAL_LINES:
            o = odds_lines.get(line)
            if o is None:
                continue
            p_over = lines.total_over[line]
            over_o, under_o = o.get("over"), o.get("under")
            if over_o and over_o["n_bookmakers"] >= MIN_BOOKMAKERS:
                ev = p_over * over_o["odds"] - 1.0
                if ev > 0:
                    gano = actual_total > line
                    profit = (over_o["odds"] - 1.0) if gano else -1.0
                    picks.append({"linea": line, "lado": "Over", "profit": profit})
            if under_o and under_o["n_bookmakers"] >= MIN_BOOKMAKERS:
                ev = (1.0 - p_over) * under_o["odds"] - 1.0
                if ev > 0:
                    gano = actual_total < line
                    profit = (under_o["odds"] - 1.0) if gano else -1.0
                    picks.append({"linea": line, "lado": "Under", "profit": profit})

    if not picks:
        if not quiet:
            print(f"  {label}: 0 picks EV>0  (alpha={alpha:.3f})")
        return picks
    n = len(picks)
    profit = sum(p["profit"] for p in picks)
    if not quiet:
        print(f"  {label}: TOTAL n={n:>5} roi={profit/n*100:>+7.2f}%  (profit={profit:+.2f}u, alpha={alpha:.3f})")
        for lado in ("Over", "Under"):
            sub = [p for p in picks if p["lado"] == lado]
            if sub:
                pn, pp = len(sub), sum(p["profit"] for p in sub)
                print(f"      {lado:<6} n={pn:>5} roi={pp/pn*100:>+7.2f}%")
            for line in GOAL_LINES:
                subl = [p for p in sub if p["linea"] == line]
                if len(subl) >= 10:
                    ln, lp = len(subl), sum(p["profit"] for p in subl)
                    print(f"         linea {line}: n={ln:>4} roi={lp/ln*100:>+7.2f}%")
    return picks


def extra_feature_names(extra_feature: str | None) -> tuple:
    if extra_feature in ("sot", "possession"):
        return ("extra_for", "extra_against")
    if extra_feature == "xi":
        return ("xi_continuity", "xi_delta", "xi_attenuation", "xi_usual_absent_weight", "xi_new_starters_count")
    return ()


def load_rows(conn, league_id: int, min_season, exclude_season, half_life_days: float, extra_feature: str | None, feature_names: tuple):
    df = load_clean_fixtures(conn, league_id=league_id, min_season=min_season, exclude_seasons=exclude_season)
    target_rows = sorted(to_target_rows(df), key=lambda r: (r.starting_at, r.fixture_id))
    feature_tables = build_feature_tables_v2(conn, target_rows, league_id, half_life_days, extra_feature)
    rows = build_goals_count_rows(target_rows, league_id, feature_tables, extra_feature)
    rows.sort(key=lambda r: (r.starting_at, r.fixture_id))
    return rows


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--league-id", type=int, required=True)
    parser.add_argument("--min-season", default=None)
    parser.add_argument("--exclude-season", action="append", default=[])
    parser.add_argument("--half-life", type=float, default=60.0)
    parser.add_argument("--lgbm-preset", choices=list(LGBM_PRESETS), default="default")
    parser.add_argument("--extra-feature", choices=["sot", "possession", "xi"], default=None)
    args = parser.parse_args()

    conn = duckdb.connect(REPO_ROOT_DB, read_only=True)
    feature_names = BASE_FEATURE_NAMES + extra_feature_names(args.extra_feature)
    rows = load_rows(conn, args.league_id, args.min_season, args.exclude_season, args.half_life, args.extra_feature, feature_names)
    print(f"Goals Over/Under -- liga {args.league_id}, modelo=lightgbm_nb2 half_life={args.half_life} preset={args.lgbm_preset} extra={args.extra_feature} ({len(rows)} filas)")

    for cutoff_str, test_end_str, label in WINDOWS:
        cutoff = datetime.strptime(cutoff_str, "%Y-%m-%d")
        test_end = datetime.strptime(test_end_str, "%Y-%m-%d")
        run_window(conn, args.league_id, rows, cutoff, test_end, f"{label} ({cutoff_str}->{test_end_str})", feature_names, args.lgbm_preset)


if __name__ == "__main__":
    main()
