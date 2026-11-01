"""Ajuste FINAL (toda la historia desde 2009/2010, sin bloque reservado) de
los 3 modelos de Ligue 1 (league_id=301), config validada por walk-forward
en esta sesion.

    goles:    Dixon-Coles (xi=0.001, home_advantage=0.32), SIN residual.
    corners:  LightGBM-NB, half_life_days=90 + successful_passes (la mejor
              combinacion aislada vista en todas las ligas probadas:
              log_loss 0.5813->0.5753, auc 0.765->0.769, ece 0.0326->0.0250).
    tarjetas: LightGBM-NB, config DEFAULT (half_life=60, sin variables
              nuevas) -- igual que Serie A Italia, esta liga ya estaba
              casi optima de entrada.

Uso:
    python scripts/train_ligue1_production.py
"""

import json
import sys
from pathlib import Path

import duckdb

from features.build_context_features import ContextMatchRow, build_context_features
from features.build_elo_features import build_elo_features
from features.build_form_features import FormConfig, build_form_features
from features.build_style_features import StyleInputRow, build_style_features
from features.corners_target import build_corners_target
from features.elo import EloConfig
from features.team_match_stats import build_corners_stat_rows, build_shots_stat_rows, build_successful_passes_stat_rows
from models.count_dispersion import estimate_alpha_method_of_moments
from models.count_model import CountFeatureRow, CountModel
from models.dixon_coles import DixonColesConfig, fit_dixon_coles
from scripts.clean_league_data import load_clean_fixtures
from scripts.train_cards_single_league import CARDS_FEATURE_NAMES as CARDS_FEATURE_NAMES_WITH_TRAILING
from scripts.train_cards_single_league import build_cards_rows
from scripts.train_goals_single_league import to_target_rows

REPO_ROOT = Path(__file__).resolve().parents[1]
DB_PATH = REPO_ROOT / "data" / "football.duckdb"
ARTIFACTS_DIR = REPO_ROOT / "artifacts"

LEAGUE_ID = 301
MIN_SEASON = "2009/2010"
DC_CONFIG = DixonColesConfig(xi=0.001, home_advantage=0.32)
CORNERS_FORM_HALF_LIFE_DAYS = 90.0
CARDS_FEATURE_NAMES = CARDS_FEATURE_NAMES_WITH_TRAILING  # default: half_life=60 + trailing (ya optimo, sin cambios)

CORNERS_FEATURE_NAMES = (
    "own_corners_for_rate", "own_corners_against_rate", "own_corners_rolling5",
    "opp_corners_against_rate", "opp_corners_for_rate", "own_shots_for_rate", "own_corners_per_shot",
    "own_elo", "opp_elo", "own_rest_days", "own_matches_last_14d", "own_league_position", "is_home",
    "own_successful_passes_for_rate", "own_successful_passes_against_rate",
)

WALK_FORWARD_METRICS = {
    "goals": {"model": "dixon_coles", "1x2_log_loss": 1.0201, "totals_log_loss": 0.4914, "ece": 0.0280},
    "corners": {"model": "lightgbm_nb", "log_loss": 0.5753, "auc": 0.769, "ece": 0.0250},
    "cards": {"model": "lightgbm_nb", "log_loss": 0.4735, "auc": 0.852, "ece": 0.0057},
}


def build_corners_rows_with_passes(
    conn, target_rows, league_id: int, virtual_row=None,
    corners_form_half_life_days: float = CORNERS_FORM_HALF_LIFE_DAYS,
) -> list[CountFeatureRow]:
    elo_by_fixture = {f.fixture_id: (f.home_elo_prior, f.away_elo_prior) for f in build_elo_features(target_rows, EloConfig())}
    allowed_fixture_ids = {r.fixture_id for r in target_rows}

    ctx_rows = [
        ContextMatchRow(
            fixture_id=r.fixture_id, league_id=r.league_id, season_id=r.season_id,
            starting_at=r.starting_at, home_team_id=r.home_team_id, away_team_id=r.away_team_id,
            home_goals=r.home_goals, away_goals=r.away_goals, is_cup_competition=False,
        )
        for r in target_rows
    ]
    ctx_by_key = {(f.fixture_id, f.team_id): f for f in build_context_features(ctx_rows)}

    corners_stat_rows = [r for r in build_corners_stat_rows(conn) if r.league_id == league_id]
    shots_stat_rows = [r for r in build_shots_stat_rows(conn) if r.league_id == league_id]
    passes_stat_rows = [r for r in build_successful_passes_stat_rows(conn) if r.league_id == league_id]
    if virtual_row is not None:
        from features.build_form_features import TeamStatMatchRow

        _vr = TeamStatMatchRow(
            fixture_id=virtual_row.fixture_id, league_id=virtual_row.league_id, season_id=virtual_row.season_id,
            starting_at=virtual_row.starting_at, home_team_id=virtual_row.home_team_id, away_team_id=virtual_row.away_team_id,
            home_value=None, away_value=None,
        )
        corners_stat_rows = corners_stat_rows + [_vr]
        shots_stat_rows = shots_stat_rows + [_vr]
        passes_stat_rows = passes_stat_rows + [_vr]

    corners_form = build_form_features(corners_stat_rows, elo_by_fixture, FormConfig(half_life_days=corners_form_half_life_days, season_reset_retain_fraction=0.7, absolute_cold_start_prior=4.93))
    shots_form = build_form_features(shots_stat_rows, elo_by_fixture, FormConfig(season_reset_retain_fraction=0.7, absolute_cold_start_prior=11.0))
    passes_form = build_form_features(passes_stat_rows, elo_by_fixture, FormConfig(season_reset_retain_fraction=0.7, absolute_cold_start_prior=340.0))
    corners_by_key = {(f.fixture_id, f.team_id): f for f in corners_form}
    shots_by_key = {(f.fixture_id, f.team_id): f for f in shots_form}
    passes_by_key = {(f.fixture_id, f.team_id): f for f in passes_form}

    style_by_key = {
        (f.fixture_id, f.team_id): f
        for f in build_style_features(
            {(f.fixture_id, f.team_id): StyleInputRow(f.fixture_id, f.team_id, f.league_id, f.value_for_rate, f.value_against_rate) for f in corners_form},
            {(f.fixture_id, f.team_id): StyleInputRow(f.fixture_id, f.team_id, f.league_id, f.value_for_rate, f.value_against_rate) for f in shots_form},
            {}, {},
        )
    }

    corners_target_league = [r for r in build_corners_target(conn) if r.league_id == league_id and r.fixture_id in allowed_fixture_ids]
    print(f"Partidos con target de corners valido: {len(corners_target_league)} / {len(allowed_fixture_ids)}")
    if virtual_row is not None:
        from features.corners_target import CornersTargetRow

        corners_target_league = corners_target_league + [
            CornersTargetRow(
                fixture_id=virtual_row.fixture_id, league_id=virtual_row.league_id, starting_at=virtual_row.starting_at,
                home_team_id=virtual_row.home_team_id, away_team_id=virtual_row.away_team_id,
                home_corners=0, away_corners=0, corners_total=0,
            )
        ]

    rows: list[CountFeatureRow] = []
    for r in corners_target_league:
        for team_id, opp_id, own_value, is_home in (
            (r.home_team_id, r.away_team_id, r.home_corners, True),
            (r.away_team_id, r.home_team_id, r.away_corners, False),
        ):
            own_c, opp_c = corners_by_key.get((r.fixture_id, team_id)), corners_by_key.get((r.fixture_id, opp_id))
            own_s = shots_by_key.get((r.fixture_id, team_id))
            own_p = passes_by_key.get((r.fixture_id, team_id))
            own_style = style_by_key.get((r.fixture_id, team_id))
            own_ctx = ctx_by_key.get((r.fixture_id, team_id))
            if own_c is None or opp_c is None or own_s is None or own_p is None or own_ctx is None:
                continue
            own_elo, away_elo = elo_by_fixture.get(r.fixture_id, (1500.0, 1500.0))
            own_elo_val = own_elo if is_home else away_elo
            opp_elo_val = away_elo if is_home else own_elo
            features = (
                own_c.value_for_rate, own_c.value_against_rate,
                own_c.value_for_rolling.get(5) if own_c.value_for_rolling.get(5) is not None else own_c.value_for_rate,
                opp_c.value_against_rate, opp_c.value_for_rate, own_s.value_for_rate,
                own_style.corners_per_shot if (own_style and own_style.corners_per_shot is not None) else 0.0,
                own_elo_val, opp_elo_val,
                float(own_ctx.rest_days) if own_ctx.rest_days is not None else 7.0,
                float(own_ctx.matches_last_14_days), float(own_ctx.league_position_before),
                1.0 if is_home else 0.0,
                own_p.value_for_rate, own_p.value_against_rate,
            )
            rows.append(
                CountFeatureRow(fixture_id=r.fixture_id, league_id=r.league_id, starting_at=r.starting_at,
                                 team_id=team_id, is_home=is_home, value=own_value, features=features)
            )
    return rows


def main() -> None:
    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    conn = duckdb.connect(str(DB_PATH), read_only=True)

    df = load_clean_fixtures(conn, league_id=LEAGUE_ID, min_season=MIN_SEASON)
    target_rows = to_target_rows(df)
    print(f"Ligue 1: {len(target_rows)} partidos limpios (desde {MIN_SEASON})", file=sys.stderr)

    dc_params = fit_dixon_coles(target_rows, LEAGUE_ID, DC_CONFIG)
    dc_json = {
        str(LEAGUE_ID): {
            "attack": {str(t): v for t, v in dc_params.attack.items()},
            "defense": {str(t): v for t, v in dc_params.defense.items()},
            "rho": dc_params.rho, "home_advantage": dc_params.home_advantage, "xi": DC_CONFIG.xi,
        }
    }
    (ARTIFACTS_DIR / "ligue1_301_dixon_coles.json").write_text(json.dumps(dc_json, indent=2), encoding="utf-8", newline="\n")
    print("Goles (Dixon-Coles) ajustado y guardado.", file=sys.stderr)

    corners_rows = build_corners_rows_with_passes(conn, target_rows, LEAGUE_ID)
    corners_model = CountModel(CORNERS_FEATURE_NAMES)
    corners_model.fit(corners_rows)
    corners_mu = corners_model.predict_batch([r.features for r in corners_rows])
    corners_alpha = estimate_alpha_method_of_moments([float(r.value) for r in corners_rows], corners_mu)
    corners_model.booster.save_model(str(ARTIFACTS_DIR / "ligue1_301_corners_model.txt"))
    (ARTIFACTS_DIR / "ligue1_301_corners_meta.json").write_text(
        json.dumps({"feature_names": list(CORNERS_FEATURE_NAMES), "alpha": corners_alpha}, indent=2),
        encoding="utf-8", newline="\n",
    )
    print(f"Corners ajustado sobre {len(corners_rows):,} filas y guardado.", file=sys.stderr)

    cards_rows = build_cards_rows(conn, target_rows, LEAGUE_ID)
    cards_model = CountModel(CARDS_FEATURE_NAMES)
    cards_model.fit(cards_rows)
    cards_mu = cards_model.predict_batch([r.features for r in cards_rows])
    cards_alpha = estimate_alpha_method_of_moments([float(r.value) for r in cards_rows], cards_mu)
    cards_model.booster.save_model(str(ARTIFACTS_DIR / "ligue1_301_cards_model.txt"))
    (ARTIFACTS_DIR / "ligue1_301_cards_meta.json").write_text(
        json.dumps({"feature_names": list(CARDS_FEATURE_NAMES), "alpha": cards_alpha}, indent=2),
        encoding="utf-8", newline="\n",
    )
    print(f"Tarjetas ajustado sobre {len(cards_rows):,} filas y guardado.", file=sys.stderr)

    manifest = {
        "league_id": LEAGUE_ID,
        "league_name": "Ligue 1 (Francia)",
        "data_window": {"min_season": MIN_SEASON, "excluded_seasons": [], "n_fixtures": len(target_rows)},
        "markets": {
            "goals": {"model": "dixon_coles", "config": {"xi": DC_CONFIG.xi, "home_advantage": DC_CONFIG.home_advantage}, "artifact": "ligue1_301_dixon_coles.json"},
            "corners": {
                "model": "lightgbm_nb", "feature_names": list(CORNERS_FEATURE_NAMES),
                "corners_form_half_life_days": CORNERS_FORM_HALF_LIFE_DAYS, "extra_feature": "successful_passes", "alpha": corners_alpha,
                "artifact": "ligue1_301_corners_model.txt", "meta": "ligue1_301_corners_meta.json",
            },
            "cards": {
                "model": "lightgbm_nb", "feature_names": list(CARDS_FEATURE_NAMES),
                "cards_form_half_life_days": 60.0, "trailing_reaction": True, "alpha": cards_alpha,
                "artifact": "ligue1_301_cards_model.txt", "meta": "ligue1_301_cards_meta.json",
            },
        },
        "walk_forward_reference_metrics": WALK_FORWARD_METRICS,
    }
    (ARTIFACTS_DIR / "ligue1_301_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8", newline="\n")
    print(f"Listo. Artefactos de Ligue 1 en {ARTIFACTS_DIR}", file=sys.stderr)


if __name__ == "__main__":
    main()
