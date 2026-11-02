"""Forma reciente explicita (ultimos 5/10 partidos) para La Liga (564), a
pedido del usuario: "darle cierto peso a sus ultimos 5/10 partidos para
ver su estado de forma actual" en Goles (1X2), Corners y Cards.

Punto de partida (confirmado leyendo el codigo antes de escribir esto):
- Corners y Cards YA usan own_{corners,cards}_rolling5 como feature (el
  motor generico de features/build_form_features.py calcula
  rolling_windows=(3,5,10,20) para TODAS las estadisticas, pero solo la
  ventana de 5 esta expuesta en CORNERS_FEATURE_NAMES/CARDS_FEATURE_NAMES).
  Lo nuevo aca es exponer tambien rolling10 (ya calculado, nunca usado).
- Goles (Dixon-Coles) no tiene ningun concepto de "ultimos N partidos": el
  "capa residual" (xi+arbitro+SOT+H2H) que SI se probo en esta liga
  (ver picks_log/DIAGNOSTICO_LA_LIGA_564.md) usa own_goals_for_rate/
  against_rate (EWMA con decaimiento temporal, no ventana de N partidos) y
  se descarto por "mejora modesta, no decisiva". Nunca se probo agregar
  rolling5/rolling10 de goles (propios y del rival) a ese residual -- es
  la variante genuinamente nueva que se prueba aca.

Valida en las mismas 3 ventanas disjuntas usadas en el resto del proceso
para esta liga (ver experiment_la_liga_enriched_round2.py). Regla de oro
del proyecto: un hallazgo solo cuenta si es positivo en las 3 ventanas.

Uso:
    python scripts/experiment_la_liga_recent_form.py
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

CORNERS_FORM_HALF_LIFE_DAYS = 90.0  # produccion de La Liga
CARDS_FORM_HALF_LIFE_DAYS = 60.0  # produccion de La Liga (default)
GOALS_FORM_PRIOR = 1.337  # copiado de train_bundesliga_production.py

CORNERS_FEATURE_NAMES_ROLLING10 = CORNERS_FEATURE_NAMES + ("own_corners_rolling10",)
CARDS_FEATURE_NAMES_ROLLING10 = CARDS_FEATURE_NAMES + ("own_cards_rolling10",)
GOALS_RESIDUAL_FEATURE_NAMES_ROLLING = BASE_RESIDUAL_FEATURE_NAMES + (
    "own_goals_rolling5", "own_goals_rolling10", "opp_goals_rolling5", "opp_goals_rolling10",
)


def build_corners_rows_rolling10(conn, target_rows, league_id, virtual_row=None, corners_form_half_life_days=CORNERS_FORM_HALF_LIFE_DAYS):
    base = build_corners_rows(conn, target_rows, league_id, corners_form_half_life_days=corners_form_half_life_days, virtual_row=virtual_row)
    elo_by_fixture = {f.fixture_id: (f.home_elo_prior, f.away_elo_prior) for f in build_elo_features(target_rows, EloConfig())}
    stat_rows = [r for r in build_corners_stat_rows(conn) if r.league_id == league_id]
    form = build_form_features(
        stat_rows, elo_by_fixture,
        FormConfig(half_life_days=corners_form_half_life_days, season_reset_retain_fraction=0.7, absolute_cold_start_prior=4.93),
    )
    rolling10_by_key = {(f.fixture_id, f.team_id): f.value_for_rolling.get(10) for f in form}
    out = []
    for r in base:
        r10 = rolling10_by_key.get((r.fixture_id, r.team_id))
        fallback = r.features[0]  # mismo patron de fallback que rolling5: own_corners_for_rate
        out.append(replace(r, features=r.features + (r10 if r10 is not None else fallback,)))
    return out


def build_cards_rows_rolling10(conn, target_rows, league_id, virtual_row=None, virtual_referee_id=None, cards_form_half_life_days=CARDS_FORM_HALF_LIFE_DAYS):
    base = build_cards_rows(conn, target_rows, league_id, cards_form_half_life_days=cards_form_half_life_days, virtual_row=virtual_row, virtual_referee_id=virtual_referee_id)
    elo_by_fixture = {f.fixture_id: (f.home_elo_prior, f.away_elo_prior) for f in build_elo_features(target_rows, EloConfig())}
    stat_rows = [r for r in build_cards_stat_rows(conn, build_cards_target(conn)) if r.league_id == league_id]
    form = build_form_features(
        stat_rows, elo_by_fixture,
        FormConfig(half_life_days=cards_form_half_life_days, season_reset_retain_fraction=0.9, absolute_cold_start_prior=2.27),
    )
    rolling10_by_key = {(f.fixture_id, f.team_id): f.value_for_rolling.get(10) for f in form}
    out = []
    for r in base:
        r10 = rolling10_by_key.get((r.fixture_id, r.team_id))
        fallback = r.features[0]  # own_cards_for_rate
        out.append(replace(r, features=r.features + (r10 if r10 is not None else fallback,)))
    return out


def build_residual_rows_with_goals_rolling(conn, target_rows, league_id, dc_model) -> list[ResidualFeatureRow]:
    """Copia de train_bundesliga_production.build_residual_rows + 4
    features nuevas: rolling5/rolling10 de goles, propio y del rival."""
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
        own_g_rate = own_g.value_for_rate if own_g else GOALS_FORM_PRIOR
        opp_g_rate = opp_g.value_for_rate if opp_g else GOALS_FORM_PRIOR
        own_g_r5 = (own_g.value_for_rolling.get(5) if own_g else None)
        own_g_r10 = (own_g.value_for_rolling.get(10) if own_g else None)
        opp_g_r5 = (opp_g.value_for_rolling.get(5) if opp_g else None)
        opp_g_r10 = (opp_g.value_for_rolling.get(10) if opp_g else None)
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
            own_g_rate,
            own_g.value_against_rate if own_g else GOALS_FORM_PRIOR,
            opp_g.value_for_rate if opp_g else GOALS_FORM_PRIOR,
            opp_g.value_against_rate if opp_g else GOALS_FORM_PRIOR,
            own_g_r5 if own_g_r5 is not None else own_g_rate,
            own_g_r10 if own_g_r10 is not None else own_g_rate,
            opp_g_r5 if opp_g_r5 is not None else opp_g_rate,
            opp_g_r10 if opp_g_r10 is not None else opp_g_rate,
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

    run_variant(conn, "BASELINE (produccion actual: sin rolling10, goles sin residual)")

    run_variant(
        conn, "Corners +rolling10",
        corners_override=(build_corners_rows_rolling10, CORNERS_FEATURE_NAMES_ROLLING10),
    )
    run_variant(
        conn, "Cards +rolling10",
        cards_override=(build_cards_rows_rolling10, CARDS_FEATURE_NAMES_ROLLING10),
    )

    # Goles: residual booster con rolling5/rolling10 de goles (propio+rival).
    # Se reusa el harness force_goals_residual=True, pero monkey-parcheando
    # el builder/feature-set genericos que usa internamente (ver
    # backtest_historical_roi_v1._fit_dc_with_residual) para inyectar la
    # variante nueva sin tocar el harness.
    orig_builder = bt.build_generic_residual_rows
    orig_names = bt.GENERIC_RESIDUAL_FEATURE_NAMES
    bt.build_generic_residual_rows = build_residual_rows_with_goals_rolling
    bt.GENERIC_RESIDUAL_FEATURE_NAMES = GOALS_RESIDUAL_FEATURE_NAMES_ROLLING
    try:
        run_variant(conn, "Goles: residual + rolling5/rolling10 (propio+rival)", force_goals_residual=True)
    finally:
        bt.build_generic_residual_rows = orig_builder
        bt.GENERIC_RESIDUAL_FEATURE_NAMES = orig_names


if __name__ == "__main__":
    main()
