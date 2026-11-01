"""Ajuste FINAL (toda la historia desde 2011, sin bloque reservado) de los
3 modelos de J1 League (league_id=968), config validada por walk-forward
en esta sesion.

    goles:    team_poisson (NO Dixon-Coles) -- CASO ESPECIAL, unica liga de
              las 10 probadas donde el baseline simple (EWMA por equipo con
              decaimiento temporal) le gana limpio a Dixon-Coles en las 3
              metricas a la vez (log_loss 0.4953->0.4862, 1X2 1.0836->
              1.0524, ece 0.0146->0.0059). No hay parametros por equipo que
              persistir como artefacto -- el modelo se "ajusta" reproduciendo
              el historial completo en cada prediccion (igual costo que
              Dixon-Coles, que tambien reconstruye el historial al servir).
    corners:  LightGBM-NB, half_life_days=20 + successful_passes.
    tarjetas: LightGBM-NB, half_life_days=90, sin variables nuevas.

Uso:
    python scripts/train_j1league_production.py
"""

import json
import sys
from pathlib import Path

import duckdb

from models.count_dispersion import estimate_alpha_method_of_moments
from models.count_model import CountModel
from scripts.clean_league_data import load_clean_fixtures
from scripts.train_cards_single_league import CARDS_FEATURE_NAMES as CARDS_FEATURE_NAMES_WITH_TRAILING
from scripts.train_cards_single_league import build_cards_rows
from scripts.train_ligue1_production import build_corners_rows_with_passes, CORNERS_FEATURE_NAMES as CORNERS_FEATURE_NAMES_PASSES
from scripts.train_goals_single_league import to_target_rows

REPO_ROOT = Path(__file__).resolve().parents[1]
DB_PATH = REPO_ROOT / "data" / "football.duckdb"
ARTIFACTS_DIR = REPO_ROOT / "artifacts"

LEAGUE_ID = 968
MIN_SEASON = "2011"
TEAM_POISSON_CONFIG = {"half_life_days": 180.0, "min_matches": 10.0}
CARDS_FEATURE_NAMES = CARDS_FEATURE_NAMES_WITH_TRAILING  # default: half_life=90, sin extras (se fija aparte)

WALK_FORWARD_METRICS = {
    "goals": {"model": "team_poisson", "1x2_log_loss": 1.0524, "totals_log_loss": 0.4862, "ece": 0.0059},
    "corners": {"model": "lightgbm_nb", "log_loss": 0.5735, "auc": 0.773, "ece": 0.0317},
    "cards": {"model": "lightgbm_nb", "log_loss": 0.3975, "auc": 0.861, "ece": 0.0224},
}


def main() -> None:
    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    conn = duckdb.connect(str(DB_PATH), read_only=True)

    df = load_clean_fixtures(conn, league_id=LEAGUE_ID, min_season=MIN_SEASON)
    target_rows = to_target_rows(df)
    print(f"J1 League: {len(target_rows)} partidos limpios (desde {MIN_SEASON})", file=sys.stderr)

    # ---- goles: team_poisson -- sin artefacto que persistir, solo config ----
    print("Goles usa team_poisson -- config guardada en manifest, sin artefacto de parametros.", file=sys.stderr)

    # ---- corners: half_life=20 + successful_passes ----
    corners_rows = build_corners_rows_with_passes(conn, target_rows, LEAGUE_ID, corners_form_half_life_days=20.0)

    corners_model = CountModel(CORNERS_FEATURE_NAMES_PASSES)
    corners_model.fit(corners_rows)
    corners_mu = corners_model.predict_batch([r.features for r in corners_rows])
    corners_alpha = estimate_alpha_method_of_moments([float(r.value) for r in corners_rows], corners_mu)
    corners_model.booster.save_model(str(ARTIFACTS_DIR / "j1league_968_corners_model.txt"))
    (ARTIFACTS_DIR / "j1league_968_corners_meta.json").write_text(
        json.dumps({"feature_names": list(CORNERS_FEATURE_NAMES_PASSES), "alpha": corners_alpha}, indent=2),
        encoding="utf-8", newline="\n",
    )
    print(f"Corners ajustado sobre {len(corners_rows):,} filas y guardado.", file=sys.stderr)

    # ---- tarjetas: half_life=90, sin extras ----
    cards_rows = build_cards_rows(conn, target_rows, LEAGUE_ID, cards_form_half_life_days=90.0, include_trailing=False)
    cards_model = CountModel(CARDS_FEATURE_NAMES_WITH_TRAILING[:-2])
    cards_model.fit(cards_rows)
    cards_mu = cards_model.predict_batch([r.features for r in cards_rows])
    cards_alpha = estimate_alpha_method_of_moments([float(r.value) for r in cards_rows], cards_mu)
    cards_model.booster.save_model(str(ARTIFACTS_DIR / "j1league_968_cards_model.txt"))
    (ARTIFACTS_DIR / "j1league_968_cards_meta.json").write_text(
        json.dumps({"feature_names": list(CARDS_FEATURE_NAMES_WITH_TRAILING[:-2]), "alpha": cards_alpha}, indent=2),
        encoding="utf-8", newline="\n",
    )
    print(f"Tarjetas ajustado sobre {len(cards_rows):,} filas y guardado.", file=sys.stderr)

    manifest = {
        "league_id": LEAGUE_ID,
        "league_name": "J1 League (Japon)",
        "data_window": {"min_season": MIN_SEASON, "excluded_seasons": [], "n_fixtures": len(target_rows)},
        "markets": {
            "goals": {"model": "team_poisson", "config": TEAM_POISSON_CONFIG},
            "corners": {
                "model": "lightgbm_nb", "feature_names": list(CORNERS_FEATURE_NAMES_PASSES),
                "corners_form_half_life_days": 20.0, "extra_feature": "successful_passes", "alpha": corners_alpha,
                "artifact": "j1league_968_corners_model.txt", "meta": "j1league_968_corners_meta.json",
            },
            "cards": {
                "model": "lightgbm_nb", "feature_names": list(CARDS_FEATURE_NAMES_WITH_TRAILING[:-2]),
                "cards_form_half_life_days": 90.0, "trailing_reaction": False, "alpha": cards_alpha,
                "artifact": "j1league_968_cards_model.txt", "meta": "j1league_968_cards_meta.json",
            },
        },
        "walk_forward_reference_metrics": WALK_FORWARD_METRICS,
    }
    (ARTIFACTS_DIR / "j1league_968_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8", newline="\n")
    print(f"Listo. Artefactos de J1 League en {ARTIFACTS_DIR}", file=sys.stderr)


if __name__ == "__main__":
    main()
