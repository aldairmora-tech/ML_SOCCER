"""Train Superliga (Dinamarca) models on complete seasons from 2016/2017."""

import json
import sys
from pathlib import Path

import duckdb

from features.build_elo_features import build_elo_features
from features.build_form_features import FormConfig, TeamStatMatchRow, build_form_features
from features.elo import EloConfig
from features.new_stats import build_offsides_stat_rows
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
LEAGUE_ID = 271
PREFIX = "denmark_271"
MIN_SEASON = "2016/2017"
EXCLUDED_SEASONS: list[str] = []  # 2026/2027 (en curso, con NS reales) descartada automaticamente por clean_league_data
# goals: Dixon-Coles calibrado (xi=0.0001, home_advantage=0.15) ganaba
# 1x2_log_loss (1.0293 vs 1.0532) pero perdia claro log_loss (0.4931 vs
# 0.4881) Y ece (0.0206 vs 0.0146) contra team_poisson -- no es un gane
# limpio (mismo criterio estricto que descarto DC en K League 1).
# team_poisson queda como modelo final.
GOALS_CONFIG = TeamMeanPoissonConfig()
CORNERS_FORM_HALF_LIFE_DAYS = 120.0
CARDS_FORM_HALF_LIFE_DAYS = 180.0
CORNERS_FEATURE_NAMES = CORNERS_NAMES_WITH_TRAILING[:-2]
CARDS_FEATURE_NAMES = CARDS_NAMES_WITH_TRAILING[:-2] + (
    "own_offsides_for_rate", "own_offsides_against_rate", "own_offsides_rolling5",
)

WALK_FORWARD_METRICS = {
    "goals": {"model": "team_poisson", "log_loss": 0.4881094760, "1x2_log_loss": 1.0532002802, "ece": 0.0145527754},
    "corners": {"model": "lightgbm_nb", "log_loss": 0.5747994921, "auc": 0.7740240078, "ece": 0.0271516342},
    "cards": {"model": "lightgbm_nb", "log_loss": 0.4842361840, "auc": 0.8435751949, "ece": 0.0089961199},
}


def build_denmark_cards_rows_with_offsides(
    conn, target_rows, league_id, virtual_row=None, virtual_referee_id=None,
    cards_form_half_life_days=CARDS_FORM_HALF_LIFE_DAYS,
):
    """Append lagged offsides features (rolling5) adopted after
    scripts/improve_cards_single_league.py: gana log_loss, auc Y ece
    frente a la base con half_life=180 (unica variable que no empeora
    ninguna metrica, mejor que trailing-reaction que solo empataba auc)."""
    base = build_cards_rows(
        conn, target_rows, league_id,
        cards_form_half_life_days=cards_form_half_life_days,
        include_trailing=False, virtual_row=virtual_row, virtual_referee_id=virtual_referee_id,
    )
    stats = [r for r in build_offsides_stat_rows(conn) if r.league_id == league_id]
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
        FormConfig(season_reset_retain_fraction=0.7, absolute_cold_start_prior=1.9),
    )
    by_key = {(f.fixture_id, f.team_id): f for f in form}
    output = []
    for row in base:
        stat = by_key.get((row.fixture_id, row.team_id))
        if stat is None:
            continue
        recent = stat.value_for_rolling.get(5)
        extras = (
            stat.value_for_rate, stat.value_against_rate,
            recent if recent is not None else stat.value_for_rate,
        )
        output.append(CountFeatureRow(
            fixture_id=row.fixture_id, league_id=row.league_id, starting_at=row.starting_at,
            team_id=row.team_id, is_home=row.is_home, value=row.value,
            features=row.features + extras,
        ))
    return output


def main():
    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    conn = duckdb.connect(str(DB_PATH), read_only=True)
    fixtures = load_clean_fixtures(
        conn, league_id=LEAGUE_ID, min_season=MIN_SEASON, exclude_seasons=EXCLUDED_SEASONS,
    )
    target_rows = to_target_rows(fixtures)
    print(f"Superliga (Dinamarca): {len(target_rows)} complete-season fixtures", file=sys.stderr)

    # ---- goles: team_poisson -- sin artefacto que persistir, solo config ----
    print("Goles usa team_poisson -- config guardada en manifest, sin artefacto de parametros.", file=sys.stderr)

    # ---- corners: half_life=120, sin variables extra, sin trailing ----
    corners_rows = build_corners_rows(
        conn, target_rows, LEAGUE_ID,
        corners_form_half_life_days=CORNERS_FORM_HALF_LIFE_DAYS,
        include_trailing=False,
    )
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

    # ---- tarjetas: half_life=180 + offsides (rolling5), sin trailing ----
    cards_rows = build_denmark_cards_rows_with_offsides(conn, target_rows, LEAGUE_ID)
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
        "league_name": "Superliga (Dinamarca)",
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
                "artifact": f"{PREFIX}_corners_model.txt", "meta": f"{PREFIX}_corners_meta.json",
            },
            "cards": {
                "model": "lightgbm_nb", "feature_names": list(CARDS_FEATURE_NAMES),
                "cards_form_half_life_days": CARDS_FORM_HALF_LIFE_DAYS,
                "extra_feature": "offsides", "trailing_reaction": False,
                "alpha": cards_alpha, "artifact": f"{PREFIX}_cards_model.txt", "meta": f"{PREFIX}_cards_meta.json",
            },
        },
        "walk_forward_reference_metrics": WALK_FORWARD_METRICS,
    }
    (ARTIFACTS_DIR / f"{PREFIX}_manifest.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8", newline="\n"
    )
    print(f"Superliga (Dinamarca) artifacts ready in {ARTIFACTS_DIR}", file=sys.stderr)


if __name__ == "__main__":
    main()
