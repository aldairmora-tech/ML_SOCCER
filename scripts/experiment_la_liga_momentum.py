"""Ronda 6 de La Liga (564): "momentum" de forma en vez de nivel bruto.

La Ronda 5 (scripts/experiment_la_liga_recent_form.py) probo exponer el
rolling10 crudo (nivel absoluto de los ultimos 10 partidos) y fallo en
los 3 mercados (empeora Corners, mixto en Cards, mejora marginal en
Goles sin rescatar el mercado). Esta ronda prueba una operacionalizacion
distinta de "estado de forma actual": el MOMENTUM, es decir, cuanto se
desvia el nivel de CORTO plazo (rolling5) del nivel de forma de base con
decaimiento que el modelo ya usa (``value_for_rate``) -- "¿el equipo esta
mejor o peor que su propio promedio reciente ponderado?", no el nivel
bruto en si. Propio y del rival, en los 3 mercados.

Valida en las mismas 3 ventanas disjuntas de siempre para esta liga.

Uso:
    python -m scripts.experiment_la_liga_momentum
"""

from dataclasses import replace
from datetime import datetime

import duckdb

import scripts.backtest_historical_roi_v1 as bt
from features.build_context_features import ContextMatchRow, build_context_features
from features.build_elo_features import build_elo_features
from features.build_form_features import FormConfig, build_form_features, goals_target_to_stat_rows
from features.build_h2h_features import H2HConfig, H2HMatchRow, build_h2h_features
from features.build_referee_features import build_referee_card_rate_features
from features.cards_target import build_cards_target
from features.elo import EloConfig
from features.new_stats import build_shots_off_target_stat_rows
from features.referee import RefereeFeatureConfig, RefereeWindowStrategy
from features.team_match_stats import build_cards_stat_rows, build_corners_stat_rows
from models.residual_boost import ResidualFeatureRow
from scripts.backtest_historical_roi_v1 import DB_PATH, backtest_league, summarize
from scripts.train_bundesliga_production import RESIDUAL_FEATURE_NAMES as BASE_RESIDUAL_FEATURE_NAMES
from scripts.train_cards_single_league import CARDS_FEATURE_NAMES, build_cards_rows
from scripts.train_corners_single_league import CORNERS_FEATURE_NAMES, build_corners_rows

LEAGUE_ID = 564
WINDOWS = [
    ("2021-10-24", "2023-10-24", "W1"),
    ("2023-10-24", "2025-10-24", "W2"),
    ("2025-10-24", "2026-10-25", "W3"),
]

CORNERS_FORM_HALF_LIFE_DAYS = 90.0
CARDS_FORM_HALF_LIFE_DAYS = 60.0
GOALS_FORM_PRIOR = 1.337

CORNERS_FEATURE_NAMES_MOMENTUM = CORNERS_FEATURE_NAMES + ("own_corners_momentum5", "opp_corners_momentum5")
CARDS_FEATURE_NAMES_MOMENTUM = CARDS_FEATURE_NAMES + ("own_cards_momentum5", "opp_cards_momentum5")
GOALS_RESIDUAL_FEATURE_NAMES_MOMENTUM = BASE_RESIDUAL_FEATURE_NAMES + ("own_goals_momentum5", "opp_goals_momentum5")


def _form_momentum5(form_by_key, fixture_id, team_id):
    f = form_by_key.get((fixture_id, team_id))
    if f is None:
        return 0.0
    r5 = f.value_for_rolling.get(5)
    return (r5 - f.value_for_rate) if r5 is not None else 0.0


def build_corners_rows_momentum(conn, target_rows, league_id, virtual_row=None, corners_form_half_life_days=CORNERS_FORM_HALF_LIFE_DAYS):
    base = build_corners_rows(conn, target_rows, league_id, corners_form_half_life_days=corners_form_half_life_days, virtual_row=virtual_row)
    elo_by_fixture = {f.fixture_id: (f.home_elo_prior, f.away_elo_prior) for f in build_elo_features(target_rows, EloConfig())}
    stat_rows = [r for r in build_corners_stat_rows(conn) if r.league_id == league_id]
    form = build_form_features(
        stat_rows, elo_by_fixture,
        FormConfig(half_life_days=corners_form_half_life_days, season_reset_retain_fraction=0.7, absolute_cold_start_prior=4.93),
    )
    form_by_key = {(f.fixture_id, f.team_id): f for f in form}
    # CountFeatureRow no trae opp_id -- lo recuperamos agrupando por fixture
    # (siempre hay exactamente 2 filas, home y away, por el loop del builder base).
    by_fixture: dict[int, list] = {}
    for r in base:
        by_fixture.setdefault(r.fixture_id, []).append(r)
    final = []
    for fixture_id, pair in by_fixture.items():
        if len(pair) != 2:
            final.extend(pair)
            continue
        a, b = pair
        own_mom_a = _form_momentum5(form_by_key, fixture_id, a.team_id)
        own_mom_b = _form_momentum5(form_by_key, fixture_id, b.team_id)
        final.append(replace(a, features=a.features + (own_mom_a, own_mom_b)))
        final.append(replace(b, features=b.features + (own_mom_b, own_mom_a)))
    return final


def build_cards_rows_momentum(conn, target_rows, league_id, virtual_row=None, virtual_referee_id=None, cards_form_half_life_days=CARDS_FORM_HALF_LIFE_DAYS):
    base = build_cards_rows(conn, target_rows, league_id, cards_form_half_life_days=cards_form_half_life_days, virtual_row=virtual_row, virtual_referee_id=virtual_referee_id)
    elo_by_fixture = {f.fixture_id: (f.home_elo_prior, f.away_elo_prior) for f in build_elo_features(target_rows, EloConfig())}
    stat_rows = [r for r in build_cards_stat_rows(conn, build_cards_target(conn)) if r.league_id == league_id]
    form = build_form_features(
        stat_rows, elo_by_fixture,
        FormConfig(half_life_days=cards_form_half_life_days, season_reset_retain_fraction=0.9, absolute_cold_start_prior=2.27),
    )
    form_by_key = {(f.fixture_id, f.team_id): f for f in form}
    by_fixture: dict[int, list] = {}
    for r in base:
        by_fixture.setdefault(r.fixture_id, []).append(r)
    final = []
    for fixture_id, pair in by_fixture.items():
        if len(pair) != 2:
            final.extend(pair)
            continue
        a, b = pair
        own_mom_a = _form_momentum5(form_by_key, fixture_id, a.team_id)
        own_mom_b = _form_momentum5(form_by_key, fixture_id, b.team_id)
        final.append(replace(a, features=a.features + (own_mom_a, own_mom_b)))
        final.append(replace(b, features=b.features + (own_mom_b, own_mom_a)))
    return final


def build_residual_rows_with_goals_momentum(conn, target_rows, league_id, dc_model) -> list[ResidualFeatureRow]:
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
        FormConfig(season_reset_retain_fraction=0.5, absolute_cold_start_prior=GOALS_FORM_PRIOR),
    )
    goals_by_key = {(f.fixture_id, f.team_id): f for f in goals_form}

    cards_target_league = [r for r in build_cards_target(conn) if r.league_id == league_id]
    referee_by_fixture = {
        f.fixture_id: f
        for f in build_referee_card_rate_features(
            cards_target_league, RefereeFeatureConfig(strategy=RefereeWindowStrategy.FULL_HISTORY_SHRINKAGE, min_sample=15.0)
        )
    }
    sot_rows = [r for r in build_shots_off_target_stat_rows(conn) if r.league_id == league_id]
    sot_form = build_form_features(sot_rows, elo_by_fixture, FormConfig(season_reset_retain_fraction=0.7, absolute_cold_start_prior=4.3))
    sot_by_key = {(f.fixture_id, f.team_id): f for f in sot_form}

    def _residual_features(fixture_id, team_id, opp_id, is_home):
        own_ctx = ctx_by_key.get((fixture_id, team_id))
        if own_ctx is None:
            return None
        own_elo, away_elo = elo_by_fixture.get(fixture_id, (1500.0, 1500.0))
        own_elo_val = own_elo if is_home else away_elo
        opp_elo_val = away_elo if is_home else own_elo
        ref = referee_by_fixture.get(fixture_id)
        h2h = h2h_by_key.get((fixture_id, team_id))
        own_g = goals_by_key.get((fixture_id, team_id))
        opp_g = goals_by_key.get((fixture_id, opp_id))
        sot = sot_by_key.get((fixture_id, team_id))
        sot_rolling5 = sot.value_for_rolling.get(5) if sot else None
        own_g_mom5 = (own_g.value_for_rolling.get(5) - own_g.value_for_rate) if (own_g and own_g.value_for_rolling.get(5) is not None) else 0.0
        opp_g_mom5 = (opp_g.value_for_rolling.get(5) - opp_g.value_for_rate) if (opp_g and opp_g.value_for_rolling.get(5) is not None) else 0.0
        return (
            own_elo_val - opp_elo_val, opp_elo_val,
            float(own_ctx.rest_days) if own_ctx.rest_days is not None else 7.0,
            float(own_ctx.matches_last_14_days), float(own_ctx.league_position_before),
            1.0 if own_ctx.is_first_match_of_season else 0.0,
            ref.referee_card_rate if ref else 4.7, ref.referee_effective_sample if ref else 0.0,
            h2h.h2h_goals_for_rate if h2h else 1.3, h2h.h2h_effective_sample if h2h else 0.0,
            1.0 if is_home else 0.0,
            sot.value_for_rate if sot else 5.6, sot.value_against_rate if sot else 5.6,
            sot_rolling5 if sot_rolling5 is not None else (sot.value_for_rate if sot else 5.6),
            own_g.value_for_rate if own_g else GOALS_FORM_PRIOR,
            own_g.value_against_rate if own_g else GOALS_FORM_PRIOR,
            opp_g.value_for_rate if opp_g else GOALS_FORM_PRIOR,
            opp_g.value_against_rate if opp_g else GOALS_FORM_PRIOR,
            own_g_mom5, opp_g_mom5,
        )

    rows: list[ResidualFeatureRow] = []
    for r in target_rows:
        pred = dc_model.predict(r.home_team_id, r.away_team_id, r.league_id)
        for team_id, opp_id, own_goals, is_home, base_lambda in (
            (r.home_team_id, r.away_team_id, r.home_goals, True, pred.lambda_home),
            (r.away_team_id, r.home_team_id, r.away_goals, False, pred.lambda_away),
        ):
            feats = _residual_features(r.fixture_id, team_id, opp_id, is_home)
            if feats is None:
                continue
            rows.append(
                ResidualFeatureRow(
                    fixture_id=r.fixture_id, league_id=r.league_id, starting_at=r.starting_at,
                    team_id=team_id, is_home=is_home, value=own_goals, base_lambda=base_lambda, features=feats,
                )
            )
    return rows


def run_variant(conn, label: str, **kwargs) -> None:
    print(f"\n{'=' * 78}\n{label}\n{'=' * 78}")
    for cutoff_str, test_end_str, wlabel in WINDOWS:
        cutoff = datetime.strptime(cutoff_str, "%Y-%m-%d")
        test_end = datetime.strptime(test_end_str, "%Y-%m-%d")
        picks, stats = backtest_league(conn, LEAGUE_ID, cutoff, test_end=test_end, **kwargs)
        overall = summarize(picks)
        print(f"  {wlabel} ({cutoff_str}->{test_end_str}): train={stats['n_train']} test={stats['n_test']} "
              f"-> n={overall['n']} profit={overall['profit']:+.2f}u roi={overall['roi_pct']:+.2f}%")
        for market in ("1X2 (goles)", "Corners Over/Under", "Cards Over/Under"):
            sub = [p for p in picks if p["market"] == market]
            if sub:
                s = summarize(sub)
                print(f"      {market:<20} n={s['n']:>5} roi={s['roi_pct']:>+7.2f}%")


def main() -> None:
    conn = duckdb.connect(str(DB_PATH), read_only=True)

    run_variant(
        conn, "Corners +momentum5 (propio - rival)",
        corners_override=(build_corners_rows_momentum, CORNERS_FEATURE_NAMES_MOMENTUM),
    )
    run_variant(
        conn, "Cards +momentum5 (propio - rival)",
        cards_override=(build_cards_rows_momentum, CARDS_FEATURE_NAMES_MOMENTUM),
    )

    orig_builder = bt.build_generic_residual_rows
    orig_names = bt.GENERIC_RESIDUAL_FEATURE_NAMES
    bt.build_generic_residual_rows = build_residual_rows_with_goals_momentum
    bt.GENERIC_RESIDUAL_FEATURE_NAMES = GOALS_RESIDUAL_FEATURE_NAMES_MOMENTUM
    try:
        run_variant(conn, "Goles: residual + momentum5 (propio+rival)", force_goals_residual=True)
    finally:
        bt.build_generic_residual_rows = orig_builder
        bt.GENERIC_RESIDUAL_FEATURE_NAMES = orig_names


if __name__ == "__main__":
    main()
