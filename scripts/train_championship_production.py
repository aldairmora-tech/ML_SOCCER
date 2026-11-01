"""Ajuste FINAL (toda la historia desde 2010/2011, sin bloque reservado) de
los 3 modelos de Championship (Inglaterra, league_id=9), config validada
por walk-forward en esta sesion.

    goles:    team_poisson (NO Dixon-Coles) -- mismo caso raro que J1
              League: DC calibrado (mejor grid xi=0.0, home_advantage=0.4)
              NO le gana limpio a team_poisson (log_loss 0.4777->0.4725,
              ece 0.0120->0.0082). Se descarta tambien el residual LightGBM
              porque se construye sobre la base de DC, que ya perdio limpio
              -- no tiene sentido corregir una base peor.
    corners:  LightGBM-NB, half_life_days=120, SIN trailing-reaction (lo
              empeora: log_loss 0.5709->0.5735, auc 0.776->0.774, ece
              0.0157->0.0178) y SIN variables nuevas (posesion/SOT/pases/
              centros probadas una a la vez, ninguna mejora limpio).
    tarjetas: LightGBM-NB, half_life_days=20 + XI (features de alineacion,
              features/build_lineup_features.py) -- mejora limpia en las 3
              metricas vs. half_life=20 sin XI: log_loss 0.4771->0.4768,
              auc 0.845 (igual), ece 0.0106->0.0096. SOT/saves/offsides/
              shots_blocked/trailing-reaction probados y NO aportan.

Uso:
    python scripts/train_championship_production.py
"""

import json
import sys
from pathlib import Path

import duckdb

from features.build_context_features import ContextMatchRow, build_context_features
from features.build_elo_features import build_elo_features
from features.build_form_features import FormConfig, build_form_features
from features.build_lineup_features import XI_FEATURE_NAMES, build_xi_features, load_lineup_inputs
from features.build_referee_features import build_referee_card_rate_features
from features.build_style_features import StyleInputRow, build_style_features
from features.cards_target import build_cards_target
from features.elo import EloConfig
from features.referee import RefereeFeatureConfig, RefereeWindowStrategy
from features.team_match_stats import build_cards_stat_rows, build_fouls_stat_rows
from models.count_dispersion import estimate_alpha_method_of_moments
from models.count_model import CountFeatureRow, CountModel
from models.baselines import TeamMeanPoissonConfig
from scripts.clean_league_data import load_clean_fixtures
from scripts.train_corners_single_league import build_corners_rows
from scripts.train_goals_single_league import to_target_rows

REPO_ROOT = Path(__file__).resolve().parents[1]
DB_PATH = REPO_ROOT / "data" / "football.duckdb"
ARTIFACTS_DIR = REPO_ROOT / "artifacts"

LEAGUE_ID = 9
MIN_SEASON = "2010/2011"
TEAM_POISSON_CONFIG = TeamMeanPoissonConfig()  # defaults: half_life_days=180, min_matches=10
CORNERS_FORM_HALF_LIFE_DAYS = 120.0
CARDS_FORM_HALF_LIFE_DAYS = 20.0

CORNERS_FEATURE_NAMES = (
    "own_corners_for_rate", "own_corners_against_rate", "own_corners_rolling5",
    "opp_corners_against_rate", "opp_corners_for_rate", "own_shots_for_rate", "own_corners_per_shot",
    "own_elo", "opp_elo", "own_rest_days", "own_matches_last_14d", "own_league_position", "is_home",
)
CARDS_BASE_NAMES = (
    "own_cards_for_rate", "own_cards_against_rate", "own_cards_rolling5",
    "opp_cards_against_rate", "opp_cards_for_rate", "own_fouls_for_rate", "own_cards_per_foul",
    "referee_card_rate", "referee_effective_sample", "own_elo", "opp_elo",
    "own_rest_days", "own_matches_last_14d", "own_league_position", "is_home",
)
CARDS_FEATURE_NAMES = CARDS_BASE_NAMES + XI_FEATURE_NAMES

WALK_FORWARD_METRICS = {
    "goals": {"model": "team_poisson", "log_loss": 0.4725, "1x2_log_loss": 1.0654, "ece": 0.0082},
    "corners": {"model": "lightgbm_nb", "log_loss": 0.5709, "auc": 0.776, "ece": 0.0157},
    "cards": {"model": "lightgbm_nb", "log_loss": 0.4768, "auc": 0.845, "ece": 0.0096},
}


def build_cards_rows_with_xi(
    conn, target_rows, league_id: int,
    cards_form_half_life_days: float = CARDS_FORM_HALF_LIFE_DAYS,
    virtual_row=None, virtual_referee_id: int | None = None,
) -> list[CountFeatureRow]:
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
    cards_target_league = [r for r in cards_target_all if r.league_id == league_id and r.fixture_id in allowed_fixture_ids]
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
    if _vr_stat is not None:
        cards_stat_rows = cards_stat_rows + [_vr_stat]
        fouls_stat_rows = fouls_stat_rows + [_vr_stat]
    cards_form = build_form_features(cards_stat_rows, elo_by_fixture, FormConfig(half_life_days=cards_form_half_life_days, season_reset_retain_fraction=0.9, absolute_cold_start_prior=2.27))
    fouls_form = build_form_features(fouls_stat_rows, elo_by_fixture, FormConfig(season_reset_retain_fraction=0.9, absolute_cold_start_prior=12.34))
    cards_by_key = {(f.fixture_id, f.team_id): f for f in cards_form}
    fouls_by_key = {(f.fixture_id, f.team_id): f for f in fouls_form}

    style_by_key = {
        (f.fixture_id, f.team_id): f
        for f in build_style_features(
            {}, {},
            {(f.fixture_id, f.team_id): StyleInputRow(f.fixture_id, f.team_id, f.league_id, f.value_for_rate, f.value_against_rate) for f in cards_form},
            {(f.fixture_id, f.team_id): StyleInputRow(f.fixture_id, f.team_id, f.league_id, f.value_for_rate, f.value_against_rate) for f in fouls_form},
        )
    }

    lineup_rows, quality_rows, fixture_rows = load_lineup_inputs(conn)
    xi_by_key = {(f.fixture_id, f.team_id): f for f in build_xi_features(lineup_rows, quality_rows, fixture_rows)}

    def _xi_features(fixture_id, team_id):
        xi = xi_by_key.get((fixture_id, team_id))
        return tuple(
            float(v) if v is not None else 0.0
            for v in (
                xi.xi_continuity if xi else None, xi.xi_delta if xi else None,
                xi.xi_effective_sample if xi else None, xi.xi_n_valid if xi else None,
                xi.xi_attenuation if xi else None, xi.xi_usual_absent_weight if xi else None,
                xi.xi_new_starters_count if xi else None,
                float(xi.xi_available) if xi else 0.0,
            )
        )

    rows: list[CountFeatureRow] = []
    for r in cards_target_league:
        if r.home_cards is None or r.away_cards is None:
            continue
        ref = referee_by_fixture.get(r.fixture_id)
        ref_rate = ref.referee_card_rate if ref else 4.7
        ref_eff = ref.referee_effective_sample if ref else 0.0
        for team_id, opp_id, own_value, is_home in (
            (r.home_team_id, r.away_team_id, r.home_cards, True),
            (r.away_team_id, r.home_team_id, r.away_cards, False),
        ):
            own_c, opp_c = cards_by_key.get((r.fixture_id, team_id)), cards_by_key.get((r.fixture_id, opp_id))
            own_f = fouls_by_key.get((r.fixture_id, team_id))
            own_style = style_by_key.get((r.fixture_id, team_id))
            own_ctx = ctx_by_key.get((r.fixture_id, team_id))
            if own_c is None or opp_c is None or own_f is None or own_ctx is None:
                continue
            own_elo, away_elo = elo_by_fixture.get(r.fixture_id, (1500.0, 1500.0))
            own_elo_val = own_elo if is_home else away_elo
            opp_elo_val = away_elo if is_home else own_elo
            features = (
                own_c.value_for_rate, own_c.value_against_rate,
                own_c.value_for_rolling.get(5) if own_c.value_for_rolling.get(5) is not None else own_c.value_for_rate,
                opp_c.value_against_rate, opp_c.value_for_rate, own_f.value_for_rate,
                own_style.cards_per_foul if (own_style and own_style.cards_per_foul is not None) else 0.0,
                ref_rate, ref_eff, own_elo_val, opp_elo_val,
                float(own_ctx.rest_days) if own_ctx.rest_days is not None else 7.0,
                float(own_ctx.matches_last_14_days), float(own_ctx.league_position_before),
                1.0 if is_home else 0.0,
            ) + _xi_features(r.fixture_id, team_id)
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
    print(f"Championship: {len(target_rows)} partidos limpios (desde {MIN_SEASON})", file=sys.stderr)

    # ---- goles: team_poisson -- sin artefacto que persistir, solo config ----
    print("Goles usa team_poisson -- config guardada en manifest, sin artefacto de parametros.", file=sys.stderr)

    corners_rows = build_corners_rows(conn, target_rows, LEAGUE_ID, corners_form_half_life_days=CORNERS_FORM_HALF_LIFE_DAYS, include_trailing=False)
    corners_model = CountModel(CORNERS_FEATURE_NAMES)
    corners_model.fit(corners_rows)
    corners_mu = corners_model.predict_batch([r.features for r in corners_rows])
    corners_alpha = estimate_alpha_method_of_moments([float(r.value) for r in corners_rows], corners_mu)
    corners_model.booster.save_model(str(ARTIFACTS_DIR / "championship_9_corners_model.txt"))
    (ARTIFACTS_DIR / "championship_9_corners_meta.json").write_text(
        json.dumps({"feature_names": list(CORNERS_FEATURE_NAMES), "alpha": corners_alpha}, indent=2),
        encoding="utf-8", newline="\n",
    )
    print(f"Corners ajustado sobre {len(corners_rows):,} filas y guardado.", file=sys.stderr)

    cards_rows = build_cards_rows_with_xi(conn, target_rows, LEAGUE_ID, cards_form_half_life_days=CARDS_FORM_HALF_LIFE_DAYS)
    cards_model = CountModel(CARDS_FEATURE_NAMES)
    cards_model.fit(cards_rows)
    cards_mu = cards_model.predict_batch([r.features for r in cards_rows])
    cards_alpha = estimate_alpha_method_of_moments([float(r.value) for r in cards_rows], cards_mu)
    cards_model.booster.save_model(str(ARTIFACTS_DIR / "championship_9_cards_model.txt"))
    (ARTIFACTS_DIR / "championship_9_cards_meta.json").write_text(
        json.dumps({"feature_names": list(CARDS_FEATURE_NAMES), "alpha": cards_alpha}, indent=2),
        encoding="utf-8", newline="\n",
    )
    print(f"Tarjetas ajustado sobre {len(cards_rows):,} filas y guardado.", file=sys.stderr)

    manifest = {
        "league_id": LEAGUE_ID,
        "league_name": "Championship (Inglaterra)",
        "data_window": {"min_season": MIN_SEASON, "excluded_seasons": [], "n_fixtures": len(target_rows)},
        "markets": {
            "goals": {
                "model": "team_poisson",
                "config": {"half_life_days": TEAM_POISSON_CONFIG.half_life_days, "min_matches": TEAM_POISSON_CONFIG.min_matches},
            },
            "corners": {
                "model": "lightgbm_nb", "feature_names": list(CORNERS_FEATURE_NAMES),
                "corners_form_half_life_days": CORNERS_FORM_HALF_LIFE_DAYS, "trailing_reaction": False, "alpha": corners_alpha,
                "artifact": "championship_9_corners_model.txt", "meta": "championship_9_corners_meta.json",
            },
            "cards": {
                "model": "lightgbm_nb", "feature_names": list(CARDS_FEATURE_NAMES),
                "cards_form_half_life_days": CARDS_FORM_HALF_LIFE_DAYS, "extra_feature": "xi_lineup", "trailing_reaction": False, "alpha": cards_alpha,
                "artifact": "championship_9_cards_model.txt", "meta": "championship_9_cards_meta.json",
            },
        },
        "walk_forward_reference_metrics": WALK_FORWARD_METRICS,
    }
    (ARTIFACTS_DIR / "championship_9_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8", newline="\n")
    print(f"Listo. Artefactos de Championship en {ARTIFACTS_DIR}", file=sys.stderr)


if __name__ == "__main__":
    main()
