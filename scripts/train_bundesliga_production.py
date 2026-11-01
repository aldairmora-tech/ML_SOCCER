"""Ajuste FINAL (toda la historia, sin bloque reservado) de los 3 modelos
de Bundesliga (league_id=82), config validada por walk-forward en esta
sesion. Mismo patron que scripts/train_la_liga_production.py, pero con
decisiones DISTINTAS -- Bundesliga tiene ~2x los partidos de La Liga, lo
que cambia que funciona:

    goles:    Dixon-Coles (xi=0.0005, home_advantage=0.32) + RESIDUAL
              LightGBM completo (arbitro+SOT+forma) -- a diferencia de La
              Liga, aca SI mejora 1X2 y ECE a la vez (mas muestra = el
              residual generaliza en vez de sobreajustar).
    corners:  LightGBM-NB, half_life_days=60 (el default YA era optimo
              aca, a diferencia de La Liga que mejoraba con 90) + trailing-
              reaction.
    tarjetas: LightGBM-NB, half_life_days=30 (mas recencia que el default
              60, al reves que corners) SIN trailing-reaction (no sumo una
              vez aplicado el half_life mas corto -- se solapan).

Uso:
    python scripts/train_bundesliga_production.py
"""

import json
import sys
from pathlib import Path

import duckdb

from features.build_context_features import ContextMatchRow, build_context_features
from features.build_elo_features import build_elo_features
from features.build_form_features import FormConfig, build_form_features, goals_target_to_stat_rows
from features.build_h2h_features import H2HConfig, H2HMatchRow, build_h2h_features
from features.build_referee_features import build_referee_card_rate_features
from features.cards_target import build_cards_target
from features.elo import EloConfig
from features.new_stats import build_shots_off_target_stat_rows
from features.referee import RefereeFeatureConfig, RefereeWindowStrategy
from models.count_dispersion import estimate_alpha_method_of_moments
from models.count_model import CountModel
from models.dixon_coles import DixonColesConfig, DixonColesModel, fit_dixon_coles
from models.residual_boost import ResidualBoostModel, ResidualFeatureRow
from scripts.clean_league_data import load_clean_fixtures
from scripts.train_cards_single_league import CARDS_FEATURE_NAMES as CARDS_FEATURE_NAMES_WITH_TRAILING
from scripts.train_cards_single_league import build_cards_rows
from scripts.train_corners_single_league import CORNERS_FEATURE_NAMES, build_corners_rows
from scripts.train_goals_single_league import to_target_rows

REPO_ROOT = Path(__file__).resolve().parents[1]
DB_PATH = REPO_ROOT / "data" / "football.duckdb"
ARTIFACTS_DIR = REPO_ROOT / "artifacts"

LEAGUE_ID = 82
DC_CONFIG = DixonColesConfig(xi=0.0005, home_advantage=0.32)
CARDS_FORM_HALF_LIFE_DAYS = 30.0
CARDS_FEATURE_NAMES = CARDS_FEATURE_NAMES_WITH_TRAILING[:-2]  # sin own_cards_trailing_rate/leading_rate

RESIDUAL_FEATURE_NAMES = (
    "elo_diff", "opp_elo", "rest_days", "matches_last_14d", "league_position",
    "is_first_match_of_season", "referee_card_rate", "referee_effective_sample",
    "h2h_goals_for_rate", "h2h_effective_sample", "is_home",
    "own_sot_for_rate", "own_sot_against_rate", "own_sot_rolling5",
    "own_goals_for_rate", "own_goals_against_rate", "opp_goals_for_rate", "opp_goals_against_rate",
)
GOALS_FORM_PRIOR = 1.337

WALK_FORWARD_METRICS = {
    "goals": {"model": "dixon_coles_residual", "1x2_log_loss": 1.0139, "totals_log_loss": 0.4984, "ece": 0.0152},
    "corners": {"model": "lightgbm_nb", "log_loss": 0.5658, "auc": 0.7796, "ece": 0.0256},
    "cards": {"model": "lightgbm_nb", "log_loss": 0.4822, "auc": 0.846, "ece": 0.0195},
}


def build_residual_rows(conn, target_rows, league_id, dc_model) -> list[ResidualFeatureRow]:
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


def main() -> None:
    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    conn = duckdb.connect(str(DB_PATH), read_only=True)

    df = load_clean_fixtures(conn, league_id=LEAGUE_ID)
    target_rows = to_target_rows(df)
    print(f"Bundesliga: {len(target_rows)} partidos limpios", file=sys.stderr)

    # ---- goles: Dixon-Coles + residual completo ----
    dc_params = fit_dixon_coles(target_rows, LEAGUE_ID, DC_CONFIG)
    dc_model = DixonColesModel(DC_CONFIG)
    dc_model._params = {LEAGUE_ID: dc_params}
    dc_json = {
        str(LEAGUE_ID): {
            "attack": {str(t): v for t, v in dc_params.attack.items()},
            "defense": {str(t): v for t, v in dc_params.defense.items()},
            "rho": dc_params.rho, "home_advantage": dc_params.home_advantage, "xi": DC_CONFIG.xi,
        }
    }
    (ARTIFACTS_DIR / "bundesliga_82_dixon_coles.json").write_text(json.dumps(dc_json, indent=2), encoding="utf-8", newline="\n")

    residual_rows = build_residual_rows(conn, target_rows, LEAGUE_ID, dc_model)
    residual_model = ResidualBoostModel(RESIDUAL_FEATURE_NAMES)
    residual_model.fit(residual_rows)
    residual_model.booster.save_model(str(ARTIFACTS_DIR / "bundesliga_82_residual_boost_model.txt"))
    (ARTIFACTS_DIR / "bundesliga_82_residual_boost_meta.json").write_text(
        json.dumps({"feature_names": list(RESIDUAL_FEATURE_NAMES)}, indent=2), encoding="utf-8", newline="\n"
    )
    print(f"Goles (Dixon-Coles + residual sobre {len(residual_rows):,} filas) ajustado y guardado.", file=sys.stderr)

    # ---- corners: half_life=60 (default) + trailing-reaction ----
    corners_rows = build_corners_rows(conn, target_rows, LEAGUE_ID)
    corners_model = CountModel(CORNERS_FEATURE_NAMES)
    corners_model.fit(corners_rows)
    corners_mu = corners_model.predict_batch([r.features for r in corners_rows])
    corners_alpha = estimate_alpha_method_of_moments([float(r.value) for r in corners_rows], corners_mu)
    corners_model.booster.save_model(str(ARTIFACTS_DIR / "bundesliga_82_corners_model.txt"))
    (ARTIFACTS_DIR / "bundesliga_82_corners_meta.json").write_text(
        json.dumps({"feature_names": list(CORNERS_FEATURE_NAMES), "alpha": corners_alpha}, indent=2),
        encoding="utf-8", newline="\n",
    )
    print(f"Corners ajustado sobre {len(corners_rows):,} filas y guardado.", file=sys.stderr)

    # ---- tarjetas: half_life=30, sin trailing-reaction ----
    cards_rows = build_cards_rows(conn, target_rows, LEAGUE_ID, cards_form_half_life_days=CARDS_FORM_HALF_LIFE_DAYS, include_trailing=False)
    cards_model = CountModel(CARDS_FEATURE_NAMES)
    cards_model.fit(cards_rows)
    cards_mu = cards_model.predict_batch([r.features for r in cards_rows])
    cards_alpha = estimate_alpha_method_of_moments([float(r.value) for r in cards_rows], cards_mu)
    cards_model.booster.save_model(str(ARTIFACTS_DIR / "bundesliga_82_cards_model.txt"))
    (ARTIFACTS_DIR / "bundesliga_82_cards_meta.json").write_text(
        json.dumps({"feature_names": list(CARDS_FEATURE_NAMES), "alpha": cards_alpha}, indent=2),
        encoding="utf-8", newline="\n",
    )
    print(f"Tarjetas ajustado sobre {len(cards_rows):,} filas y guardado.", file=sys.stderr)

    manifest = {
        "league_id": LEAGUE_ID,
        "league_name": "Bundesliga (Alemania)",
        "data_window": {"min_season": None, "excluded_seasons": [], "n_fixtures": len(target_rows)},
        "markets": {
            "goals": {
                "model": "dixon_coles_residual",
                "dc_config": {"xi": DC_CONFIG.xi, "home_advantage": DC_CONFIG.home_advantage},
                "residual_feature_names": list(RESIDUAL_FEATURE_NAMES),
                "artifact": "bundesliga_82_dixon_coles.json",
                "residual_artifact": "bundesliga_82_residual_boost_model.txt",
            },
            "corners": {
                "model": "lightgbm_nb", "feature_names": list(CORNERS_FEATURE_NAMES),
                "corners_form_half_life_days": 60.0, "trailing_reaction": True, "alpha": corners_alpha,
                "artifact": "bundesliga_82_corners_model.txt", "meta": "bundesliga_82_corners_meta.json",
            },
            "cards": {
                "model": "lightgbm_nb", "feature_names": list(CARDS_FEATURE_NAMES),
                "cards_form_half_life_days": CARDS_FORM_HALF_LIFE_DAYS, "trailing_reaction": False, "alpha": cards_alpha,
                "artifact": "bundesliga_82_cards_model.txt", "meta": "bundesliga_82_cards_meta.json",
            },
        },
        "walk_forward_reference_metrics": WALK_FORWARD_METRICS,
    }
    (ARTIFACTS_DIR / "bundesliga_82_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8", newline="\n")
    print(f"Listo. Artefactos de Bundesliga en {ARTIFACTS_DIR}", file=sys.stderr)


if __name__ == "__main__":
    main()
