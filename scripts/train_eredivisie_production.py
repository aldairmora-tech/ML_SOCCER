"""Ajuste FINAL (toda la historia desde 2009/2010, sin bloque reservado) de
los 3 modelos de Eredivisie (league_id=72), config validada por walk-
forward en esta sesion.

    goles:    Dixon-Coles (xi=0.0003, home_advantage=0.32), SIN residual.
    corners:  LightGBM-NB, half_life_days=120, SIN trailing-reaction.
    tarjetas: LightGBM-NB, half_life_days=45, SIN variables nuevas (saves
              daba una mejora marginal, no justifico la complejidad extra).

Uso:
    python scripts/train_eredivisie_production.py
"""

import json
import sys
from pathlib import Path

import duckdb

from models.count_dispersion import estimate_alpha_method_of_moments
from models.count_model import CountModel
from models.dixon_coles import DixonColesConfig, fit_dixon_coles
from scripts.clean_league_data import load_clean_fixtures
from scripts.train_cards_single_league import CARDS_FEATURE_NAMES as CARDS_FEATURE_NAMES_WITH_TRAILING
from scripts.train_cards_single_league import build_cards_rows
from scripts.train_corners_single_league import CORNERS_FEATURE_NAMES as CORNERS_FEATURE_NAMES_WITH_TRAILING
from scripts.train_corners_single_league import build_corners_rows
from scripts.train_goals_single_league import to_target_rows

REPO_ROOT = Path(__file__).resolve().parents[1]
DB_PATH = REPO_ROOT / "data" / "football.duckdb"
ARTIFACTS_DIR = REPO_ROOT / "artifacts"

LEAGUE_ID = 72
MIN_SEASON = "2009/2010"
DC_CONFIG = DixonColesConfig(xi=0.0003, home_advantage=0.32)
CORNERS_FORM_HALF_LIFE_DAYS = 120.0
CARDS_FORM_HALF_LIFE_DAYS = 45.0
CORNERS_FEATURE_NAMES = CORNERS_FEATURE_NAMES_WITH_TRAILING[:-2]
CARDS_FEATURE_NAMES = CARDS_FEATURE_NAMES_WITH_TRAILING[:-2]

WALK_FORWARD_METRICS = {
    "goals": {"model": "dixon_coles", "1x2_log_loss": 0.9693, "totals_log_loss": 0.5021, "ece": 0.0128},
    "corners": {"model": "lightgbm_nb", "log_loss": 0.5644, "auc": 0.784, "ece": 0.0245},
    "cards": {"model": "lightgbm_nb", "log_loss": 0.4626, "auc": 0.843, "ece": 0.0132},
}


def main() -> None:
    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    conn = duckdb.connect(str(DB_PATH), read_only=True)

    df = load_clean_fixtures(conn, league_id=LEAGUE_ID, min_season=MIN_SEASON)
    target_rows = to_target_rows(df)
    print(f"Eredivisie: {len(target_rows)} partidos limpios (desde {MIN_SEASON})", file=sys.stderr)

    dc_params = fit_dixon_coles(target_rows, LEAGUE_ID, DC_CONFIG)
    dc_json = {
        str(LEAGUE_ID): {
            "attack": {str(t): v for t, v in dc_params.attack.items()},
            "defense": {str(t): v for t, v in dc_params.defense.items()},
            "rho": dc_params.rho, "home_advantage": dc_params.home_advantage, "xi": DC_CONFIG.xi,
        }
    }
    (ARTIFACTS_DIR / "eredivisie_72_dixon_coles.json").write_text(json.dumps(dc_json, indent=2), encoding="utf-8", newline="\n")
    print("Goles (Dixon-Coles) ajustado y guardado.", file=sys.stderr)

    corners_rows = build_corners_rows(conn, target_rows, LEAGUE_ID, corners_form_half_life_days=CORNERS_FORM_HALF_LIFE_DAYS, include_trailing=False)
    corners_model = CountModel(CORNERS_FEATURE_NAMES)
    corners_model.fit(corners_rows)
    corners_mu = corners_model.predict_batch([r.features for r in corners_rows])
    corners_alpha = estimate_alpha_method_of_moments([float(r.value) for r in corners_rows], corners_mu)
    corners_model.booster.save_model(str(ARTIFACTS_DIR / "eredivisie_72_corners_model.txt"))
    (ARTIFACTS_DIR / "eredivisie_72_corners_meta.json").write_text(
        json.dumps({"feature_names": list(CORNERS_FEATURE_NAMES), "alpha": corners_alpha}, indent=2),
        encoding="utf-8", newline="\n",
    )
    print(f"Corners ajustado sobre {len(corners_rows):,} filas y guardado.", file=sys.stderr)

    cards_rows = build_cards_rows(conn, target_rows, LEAGUE_ID, cards_form_half_life_days=CARDS_FORM_HALF_LIFE_DAYS, include_trailing=False)
    cards_model = CountModel(CARDS_FEATURE_NAMES)
    cards_model.fit(cards_rows)
    cards_mu = cards_model.predict_batch([r.features for r in cards_rows])
    cards_alpha = estimate_alpha_method_of_moments([float(r.value) for r in cards_rows], cards_mu)
    cards_model.booster.save_model(str(ARTIFACTS_DIR / "eredivisie_72_cards_model.txt"))
    (ARTIFACTS_DIR / "eredivisie_72_cards_meta.json").write_text(
        json.dumps({"feature_names": list(CARDS_FEATURE_NAMES), "alpha": cards_alpha}, indent=2),
        encoding="utf-8", newline="\n",
    )
    print(f"Tarjetas ajustado sobre {len(cards_rows):,} filas y guardado.", file=sys.stderr)

    manifest = {
        "league_id": LEAGUE_ID,
        "league_name": "Eredivisie (Paises Bajos)",
        "data_window": {"min_season": MIN_SEASON, "excluded_seasons": [], "n_fixtures": len(target_rows)},
        "markets": {
            "goals": {"model": "dixon_coles", "config": {"xi": DC_CONFIG.xi, "home_advantage": DC_CONFIG.home_advantage}, "residual_boost": False, "artifact": "eredivisie_72_dixon_coles.json"},
            "corners": {
                "model": "lightgbm_nb", "feature_names": list(CORNERS_FEATURE_NAMES),
                "corners_form_half_life_days": CORNERS_FORM_HALF_LIFE_DAYS, "trailing_reaction": False, "alpha": corners_alpha,
                "artifact": "eredivisie_72_corners_model.txt", "meta": "eredivisie_72_corners_meta.json",
            },
            "cards": {
                "model": "lightgbm_nb", "feature_names": list(CARDS_FEATURE_NAMES),
                "cards_form_half_life_days": CARDS_FORM_HALF_LIFE_DAYS, "trailing_reaction": False, "alpha": cards_alpha,
                "artifact": "eredivisie_72_cards_model.txt", "meta": "eredivisie_72_cards_meta.json",
            },
        },
        "walk_forward_reference_metrics": WALK_FORWARD_METRICS,
    }
    (ARTIFACTS_DIR / "eredivisie_72_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8", newline="\n")
    print(f"Listo. Artefactos de Eredivisie en {ARTIFACTS_DIR}", file=sys.stderr)


if __name__ == "__main__":
    main()
