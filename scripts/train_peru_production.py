"""Train Primera Division (Peru) models on complete seasons from 2017."""

import json
import sys
from pathlib import Path

import duckdb

from features.build_lineup_features import XIConfig, build_xi_features, load_lineup_inputs
from models.baselines import TeamMeanPoissonConfig
from models.count_dispersion import estimate_alpha_method_of_moments
from models.count_model import CountFeatureRow, CountModel, CountModelConfig, DEFAULT_LGBM_PARAMS
from scripts.clean_league_data import load_clean_fixtures
from scripts.train_cards_single_league import CARDS_FEATURE_NAMES
from scripts.train_cards_single_league import build_cards_rows
from scripts.train_corners_single_league import CORNERS_FEATURE_NAMES as CORNERS_NAMES_WITH_TRAILING
from scripts.train_corners_single_league import build_corners_rows
from scripts.train_goals_single_league import to_target_rows


ROOT = Path(__file__).resolve().parents[1]
DB_PATH = ROOT / "data" / "football.duckdb"
ARTIFACTS_DIR = ROOT / "artifacts"
LEAGUE_ID = 764
PREFIX = "peru_764"
MIN_SEASON = "2017"
EXCLUDED_SEASONS: list[str] = []  # 2026 (en curso, con NS reales) descartada automaticamente por clean_league_data
# goals: Dixon-Coles calibrado (xi=0.0005, home_advantage=0.4) ganaba
# 1x2_log_loss (1.0177 vs 1.0404) pero perdia claro log_loss (0.4930 vs
# 0.4856) Y ece (0.0175 vs 0.0055) contra team_poisson -- no es gane
# limpio. team_poisson queda como modelo final.
GOALS_CONFIG = TeamMeanPoissonConfig()
CARDS_FORM_HALF_LIFE_DAYS = 60.0

# Corners: XI/alineacion titular agregada 2026-10-29 tras
# `scripts/sweep_corners_xi.py --league-id 764` (18 configs: 6 half-lives
# x 3 presets LightGBM). Linea 8.5 Under es positiva en las 3 ventanas
# disjuntas en el 100% de los half-lives (18/18) -- la robustez cruzada
# mas alta de TODO el proyecto, supera incluso el 6/8 de Noruega/444.
# Bootstrap (10k resamples): 5 de 18 configs no tocan cero; se elige
# hl=30/reg2 (el mas limpio, CI=[+3.48%,+32.83%], n=336, roi=+18.09%).
# Ablacion confirma que sin XI esta linea era NEGATIVA en W0 (-3.80%) y
# W1 (-2.95%), solo positiva en W2 (+11.08%) -- XI da vuelta W0/W1 por
# completo. `corners_lines_allowed: {8.5}` en LEAGUE_SELECTION_OVERRIDES.
# Detalle completo en picks_log/DIAGNOSTICO_PERU_764.md.
CORNERS_FORM_HALF_LIFE_DAYS = 30.0
CORNERS_LGBM_PARAMS = dict(DEFAULT_LGBM_PARAMS, num_leaves=5, min_data_in_leaf=60, learning_rate=0.02, num_iterations=100)
CORNERS_BASE_FEATURE_NAMES = CORNERS_NAMES_WITH_TRAILING[:-2]
# Subconjunto de 5 features de XI usado por scripts/sweep_corners_xi.py --
# NO el XI_FEATURE_NAMES de 8 campos de features/build_lineup_features.py
# (ese es el set completo que usan Portugal/Suecia/Championship para
# Cards; mezclarlos revienta LightGBM con un mismatch de feature count).
XI_FEATURE_NAMES = ("xi_continuity", "xi_delta", "xi_attenuation", "xi_usual_absent_weight", "xi_new_starters_count")
CORNERS_FEATURE_NAMES = CORNERS_BASE_FEATURE_NAMES + XI_FEATURE_NAMES


def build_corners_rows_with_xi(conn, target_rows, league_id: int, virtual_row=None) -> list[CountFeatureRow]:
    """Corners generico (half_life=30, fijo) + 5 features de continuidad
    del XI titular. Firma `(conn, target_rows, league_id, virtual_row=None)`
    -- misma convencion posicional que el resto de los builders nativos de
    corners del proyecto, para encajar con las llamadas posicionales del
    harness de backtest."""
    base_rows = build_corners_rows(
        conn, target_rows, league_id,
        corners_form_half_life_days=CORNERS_FORM_HALF_LIFE_DAYS,
        include_trailing=False, virtual_row=virtual_row,
    )
    lineup_rows, quality_rows, fixture_rows = load_lineup_inputs(conn)
    xi_rows = build_xi_features(lineup_rows, quality_rows, fixture_rows, XIConfig())
    allowed_ids = {r.fixture_id for r in target_rows} | ({virtual_row.fixture_id} if virtual_row is not None else set())
    xi_by_key = {(f.fixture_id, f.team_id): f for f in xi_rows if f.fixture_id in allowed_ids}

    rows: list[CountFeatureRow] = []
    for r in base_rows:
        own_xi = xi_by_key.get((r.fixture_id, r.team_id))
        xi_feats = (
            (own_xi.xi_continuity, own_xi.xi_delta, own_xi.xi_attenuation, own_xi.xi_usual_absent_weight, float(own_xi.xi_new_starters_count))
            if (own_xi is not None and own_xi.xi_available) else (0.5, 0.0, 0.0, 0.0, 0.0)
        )
        rows.append(CountFeatureRow(
            fixture_id=r.fixture_id, league_id=r.league_id, starting_at=r.starting_at,
            team_id=r.team_id, is_home=r.is_home, value=r.value, features=r.features + xi_feats,
        ))
    return rows
# tarjetas: half_life=60 (default) YA era el mejor del grid (ningun otro
# valor gano limpio). Sobre esa base, shots_blocked, xi Y
# trailing-reaction ganaban limpio las 3; trailing-reaction gano MAS
# metricas (mejor log_loss Y mejor ece que los otros dos, auc competitivo)
# -- primera liga donde trailing-reaction se adopta en tarjetas. Se usa
# build_cards_rows con su default include_trailing=True (sin builder
# nuevo, es la config base del modulo).

WALK_FORWARD_METRICS = {
    "goals": {"model": "team_poisson", "log_loss": 0.4856044970, "1x2_log_loss": 1.0404202602, "ece": 0.0054660211},
    "corners": {"model": "lightgbm_nb", "log_loss": 0.5780351674, "auc": 0.7688699061, "ece": 0.0265153319},
    "cards": {"model": "lightgbm_nb", "log_loss": 0.4934612284, "auc": 0.8320966285, "ece": 0.0165898830},
}


def main():
    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    conn = duckdb.connect(str(DB_PATH), read_only=True)
    fixtures = load_clean_fixtures(
        conn, league_id=LEAGUE_ID, min_season=MIN_SEASON, exclude_seasons=EXCLUDED_SEASONS,
    )
    target_rows = to_target_rows(fixtures)
    print(f"Primera Division (Peru): {len(target_rows)} complete-season fixtures", file=sys.stderr)

    # ---- goles: team_poisson -- sin artefacto que persistir, solo config ----
    print("Goles usa team_poisson -- config guardada en manifest, sin artefacto de parametros.", file=sys.stderr)

    # ---- corners: half_life=30, CON XI, preset LightGBM "reg2" ----
    corners_rows = build_corners_rows_with_xi(conn, target_rows, LEAGUE_ID)
    corners_model = CountModel(CORNERS_FEATURE_NAMES, CountModelConfig(lgbm_params=CORNERS_LGBM_PARAMS))
    corners_model.fit(corners_rows)
    corners_mu = corners_model.predict_batch([r.features for r in corners_rows])
    corners_alpha = estimate_alpha_method_of_moments([float(r.value) for r in corners_rows], corners_mu)
    corners_model.booster.save_model(str(ARTIFACTS_DIR / f"{PREFIX}_corners_model.txt"))
    (ARTIFACTS_DIR / f"{PREFIX}_corners_meta.json").write_text(
        json.dumps({"feature_names": list(CORNERS_FEATURE_NAMES), "alpha": corners_alpha}, indent=2),
        encoding="utf-8", newline="\n",
    )
    print(f"Corners ajustado sobre {len(corners_rows):,} filas y guardado.", file=sys.stderr)

    # ---- tarjetas: half_life=60 (default) + trailing-reaction ----
    cards_rows = build_cards_rows(
        conn, target_rows, LEAGUE_ID,
        cards_form_half_life_days=CARDS_FORM_HALF_LIFE_DAYS,
        include_trailing=True,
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
        "league_name": "Primera Division (Peru)",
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
                "trailing_reaction": True, "alpha": cards_alpha,
                "artifact": f"{PREFIX}_cards_model.txt", "meta": f"{PREFIX}_cards_meta.json",
            },
        },
        "walk_forward_reference_metrics": WALK_FORWARD_METRICS,
    }
    (ARTIFACTS_DIR / f"{PREFIX}_manifest.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8", newline="\n"
    )
    print(f"Primera Division (Peru) artifacts ready in {ARTIFACTS_DIR}", file=sys.stderr)


if __name__ == "__main__":
    main()
