"""Train Eliteserien (Noruega) models on complete seasons from 2016."""

import json
import sys
from pathlib import Path

import duckdb

from models.baselines import TeamMeanPoissonConfig
from models.count_dispersion import estimate_alpha_method_of_moments
from models.count_model import CountModel
from scripts.clean_league_data import load_clean_fixtures
from scripts.train_cards_single_league import CARDS_FEATURE_NAMES as CARDS_NAMES_WITH_TRAILING
from scripts.train_cards_single_league import build_cards_rows
from scripts.train_corners_single_league import CORNERS_FEATURE_NAMES as CORNERS_NAMES_WITH_TRAILING
from scripts.train_corners_single_league import build_corners_rows
from scripts.train_goals_single_league import to_target_rows


ROOT = Path(__file__).resolve().parents[1]
DB_PATH = ROOT / "data" / "football.duckdb"
ARTIFACTS_DIR = ROOT / "artifacts"
LEAGUE_ID = 444
PREFIX = "eliteserien_444"
MIN_SEASON = "2016"
EXCLUDED_SEASONS = ["2026"]  # unfinished (finished=False), 154/240 fixtures, no NS rows in the DB
GOALS_CONFIG = TeamMeanPoissonConfig()
CORNERS_FORM_HALF_LIFE_DAYS = 180.0
CARDS_FORM_HALF_LIFE_DAYS = 180.0
CORNERS_FEATURE_NAMES = CORNERS_NAMES_WITH_TRAILING[:-2]
CARDS_FEATURE_NAMES = CARDS_NAMES_WITH_TRAILING[:-2]

WALK_FORWARD_METRICS = {
    "goals": {"model": "team_poisson", "log_loss": 0.4965232756, "1x2_log_loss": 1.0268696045, "ece": 0.0108824924},
    "corners": {"model": "lightgbm_nb", "log_loss": 0.5777358158, "auc": 0.7720372757, "ece": 0.0329016345},
    "cards": {"model": "lightgbm_nb", "log_loss": 0.4501050471, "auc": 0.8526710329, "ece": 0.0089426471},
}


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
    print(f"Eliteserien: {len(target_rows)} complete-season fixtures", file=sys.stderr)

    corners_rows = build_corners_rows(
        conn, target_rows, LEAGUE_ID,
        corners_form_half_life_days=CORNERS_FORM_HALF_LIFE_DAYS,
        include_trailing=False,
    )
    corners_alpha, corners_model, corners_meta = _fit_count_market(
        corners_rows, CORNERS_FEATURE_NAMES, "corners"
    )

    cards_rows = build_cards_rows(
        conn, target_rows, LEAGUE_ID,
        cards_form_half_life_days=CARDS_FORM_HALF_LIFE_DAYS,
        include_trailing=False,
    )
    cards_alpha, cards_model, cards_meta = _fit_count_market(
        cards_rows, CARDS_FEATURE_NAMES, "cards"
    )

    manifest = {
        "league_id": LEAGUE_ID,
        "league_name": "Eliteserien (Noruega)",
        "data_window": {"min_season": MIN_SEASON, "excluded_seasons": EXCLUDED_SEASONS, "n_fixtures": len(target_rows)},
        "markets": {
            "goals": {
                "model": "team_poisson",
                "config": {"half_life_days": GOALS_CONFIG.half_life_days, "min_matches": GOALS_CONFIG.min_matches},
            },
            "corners": {
                "model": "lightgbm_nb", "feature_names": list(CORNERS_FEATURE_NAMES),
                "corners_form_half_life_days": CORNERS_FORM_HALF_LIFE_DAYS,
                "trailing_reaction": False, "alpha": corners_alpha,
                "artifact": corners_model, "meta": corners_meta,
            },
            "cards": {
                "model": "lightgbm_nb", "feature_names": list(CARDS_FEATURE_NAMES),
                "cards_form_half_life_days": CARDS_FORM_HALF_LIFE_DAYS,
                "trailing_reaction": False, "alpha": cards_alpha,
                "artifact": cards_model, "meta": cards_meta,
            },
        },
        "walk_forward_reference_metrics": WALK_FORWARD_METRICS,
    }
    (ARTIFACTS_DIR / f"{PREFIX}_manifest.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8", newline="\n"
    )
    print(f"Eliteserien artifacts ready in {ARTIFACTS_DIR}", file=sys.stderr)


if __name__ == "__main__":
    main()
