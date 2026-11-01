"""Ajuste FINAL (toda la historia desde 2017, sin bloque reservado) de los
3 modelos de Serie A Brasil (league_id=648), config validada por walk-
forward en esta sesion.

    goles:    Dixon-Coles (xi=0.0005, home_advantage=0.32), SIN residual
              (muestra chica, 3420 partidos -- mismo patron que La Liga).
    corners:  LightGBM-NB, half_life_days=20 (mas recencia que el resto de
              ligas -- unico caso asi de las 6), SIN trailing-reaction
              (empeora, se solapa con el half_life corto).
    tarjetas: LightGBM-NB, half_life_days=90 + saves (unica variable nueva
              que mejoro ECE sin costo de log_loss).

Uso:
    python scripts/train_brazil_production.py
"""

import json
import sys
from pathlib import Path

import duckdb

from features.build_context_features import ContextMatchRow, build_context_features
from features.build_elo_features import build_elo_features
from features.build_form_features import FormConfig, build_form_features
from features.build_referee_features import build_referee_card_rate_features
from features.build_style_features import StyleInputRow, build_style_features
from features.cards_target import build_cards_target
from features.elo import EloConfig
from features.new_stats import build_saves_stat_rows
from features.referee import RefereeFeatureConfig, RefereeWindowStrategy
from features.team_match_stats import build_cards_stat_rows, build_fouls_stat_rows
from models.count_dispersion import estimate_alpha_method_of_moments
from models.count_model import CountFeatureRow, CountModel
from models.dixon_coles import DixonColesConfig, fit_dixon_coles
from scripts.clean_league_data import load_clean_fixtures
from scripts.train_corners_single_league import build_corners_rows
from scripts.train_goals_single_league import to_target_rows

REPO_ROOT = Path(__file__).resolve().parents[1]
DB_PATH = REPO_ROOT / "data" / "football.duckdb"
ARTIFACTS_DIR = REPO_ROOT / "artifacts"

LEAGUE_ID = 648
MIN_SEASON = "2017"
DC_CONFIG = DixonColesConfig(xi=0.0005, home_advantage=0.32)
CORNERS_FORM_HALF_LIFE_DAYS = 20.0
CARDS_FORM_HALF_LIFE_DAYS = 90.0

CORNERS_FEATURE_NAMES = (
    "own_corners_for_rate", "own_corners_against_rate", "own_corners_rolling5",
    "opp_corners_against_rate", "opp_corners_for_rate", "own_shots_for_rate", "own_corners_per_shot",
    "own_elo", "opp_elo", "own_rest_days", "own_matches_last_14d", "own_league_position", "is_home",
)
CARDS_FEATURE_NAMES = (
    "own_cards_for_rate", "own_cards_against_rate", "own_cards_rolling5",
    "opp_cards_against_rate", "opp_cards_for_rate", "own_fouls_for_rate", "own_cards_per_foul",
    "referee_card_rate", "referee_effective_sample", "own_elo", "opp_elo",
    "own_rest_days", "own_matches_last_14d", "own_league_position", "is_home",
    "own_saves_for_rate", "own_saves_against_rate", "own_saves_rolling5",
)

WALK_FORWARD_METRICS = {
    "goals": {"model": "dixon_coles", "1x2_log_loss": 1.0356, "totals_log_loss": 0.4658, "ece": 0.0185},
    "corners": {"model": "lightgbm_nb", "log_loss": 0.5756, "auc": 0.773, "ece": 0.0275},
    "cards": {"model": "lightgbm_nb", "log_loss": 0.5111, "auc": 0.826, "ece": 0.0169},
}


def build_cards_rows_with_saves(conn, target_rows, league_id: int, virtual_row=None, virtual_referee_id: int | None = None) -> list[CountFeatureRow]:
    allowed_fixture_ids = {r.fixture_id for r in target_rows}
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

    cards_target_all = build_cards_target(conn)
    cards_target_league = [r for r in cards_target_all if r.league_id == league_id and r.fixture_id in allowed_fixture_ids and r.home_cards is not None and r.away_cards is not None]
    referee_pool = [r for r in cards_target_all if r.league_id == league_id]

    _vr_stat = None
    if virtual_row is not None:
        from features.cards_target import CardsTargetRow
        from features.build_form_features import TeamStatMatchRow

        _virtual_cards = CardsTargetRow(
            fixture_id=virtual_row.fixture_id, league_id=virtual_row.league_id, starting_at=virtual_row.starting_at,
            referee_canonical_id=virtual_referee_id, cards_total=0, source="events", target_uncertain=False,
            home_team_id=virtual_row.home_team_id, away_team_id=virtual_row.away_team_id,
            home_cards=0, away_cards=0,
        )
        referee_pool = referee_pool + [_virtual_cards]
        cards_target_league = cards_target_league + [_virtual_cards]
        _vr_stat = TeamStatMatchRow(
            fixture_id=virtual_row.fixture_id, league_id=virtual_row.league_id, season_id=virtual_row.season_id,
            starting_at=virtual_row.starting_at, home_team_id=virtual_row.home_team_id, away_team_id=virtual_row.away_team_id,
            home_value=None, away_value=None,
        )

    referee_by_fixture = {
        f.fixture_id: f
        for f in build_referee_card_rate_features(
            referee_pool,
            RefereeFeatureConfig(strategy=RefereeWindowStrategy.FULL_HISTORY_SHRINKAGE, min_sample=15.0),
        )
    }
    cards_stat_rows = [r for r in build_cards_stat_rows(conn, cards_target_all) if r.league_id == league_id]
    fouls_stat_rows = [r for r in build_fouls_stat_rows(conn) if r.league_id == league_id]
    saves_stat_rows = [r for r in build_saves_stat_rows(conn) if r.league_id == league_id]
    if _vr_stat is not None:
        cards_stat_rows = cards_stat_rows + [_vr_stat]
        fouls_stat_rows = fouls_stat_rows + [_vr_stat]
        saves_stat_rows = saves_stat_rows + [_vr_stat]
    cards_form = build_form_features(cards_stat_rows, elo_by_fixture, FormConfig(half_life_days=CARDS_FORM_HALF_LIFE_DAYS, season_reset_retain_fraction=0.9, absolute_cold_start_prior=2.27))
    fouls_form = build_form_features(fouls_stat_rows, elo_by_fixture, FormConfig(season_reset_retain_fraction=0.9, absolute_cold_start_prior=12.34))
    saves_form = build_form_features(saves_stat_rows, elo_by_fixture, FormConfig(season_reset_retain_fraction=0.7, absolute_cold_start_prior=3.4))
    cards_by_key = {(f.fixture_id, f.team_id): f for f in cards_form}
    fouls_by_key = {(f.fixture_id, f.team_id): f for f in fouls_form}
    saves_by_key = {(f.fixture_id, f.team_id): f for f in saves_form}

    style_by_key = {
        (f.fixture_id, f.team_id): f
        for f in build_style_features(
            {}, {},
            {(f.fixture_id, f.team_id): StyleInputRow(f.fixture_id, f.team_id, f.league_id, f.value_for_rate, f.value_against_rate) for f in cards_form},
            {(f.fixture_id, f.team_id): StyleInputRow(f.fixture_id, f.team_id, f.league_id, f.value_for_rate, f.value_against_rate) for f in fouls_form},
        )
    }

    rows: list[CountFeatureRow] = []
    for r in cards_target_league:
        ref = referee_by_fixture.get(r.fixture_id)
        ref_rate = ref.referee_card_rate if ref else 4.7
        ref_eff = ref.referee_effective_sample if ref else 0.0
        for team_id, opp_id, own_value, is_home in (
            (r.home_team_id, r.away_team_id, r.home_cards, True),
            (r.away_team_id, r.home_team_id, r.away_cards, False),
        ):
            own_c, opp_c = cards_by_key.get((r.fixture_id, team_id)), cards_by_key.get((r.fixture_id, opp_id))
            own_f = fouls_by_key.get((r.fixture_id, team_id))
            own_sv = saves_by_key.get((r.fixture_id, team_id))
            own_style = style_by_key.get((r.fixture_id, team_id))
            own_ctx = ctx_by_key.get((r.fixture_id, team_id))
            if own_c is None or opp_c is None or own_f is None or own_sv is None or own_ctx is None:
                continue
            own_elo, away_elo = elo_by_fixture.get(r.fixture_id, (1500.0, 1500.0))
            own_elo_val = own_elo if is_home else away_elo
            opp_elo_val = away_elo if is_home else own_elo
            sv_rolling5 = own_sv.value_for_rolling.get(5)
            features = (
                own_c.value_for_rate, own_c.value_against_rate,
                own_c.value_for_rolling.get(5) if own_c.value_for_rolling.get(5) is not None else own_c.value_for_rate,
                opp_c.value_against_rate, opp_c.value_for_rate, own_f.value_for_rate,
                own_style.cards_per_foul if (own_style and own_style.cards_per_foul is not None) else 0.0,
                ref_rate, ref_eff, own_elo_val, opp_elo_val,
                float(own_ctx.rest_days) if own_ctx.rest_days is not None else 7.0,
                float(own_ctx.matches_last_14_days), float(own_ctx.league_position_before),
                1.0 if is_home else 0.0,
                own_sv.value_for_rate, own_sv.value_against_rate,
                sv_rolling5 if sv_rolling5 is not None else own_sv.value_for_rate,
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
    print(f"Brasil: {len(target_rows)} partidos limpios (desde {MIN_SEASON})", file=sys.stderr)

    dc_params = fit_dixon_coles(target_rows, LEAGUE_ID, DC_CONFIG)
    dc_json = {
        str(LEAGUE_ID): {
            "attack": {str(t): v for t, v in dc_params.attack.items()},
            "defense": {str(t): v for t, v in dc_params.defense.items()},
            "rho": dc_params.rho, "home_advantage": dc_params.home_advantage, "xi": DC_CONFIG.xi,
        }
    }
    (ARTIFACTS_DIR / "brazil_648_dixon_coles.json").write_text(json.dumps(dc_json, indent=2), encoding="utf-8", newline="\n")
    print("Goles (Dixon-Coles) ajustado y guardado.", file=sys.stderr)

    corners_rows = build_corners_rows(conn, target_rows, LEAGUE_ID, corners_form_half_life_days=CORNERS_FORM_HALF_LIFE_DAYS, include_trailing=False)
    corners_model = CountModel(CORNERS_FEATURE_NAMES)
    corners_model.fit(corners_rows)
    corners_mu = corners_model.predict_batch([r.features for r in corners_rows])
    corners_alpha = estimate_alpha_method_of_moments([float(r.value) for r in corners_rows], corners_mu)
    corners_model.booster.save_model(str(ARTIFACTS_DIR / "brazil_648_corners_model.txt"))
    (ARTIFACTS_DIR / "brazil_648_corners_meta.json").write_text(
        json.dumps({"feature_names": list(CORNERS_FEATURE_NAMES), "alpha": corners_alpha}, indent=2),
        encoding="utf-8", newline="\n",
    )
    print(f"Corners ajustado sobre {len(corners_rows):,} filas y guardado.", file=sys.stderr)

    cards_rows = build_cards_rows_with_saves(conn, target_rows, LEAGUE_ID)
    cards_model = CountModel(CARDS_FEATURE_NAMES)
    cards_model.fit(cards_rows)
    cards_mu = cards_model.predict_batch([r.features for r in cards_rows])
    cards_alpha = estimate_alpha_method_of_moments([float(r.value) for r in cards_rows], cards_mu)
    cards_model.booster.save_model(str(ARTIFACTS_DIR / "brazil_648_cards_model.txt"))
    (ARTIFACTS_DIR / "brazil_648_cards_meta.json").write_text(
        json.dumps({"feature_names": list(CARDS_FEATURE_NAMES), "alpha": cards_alpha}, indent=2),
        encoding="utf-8", newline="\n",
    )
    print(f"Tarjetas ajustado sobre {len(cards_rows):,} filas y guardado.", file=sys.stderr)

    manifest = {
        "league_id": LEAGUE_ID,
        "league_name": "Serie A (Brasil)",
        "data_window": {"min_season": MIN_SEASON, "excluded_seasons": [], "n_fixtures": len(target_rows)},
        "markets": {
            "goals": {"model": "dixon_coles", "config": {"xi": DC_CONFIG.xi, "home_advantage": DC_CONFIG.home_advantage}, "residual_boost": False, "artifact": "brazil_648_dixon_coles.json"},
            "corners": {
                "model": "lightgbm_nb", "feature_names": list(CORNERS_FEATURE_NAMES),
                "corners_form_half_life_days": CORNERS_FORM_HALF_LIFE_DAYS, "trailing_reaction": False, "alpha": corners_alpha,
                "artifact": "brazil_648_corners_model.txt", "meta": "brazil_648_corners_meta.json",
            },
            "cards": {
                "model": "lightgbm_nb", "feature_names": list(CARDS_FEATURE_NAMES),
                "cards_form_half_life_days": CARDS_FORM_HALF_LIFE_DAYS, "extra_feature": "saves", "trailing_reaction": False, "alpha": cards_alpha,
                "artifact": "brazil_648_cards_model.txt", "meta": "brazil_648_cards_meta.json",
            },
        },
        "walk_forward_reference_metrics": WALK_FORWARD_METRICS,
    }
    (ARTIFACTS_DIR / "brazil_648_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8", newline="\n")
    print(f"Listo. Artefactos de Brasil en {ARTIFACTS_DIR}", file=sys.stderr)


if __name__ == "__main__":
    main()
