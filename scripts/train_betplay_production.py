"""Train Liga BetPlay's per-league goals, corners, and cards models."""

import json
import sys
from pathlib import Path

import duckdb

from features.build_elo_features import build_elo_features
from features.build_form_features import FormConfig, TeamStatMatchRow, build_form_features
from features.elo import EloConfig
from features.team_match_stats import build_shots_on_target_stat_rows
from models.count_dispersion import estimate_alpha_method_of_moments
from models.count_model import CountFeatureRow, CountModel
from models.dixon_coles import DixonColesConfig, fit_dixon_coles
from scripts.clean_league_data import load_clean_fixtures
from scripts.train_cards_single_league import CARDS_FEATURE_NAMES as CARDS_NAMES_WITH_TRAILING
from scripts.train_cards_single_league import build_cards_rows
from scripts.train_corners_single_league import CORNERS_FEATURE_NAMES as CORNERS_NAMES_WITH_TRAILING
from scripts.train_corners_single_league import build_corners_rows
from scripts.train_goals_single_league import to_target_rows


ROOT = Path(__file__).resolve().parents[1]
DB_PATH = ROOT / "data" / "football.duckdb"
ARTIFACTS_DIR = ROOT / "artifacts"
LEAGUE_ID = 672
PREFIX = "betplay_672"
MIN_SEASON = "2018"
DC_CONFIG = DixonColesConfig(xi=0.0005, home_advantage=0.15)
CORNERS_FORM_HALF_LIFE_DAYS = 60.0
CARDS_FORM_HALF_LIFE_DAYS = 120.0
CORNERS_FEATURE_NAMES = CORNERS_NAMES_WITH_TRAILING[:-2] + (
    "own_shots_on_target_for_rate", "own_shots_on_target_against_rate",
)
CARDS_FEATURE_NAMES = CARDS_NAMES_WITH_TRAILING[:-2]

WALK_FORWARD_METRICS = {
    "goals": {"model": "dixon_coles", "log_loss": 0.4660081720, "1x2_log_loss": 1.0471127510, "ece": 0.0103977034},
    "corners": {"model": "lightgbm_nb", "log_loss": 0.5631840945, "auc": 0.7742803846, "ece": 0.0191208236},
    "cards": {"model": "lightgbm_nb", "log_loss": 0.4930020273, "auc": 0.8272852586, "ece": 0.0154343938},
}


def build_corners_rows_with_sot(
    conn, target_rows, league_id, virtual_row=None,
    corners_form_half_life_days=CORNERS_FORM_HALF_LIFE_DAYS,
):
    base = build_corners_rows(
        conn, target_rows, league_id,
        corners_form_half_life_days=corners_form_half_life_days,
        include_trailing=False, virtual_row=virtual_row,
    )
    stats = [r for r in build_shots_on_target_stat_rows(conn) if r.league_id == league_id]
    if virtual_row is not None:
        stats.append(TeamStatMatchRow(
            fixture_id=virtual_row.fixture_id, league_id=virtual_row.league_id,
            season_id=virtual_row.season_id, starting_at=virtual_row.starting_at,
            home_team_id=virtual_row.home_team_id, away_team_id=virtual_row.away_team_id,
            home_value=None, away_value=None,
        ))
    elo = {
        f.fixture_id: (f.home_elo_prior, f.away_elo_prior)
        for f in build_elo_features(target_rows, EloConfig())
    }
    form = build_form_features(
        stats, elo,
        FormConfig(season_reset_retain_fraction=0.7, absolute_cold_start_prior=4.3),
    )
    by_key = {(f.fixture_id, f.team_id): f for f in form}
    output = []
    for row in base:
        stat = by_key.get((row.fixture_id, row.team_id))
        extras = (stat.value_for_rate, stat.value_against_rate) if stat else (0.0, 0.0)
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
    fixtures = load_clean_fixtures(conn, league_id=LEAGUE_ID, min_season=MIN_SEASON)
    target_rows = to_target_rows(fixtures)
    print(f"Liga BetPlay: {len(target_rows)} complete-season fixtures", file=sys.stderr)

    dc_params = fit_dixon_coles(target_rows, LEAGUE_ID, DC_CONFIG)
    dc_json = {
        str(LEAGUE_ID): {
            "attack": {str(t): v for t, v in dc_params.attack.items()},
            "defense": {str(t): v for t, v in dc_params.defense.items()},
            "rho": dc_params.rho, "home_advantage": dc_params.home_advantage,
            "xi": DC_CONFIG.xi,
        }
    }
    dc_name = f"{PREFIX}_dixon_coles.json"
    (ARTIFACTS_DIR / dc_name).write_text(
        json.dumps(dc_json, indent=2), encoding="utf-8", newline="\n"
    )
    print("goals: Dixon-Coles trained", file=sys.stderr)

    corners_rows = build_corners_rows_with_sot(conn, target_rows, LEAGUE_ID)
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
        "league_name": "Liga BetPlay (Colombia)",
        "data_window": {"min_season": MIN_SEASON, "excluded_seasons": [], "n_fixtures": len(target_rows)},
        "markets": {
            "goals": {
                "model": "dixon_coles",
                "config": {"xi": DC_CONFIG.xi, "home_advantage": DC_CONFIG.home_advantage},
                "artifact": dc_name,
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
                "trailing_reaction": False, "alpha": cards_alpha,
                "artifact": cards_model, "meta": cards_meta,
            },
        },
        "walk_forward_reference_metrics": WALK_FORWARD_METRICS,
    }
    (ARTIFACTS_DIR / f"{PREFIX}_manifest.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8", newline="\n"
    )
    print(f"Liga BetPlay artifacts ready in {ARTIFACTS_DIR}", file=sys.stderr)


if __name__ == "__main__":
    main()
