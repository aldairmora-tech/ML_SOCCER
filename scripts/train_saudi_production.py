"""Train Pro League (Arabia Saudita) models on complete seasons from 2016/2017."""

import json
import sys
from pathlib import Path

import duckdb

from features.build_elo_features import build_elo_features
from features.build_form_features import FormConfig, TeamStatMatchRow, build_form_features
from features.elo import EloConfig
from features.team_match_stats import build_possession_stat_rows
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
LEAGUE_ID = 944
PREFIX = "saudi_944"
MIN_SEASON = "2016/2017"
EXCLUDED_SEASONS: list[str] = []  # 2026/2027 (en curso, con NS reales) descartada automaticamente por clean_league_data
# goals: Dixon-Coles calibrado (xi=0.0003, home_advantage=0.32) ganaba
# 1x2_log_loss (0.9866 vs 0.9981) pero perdia claro log_loss (0.4997 vs
# 0.4925) Y ece (0.0186 vs 0.0116) contra team_poisson -- no es gane
# limpio (mismo criterio estricto usado en Dinamarca/K League 1).
# team_poisson queda como modelo final.
GOALS_CONFIG = TeamMeanPoissonConfig()
CORNERS_FORM_HALF_LIFE_DAYS = 20.0
CARDS_FORM_HALF_LIFE_DAYS = 30.0
CORNERS_FEATURE_NAMES = CORNERS_NAMES_WITH_TRAILING[:-2] + (
    "own_possession_for_rate", "own_possession_against_rate",
)
CARDS_FEATURE_NAMES = CARDS_NAMES_WITH_TRAILING[:-2]

WALK_FORWARD_METRICS = {
    "goals": {"model": "team_poisson", "log_loss": 0.4925018240, "1x2_log_loss": 0.9981019094, "ece": 0.0115936576},
    "corners": {"model": "lightgbm_nb", "log_loss": 0.5690163662, "auc": 0.7776355815, "ece": 0.0294385231},
    "cards": {"model": "lightgbm_nb", "log_loss": 0.4918299717, "auc": 0.8425822213, "ece": 0.0106028968},
}


def build_saudi_corners_rows_with_possession(
    conn, target_rows, league_id, virtual_row=None,
    corners_form_half_life_days=CORNERS_FORM_HALF_LIFE_DAYS,
):
    """Append lagged possession features adopted after
    scripts/improve_corners_single_league.py: gana log_loss y ece sin
    empeorar auc frente a la base con half_life=20 (unica de las 8
    variables candidatas que no empeoro ninguna metrica tras combinarla
    con el mejor half_life, a diferencia de accurate_crosses y
    trailing-reaction que empeoraban log_loss/auc)."""
    base = build_corners_rows(
        conn, target_rows, league_id,
        corners_form_half_life_days=corners_form_half_life_days,
        include_trailing=False, virtual_row=virtual_row,
    )
    stats = [r for r in build_possession_stat_rows(conn) if r.league_id == league_id]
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
        FormConfig(season_reset_retain_fraction=0.7, absolute_cold_start_prior=50.0),
    )
    by_key = {(f.fixture_id, f.team_id): f for f in form}
    output = []
    for row in base:
        stat = by_key.get((row.fixture_id, row.team_id))
        if stat is None:
            continue
        output.append(CountFeatureRow(
            fixture_id=row.fixture_id, league_id=row.league_id, starting_at=row.starting_at,
            team_id=row.team_id, is_home=row.is_home, value=row.value,
            features=row.features + (stat.value_for_rate, stat.value_against_rate),
        ))
    return output


def main():
    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    conn = duckdb.connect(str(DB_PATH), read_only=True)
    fixtures = load_clean_fixtures(
        conn, league_id=LEAGUE_ID, min_season=MIN_SEASON, exclude_seasons=EXCLUDED_SEASONS,
    )
    target_rows = to_target_rows(fixtures)
    print(f"Pro League (Arabia Saudita): {len(target_rows)} complete-season fixtures", file=sys.stderr)

    # ---- goles: team_poisson -- sin artefacto que persistir, solo config ----
    print("Goles usa team_poisson -- config guardada en manifest, sin artefacto de parametros.", file=sys.stderr)

    # ---- corners: half_life=20 + possession, sin trailing ----
    corners_rows = build_saudi_corners_rows_with_possession(conn, target_rows, LEAGUE_ID)
    corners_model = CountModel(CORNERS_FEATURE_NAMES)
    corners_model.fit(corners_rows)
    corners_mu = corners_model.predict_batch([r.features for r in corners_rows])
    corners_alpha = estimate_alpha_method_of_moments([float(r.value) for r in corners_rows], corners_mu)
    corners_model.booster.save_model(str(ARTIFACTS_DIR / f"{PREFIX}_corners_model.txt"))
    (ARTIFACTS_DIR / f"{PREFIX}_corners_meta.json").write_text(
        json.dumps({"feature_names": list(CORNERS_FEATURE_NAMES), "alpha": corners_alpha}, indent=2),
        encoding="utf-8", newline="\n",
    )
    print(f"Corners ajustado sobre {len(corners_rows):,} filas y guardado.", file=sys.stderr)

    # ---- tarjetas: half_life=30, sin variables extra, sin trailing ----
    cards_rows = build_cards_rows(
        conn, target_rows, LEAGUE_ID,
        cards_form_half_life_days=CARDS_FORM_HALF_LIFE_DAYS,
        include_trailing=False,
    )
    cards_model = CountModel(CARDS_FEATURE_NAMES)
    cards_model.fit(cards_rows)
    cards_mu = cards_model.predict_batch([r.features for r in cards_rows])
    cards_alpha = estimate_alpha_method_of_moments([float(r.value) for r in cards_rows], cards_mu)
    cards_model.booster.save_model(str(ARTIFACTS_DIR / f"{PREFIX}_cards_model.txt"))
    (ARTIFACTS_DIR / f"{PREFIX}_cards_meta.json").write_text(
        json.dumps({"feature_names": list(CARDS_FEATURE_NAMES), "alpha": cards_alpha}, indent=2),
        encoding="utf-8", newline="\n",
    )
    print(f"Tarjetas ajustado sobre {len(cards_rows):,} filas y guardado.", file=sys.stderr)

    manifest = {
        "league_id": LEAGUE_ID,
        "league_name": "Pro League (Arabia Saudita)",
        "data_window": {"min_season": MIN_SEASON, "excluded_seasons": EXCLUDED_SEASONS, "n_fixtures": len(target_rows)},
        "markets": {
            "goals": {
                "model": "team_poisson",
                "config": {"half_life_days": GOALS_CONFIG.half_life_days, "min_matches": GOALS_CONFIG.min_matches},
            },
            "corners": {
                "model": "lightgbm_nb", "feature_names": list(CORNERS_FEATURE_NAMES),
                "corners_form_half_life_days": CORNERS_FORM_HALF_LIFE_DAYS,
                "extra_feature": "possession", "trailing_reaction": False, "alpha": corners_alpha,
                "artifact": f"{PREFIX}_corners_model.txt", "meta": f"{PREFIX}_corners_meta.json",
            },
            "cards": {
                "model": "lightgbm_nb", "feature_names": list(CARDS_FEATURE_NAMES),
                "cards_form_half_life_days": CARDS_FORM_HALF_LIFE_DAYS,
                "trailing_reaction": False, "alpha": cards_alpha,
                "artifact": f"{PREFIX}_cards_model.txt", "meta": f"{PREFIX}_cards_meta.json",
            },
        },
        "walk_forward_reference_metrics": WALK_FORWARD_METRICS,
    }
    (ARTIFACTS_DIR / f"{PREFIX}_manifest.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8", newline="\n"
    )
    print(f"Pro League (Arabia Saudita) artifacts ready in {ARTIFACTS_DIR}", file=sys.stderr)


if __name__ == "__main__":
    main()
