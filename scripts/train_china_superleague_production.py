"""Train China Super League models on complete 2018-2025 seasons."""

import json
import sys
from pathlib import Path

import duckdb

from features.build_elo_features import build_elo_features
from features.build_form_features import FormConfig, TeamStatMatchRow, build_form_features
from features.build_lineup_features import XI_FEATURE_NAMES, build_xi_features, load_lineup_inputs
from features.elo import EloConfig
from features.team_match_stats import build_shots_on_target_stat_rows
from models.baselines import TeamMeanPoissonConfig
from models.count_dispersion import estimate_alpha_method_of_moments
from models.count_model import CountFeatureRow, CountModel
from scripts.clean_league_data import load_clean_fixtures
from scripts.train_cards_single_league import CARDS_FEATURE_NAMES as CARDS_NAMES_WITH_TRAILING
from scripts.train_cards_single_league import build_cards_rows
from scripts.train_corners_single_league import CORNERS_FEATURE_NAMES as CORNERS_NAMES_WITH_TRAILING
from scripts.train_corners_single_league import build_corners_rows
from scripts.train_goals_single_league import to_target_rows


ROOT = Path(__file__).resolve().parents[1]
DB_PATH = ROOT / "data" / "football.duckdb"
ARTIFACTS_DIR = ROOT / "artifacts"
LEAGUE_ID = 989
PREFIX = "china_superleague_989"
MIN_SEASON = "2018"
EXCLUDED_SEASONS = ["2026"]  # 204/240 fixtures, no NS placeholders, finished=False
GOALS_CONFIG = TeamMeanPoissonConfig()
CORNERS_FORM_HALF_LIFE_DAYS = 120.0  # cambiado de 30.0 -> 120.0 el 2026-10-27:
# barrido de half-life (scripts/experiment_china_corners_halflife.py)
# + busqueda de combinaciones de linea mostro que 120 dias es el UNICO
# valor (entre 15/30/45/60/90/120/180) donde CUALQUIER linea de
# Corners-Under sobrevive las 3 ventanas disjuntas sin excepcion (linea
# 10.5 sola: +0.61%/+1.05%/+2.43%, n=757) -- ver LEAGUE_SELECTION_OVERRIDES[989]
# en scripts/generate_picks_per_league.py. Margen chico, pero es el unico
# punto de esta liga que paso la regla de oro en 2 rondas completas de
# busqueda (lineas + half-life + features). Confirmado via ablacion que
# el SOT nativo (ya presente abajo) es NECESARIO para este edge -- sin
# SOT, ninguna combinacion de linea sobrevive a half_life=120 tampoco.
CARDS_FORM_HALF_LIFE_DAYS = 60.0
CORNERS_FEATURE_NAMES = CORNERS_NAMES_WITH_TRAILING[:-2] + (
    "own_shots_on_target_for_rate", "own_shots_on_target_against_rate",
)
CARDS_FEATURE_NAMES = CARDS_NAMES_WITH_TRAILING[:-2] + XI_FEATURE_NAMES

WALK_FORWARD_METRICS = {
    "goals": {"model": "team_poisson", "log_loss": 0.5038185274, "1x2_log_loss": 0.9976621644, "ece": 0.0128691602},
    "corners": {"model": "lightgbm_nb", "log_loss": 0.5827553722, "auc": 0.7634877530, "ece": 0.0405492912},
    "cards": {"model": "lightgbm_nb", "log_loss": 0.4991, "auc": 0.835, "ece": 0.0156},
}


def _append_stat_features(base_rows, stat_rows, target_rows, virtual_row=None, *, prior, rolling):
    """Append lagged form features with the same settings used in walk-forward."""
    if virtual_row is not None:
        stat_rows = stat_rows + [TeamStatMatchRow(
            fixture_id=virtual_row.fixture_id, league_id=virtual_row.league_id,
            season_id=virtual_row.season_id, starting_at=virtual_row.starting_at,
            home_team_id=virtual_row.home_team_id, away_team_id=virtual_row.away_team_id,
            home_value=None, away_value=None,
        )]
    elo = {
        f.fixture_id: (f.home_elo_prior, f.away_elo_prior)
        for f in build_elo_features(target_rows, EloConfig())
    }
    form = build_form_features(
        stat_rows, elo,
        FormConfig(season_reset_retain_fraction=0.7, absolute_cold_start_prior=prior),
    )
    by_key = {(f.fixture_id, f.team_id): f for f in form}
    output = []
    for row in base_rows:
        stat = by_key.get((row.fixture_id, row.team_id))
        if stat is None:
            continue
        extras = (stat.value_for_rate, stat.value_against_rate)
        if rolling:
            recent = stat.value_for_rolling.get(5)
            extras += (recent if recent is not None else stat.value_for_rate,)
        output.append(CountFeatureRow(
            fixture_id=row.fixture_id, league_id=row.league_id, starting_at=row.starting_at,
            team_id=row.team_id, is_home=row.is_home, value=row.value,
            features=row.features + extras,
        ))
    return output


def build_china_corners_rows(conn, target_rows, league_id, virtual_row=None):
    base = build_corners_rows(
        conn, target_rows, league_id,
        corners_form_half_life_days=CORNERS_FORM_HALF_LIFE_DAYS,
        include_trailing=False, virtual_row=virtual_row,
    )
    stats = [r for r in build_shots_on_target_stat_rows(conn) if r.league_id == league_id]
    return _append_stat_features(base, stats, target_rows, virtual_row, prior=4.3, rolling=False)


def build_china_cards_rows(conn, target_rows, league_id, virtual_row=None, virtual_referee_id=None):
    base = build_cards_rows(
        conn, target_rows, league_id,
        cards_form_half_life_days=CARDS_FORM_HALF_LIFE_DAYS,
        include_trailing=False, virtual_row=virtual_row, virtual_referee_id=virtual_referee_id,
    )
    lineup_rows, quality_rows, fixture_rows = load_lineup_inputs(conn)
    xi_by_key = {(f.fixture_id, f.team_id): f for f in build_xi_features(lineup_rows, quality_rows, fixture_rows)}
    output = []
    for row in base:
        xi = xi_by_key.get((row.fixture_id, row.team_id))
        if xi is None and row.fixture_id != -1:
            continue
        extras = tuple(float(value) if value is not None else 0.0 for value in (
            xi.xi_continuity if xi else None,
            xi.xi_delta if xi else None,
            xi.xi_effective_sample if xi else None,
            xi.xi_n_valid if xi else None,
            xi.xi_attenuation if xi else None,
            xi.xi_usual_absent_weight if xi else None,
            xi.xi_new_starters_count if xi else None,
            float(xi.xi_available) if xi else 0.0,
        ))
        output.append(CountFeatureRow(
            fixture_id=row.fixture_id, league_id=row.league_id, starting_at=row.starting_at,
            team_id=row.team_id, is_home=row.is_home, value=row.value,
            features=row.features + extras,
        ))
    return output


def _fit_count_market(rows, feature_names, market):
    model = CountModel(feature_names)
    model.fit(rows)
    means = model.predict_batch([r.features for r in rows])
    alpha = estimate_alpha_method_of_moments([float(r.value) for r in rows], means)
    model_name = f"{PREFIX}_{market}_model.txt"
    meta_name = f"{PREFIX}_{market}_meta.json"
    model.booster.save_model(str(ARTIFACTS_DIR / model_name))
    (ARTIFACTS_DIR / meta_name).write_text(
        json.dumps({"feature_names": list(feature_names), "alpha": alpha}, indent=2),
        encoding="utf-8", newline="\n",
    )
    print(f"{market}: {len(rows)} team rows trained", file=sys.stderr)
    return alpha, model_name, meta_name


def main():
    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    conn = duckdb.connect(str(DB_PATH), read_only=True)
    fixtures = load_clean_fixtures(
        conn, league_id=LEAGUE_ID, min_season=MIN_SEASON, exclude_seasons=EXCLUDED_SEASONS,
    )
    target_rows = to_target_rows(fixtures)
    print(f"China Super League: {len(target_rows)} complete-season fixtures", file=sys.stderr)

    corners_rows = build_china_corners_rows(conn, target_rows, LEAGUE_ID)
    corners_alpha, corners_model, corners_meta = _fit_count_market(
        corners_rows, CORNERS_FEATURE_NAMES, "corners"
    )
    cards_rows = build_china_cards_rows(conn, target_rows, LEAGUE_ID)
    cards_alpha, cards_model, cards_meta = _fit_count_market(
        cards_rows, CARDS_FEATURE_NAMES, "cards"
    )

    manifest = {
        "league_id": LEAGUE_ID,
        "league_name": "Super League (China)",
        "data_window": {
            "min_season": MIN_SEASON, "excluded_seasons": EXCLUDED_SEASONS,
            "n_fixtures": len(target_rows),
        },
        "markets": {
            "goals": {
                "model": "team_poisson",
                "config": {
                    "half_life_days": GOALS_CONFIG.half_life_days,
                    "min_matches": GOALS_CONFIG.min_matches,
                },
            },
            "corners": {
                "model": "lightgbm_nb", "feature_names": list(CORNERS_FEATURE_NAMES),
                "corners_form_half_life_days": CORNERS_FORM_HALF_LIFE_DAYS,
                "extra_feature": "shots_on_target", "trailing_reaction": False,
                "alpha": corners_alpha, "artifact": corners_model, "meta": corners_meta,
            },
            "cards": {
                "model": "lightgbm_nb", "feature_names": list(CARDS_FEATURE_NAMES),
                "cards_form_half_life_days": CARDS_FORM_HALF_LIFE_DAYS,
                "extra_feature": "xi", "trailing_reaction": False,
                "alpha": cards_alpha, "artifact": cards_model, "meta": cards_meta,
            },
        },
        "walk_forward_reference_metrics": WALK_FORWARD_METRICS,
    }
    (ARTIFACTS_DIR / f"{PREFIX}_manifest.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8", newline="\n"
    )
    print(f"China Super League artifacts ready in {ARTIFACTS_DIR}", file=sys.stderr)


if __name__ == "__main__":
    main()
