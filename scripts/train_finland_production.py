"""Train Veikkausliiga (Finlandia) models on complete seasons from 2016."""

import json
import sys
from pathlib import Path

import duckdb

from models.baselines import TeamMeanPoissonConfig
from models.count_dispersion import estimate_alpha_method_of_moments
from models.count_model import CountModel
from scripts.clean_league_data import load_clean_fixtures
from scripts.train_belgium_production import build_belgium_cards_rows_with_saves
from scripts.train_cards_single_league import CARDS_FEATURE_NAMES as CARDS_NAMES_WITH_TRAILING
from scripts.train_corners_single_league import CORNERS_FEATURE_NAMES as CORNERS_NAMES_WITH_TRAILING
from scripts.train_corners_single_league import build_corners_rows
from scripts.train_goals_single_league import to_target_rows


ROOT = Path(__file__).resolve().parents[1]
DB_PATH = ROOT / "data" / "football.duckdb"
ARTIFACTS_DIR = ROOT / "artifacts"
LEAGUE_ID = 292
PREFIX = "finland_292"
MIN_SEASON = "2016"
# 2026 tiene seasons.finished=True pero termina 2026-08-31 (vs. 2025 que
# termina 2025-11-09) y solo 133 partidos vs. los 177 de 2025 -- 133 es
# casi exactamente el todos-contra-todos regular (12*11=132) SIN la
# ronda de campeonato/descenso de sept-nov que si esta en 2025 y años
# previos. finished=True no es confiable aqui (mismo patron de riesgo
# que Super Lig/China/Eliteserien/K League, aunque alli el indicador
# era NS=0 en vez de finished mal puesto). Se excluye a mano.
EXCLUDED_SEASONS = ["2026"]
# goles: Dixon-Coles calibrado (xi=0.0005, home_advantage=0.4) PERDIA
# las 3 metricas gate contra team_poisson (log_loss 0.4970 vs 0.4858,
# 1x2_log_loss 1.0536 vs 1.0249, ece 0.0367 vs 0.0147) -- ni siquiera
# gano 1x2_log_loss como en otros casos marginales. team_poisson es el
# modelo final.
GOALS_CONFIG = TeamMeanPoissonConfig()
CORNERS_FORM_HALF_LIFE_DAYS = 180.0
CARDS_FORM_HALF_LIFE_DAYS = 60.0
CORNERS_FEATURE_NAMES = CORNERS_NAMES_WITH_TRAILING[:-2]
CARDS_FEATURE_NAMES = CARDS_NAMES_WITH_TRAILING[:-2] + (
    "own_saves_for_rate", "own_saves_against_rate", "own_saves_rolling5",
)

WALK_FORWARD_METRICS = {
    "goals": {"model": "team_poisson", "log_loss": 0.4858410173, "1x2_log_loss": 1.0248794050, "ece": 0.0147444119},
    "corners": {"model": "lightgbm_nb", "log_loss": 0.5809401007, "auc": 0.7707896765, "ece": 0.0349038496},
    "cards": {"model": "lightgbm_nb", "log_loss": 0.4930393236, "auc": 0.8410015540, "ece": 0.0077816526},
}


def main():
    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    conn = duckdb.connect(str(DB_PATH), read_only=True)
    fixtures = load_clean_fixtures(
        conn, league_id=LEAGUE_ID, min_season=MIN_SEASON, exclude_seasons=EXCLUDED_SEASONS,
    )
    target_rows = to_target_rows(fixtures)
    print(f"Veikkausliiga: {len(target_rows)} complete-season fixtures", file=sys.stderr)

    # ---- goles: team_poisson -- sin artefacto que persistir, solo config ----
    print("Goles usa team_poisson -- config guardada en manifest, sin artefacto de parametros.", file=sys.stderr)

    # ---- corners: half_life=180, sin variables extra, sin trailing ----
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

    # ---- tarjetas: half_life=60 (default) + saves (rolling5), sin trailing ----
    cards_rows = build_belgium_cards_rows_with_saves(
        conn, target_rows, LEAGUE_ID, cards_form_half_life_days=CARDS_FORM_HALF_LIFE_DAYS,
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
        "league_name": "Veikkausliiga (Finlandia)",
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
                "extra_feature": "saves", "trailing_reaction": False,
                "alpha": cards_alpha, "artifact": f"{PREFIX}_cards_model.txt", "meta": f"{PREFIX}_cards_meta.json",
            },
        },
        "walk_forward_reference_metrics": WALK_FORWARD_METRICS,
    }
    (ARTIFACTS_DIR / f"{PREFIX}_manifest.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8", newline="\n"
    )
    print(f"Veikkausliiga artifacts ready in {ARTIFACTS_DIR}", file=sys.stderr)


if __name__ == "__main__":
    main()
