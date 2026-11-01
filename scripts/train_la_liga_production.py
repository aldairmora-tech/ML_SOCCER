"""Ajuste FINAL (toda la historia disponible, sin bloque reservado) de los
3 modelos de La Liga (league_id=564) con la configuracion ya validada por
walk-forward en esta sesion. A diferencia de los scripts
train_*_single_league.py (que MIDEN el modelo prediciendo bloques futuros),
este fija los parametros de PRODUCCION en artifacts/ -- igual que
scripts/train_final_models.py hace para el resto de ligas.

Config adoptada (ver resumen en artifacts/la_liga_564_manifest.json):
    goles:    Dixon-Coles, xi=0.0005, home_advantage=0.27, sin residual
              (descartado: sobreajuste de muestra chica en una sola liga).
    corners:  LightGBM-NB, CORNERS_FEATURE_NAMES (13 features) con
              half_life_days=90 en Forma de corners + trailing-reaction.
    tarjetas: LightGBM-NB, CARDS_FEATURE_NAMES (15 features) + trailing-reaction.

Uso:
    python scripts/train_la_liga_production.py
"""

import json
import sys
from pathlib import Path

import duckdb

from models.count_dispersion import estimate_alpha_method_of_moments
from models.dixon_coles import DixonColesConfig, fit_dixon_coles
from scripts.clean_league_data import load_clean_fixtures
from scripts.train_cards_single_league import CARDS_FEATURE_NAMES, build_cards_rows
from scripts.train_corners_single_league import CORNERS_FEATURE_NAMES, build_corners_rows
from scripts.train_goals_single_league import to_target_rows

REPO_ROOT = Path(__file__).resolve().parents[1]
DB_PATH = REPO_ROOT / "data" / "football.duckdb"
ARTIFACTS_DIR = REPO_ROOT / "artifacts"

LEAGUE_ID = 564
MIN_SEASON = "2017/2018"
EXCLUDE_SEASONS = ["2016/2017"]
DC_CONFIG = DixonColesConfig(xi=0.0005, home_advantage=0.27)

# Metricas walk-forward de referencia (esta sesion), para trazabilidad --
# NO son las metricas del ajuste final (que es in-sample, igual que
# train_final_models.py para el resto de ligas).
WALK_FORWARD_METRICS = {
    "goals": {"model": "dixon_coles", "1x2_log_loss": 0.9976, "totals_log_loss": 0.4793, "ece": 0.0128},
    "corners": {"model": "lightgbm_nb", "log_loss": 0.5584, "auc": 0.7806, "ece": 0.0205},
    "cards": {"model": "lightgbm_nb", "log_loss": 0.5068, "auc": 0.8295, "ece": 0.0140},
}


def main() -> None:
    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    conn = duckdb.connect(str(DB_PATH), read_only=True)

    df = load_clean_fixtures(conn, league_id=LEAGUE_ID, min_season=MIN_SEASON, exclude_seasons=EXCLUDE_SEASONS)
    target_rows = to_target_rows(df)
    print(f"La Liga: {len(target_rows)} partidos limpios ({MIN_SEASON} a la ultima temporada completa)", file=sys.stderr)

    # ---- goles: Dixon-Coles final, toda la historia ----
    dc_params = fit_dixon_coles(target_rows, LEAGUE_ID, DC_CONFIG)
    dc_json = {
        str(LEAGUE_ID): {
            "attack": {str(t): v for t, v in dc_params.attack.items()},
            "defense": {str(t): v for t, v in dc_params.defense.items()},
            "rho": dc_params.rho,
            "home_advantage": dc_params.home_advantage,
            "xi": DC_CONFIG.xi,
        }
    }
    (ARTIFACTS_DIR / "la_liga_564_dixon_coles.json").write_text(json.dumps(dc_json, indent=2), encoding="utf-8", newline="\n")
    print("Goles (Dixon-Coles) ajustado y guardado.", file=sys.stderr)

    # ---- corners: LightGBM-NB final, toda la historia ----
    from models.count_model import CountModel

    corners_rows = build_corners_rows(conn, target_rows, LEAGUE_ID)
    corners_model = CountModel(CORNERS_FEATURE_NAMES)
    corners_model.fit(corners_rows)
    corners_mu = corners_model.predict_batch([r.features for r in corners_rows])
    corners_alpha = estimate_alpha_method_of_moments([float(r.value) for r in corners_rows], corners_mu)
    corners_model.booster.save_model(str(ARTIFACTS_DIR / "la_liga_564_corners_model.txt"))
    (ARTIFACTS_DIR / "la_liga_564_corners_meta.json").write_text(
        json.dumps({"feature_names": list(CORNERS_FEATURE_NAMES), "alpha": corners_alpha}, indent=2),
        encoding="utf-8", newline="\n",
    )
    print(f"Corners ajustado sobre {len(corners_rows):,} filas y guardado.", file=sys.stderr)

    # ---- tarjetas: LightGBM-NB final, toda la historia ----
    cards_rows = build_cards_rows(conn, target_rows, LEAGUE_ID)
    cards_model = CountModel(CARDS_FEATURE_NAMES)
    cards_model.fit(cards_rows)
    cards_mu = cards_model.predict_batch([r.features for r in cards_rows])
    cards_alpha = estimate_alpha_method_of_moments([float(r.value) for r in cards_rows], cards_mu)
    cards_model.booster.save_model(str(ARTIFACTS_DIR / "la_liga_564_cards_model.txt"))
    (ARTIFACTS_DIR / "la_liga_564_cards_meta.json").write_text(
        json.dumps({"feature_names": list(CARDS_FEATURE_NAMES), "alpha": cards_alpha}, indent=2),
        encoding="utf-8", newline="\n",
    )
    print(f"Tarjetas ajustado sobre {len(cards_rows):,} filas y guardado.", file=sys.stderr)

    # ---- manifest ----
    manifest = {
        "league_id": LEAGUE_ID,
        "league_name": "La Liga (España)",
        "data_window": {"min_season": MIN_SEASON, "excluded_seasons": EXCLUDE_SEASONS, "n_fixtures": len(target_rows)},
        "markets": {
            "goals": {
                "model": "dixon_coles",
                "config": {"xi": DC_CONFIG.xi, "home_advantage": DC_CONFIG.home_advantage, "reg_l2": DC_CONFIG.reg_l2},
                "residual_boost": False,
                "artifact": "la_liga_564_dixon_coles.json",
            },
            "corners": {
                "model": "lightgbm_nb",
                "feature_names": list(CORNERS_FEATURE_NAMES),
                "corners_form_half_life_days": 90.0,
                "trailing_reaction": True,
                "alpha": corners_alpha,
                "artifact": "la_liga_564_corners_model.txt",
                "meta": "la_liga_564_corners_meta.json",
            },
            "cards": {
                "model": "lightgbm_nb",
                "feature_names": list(CARDS_FEATURE_NAMES),
                "trailing_reaction": True,
                "alpha": cards_alpha,
                "artifact": "la_liga_564_cards_model.txt",
                "meta": "la_liga_564_cards_meta.json",
            },
        },
        "walk_forward_reference_metrics": WALK_FORWARD_METRICS,
    }
    (ARTIFACTS_DIR / "la_liga_564_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8", newline="\n")
    print(f"Listo. Artefactos de La Liga en {ARTIFACTS_DIR}", file=sys.stderr)


if __name__ == "__main__":
    main()
