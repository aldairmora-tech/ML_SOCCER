"""Train Allsvenskan (Suecia) models on complete seasons from 2017."""

import json
import sys
from pathlib import Path

import duckdb

from features.build_lineup_features import XI_FEATURE_NAMES, build_xi_features, load_lineup_inputs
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
LEAGUE_ID = 573
PREFIX = "sweden_573"
MIN_SEASON = "2017"
EXCLUDED_SEASONS: list[str] = []  # 2026 (en curso, con NS reales) descartada automaticamente por clean_league_data
# goals: Dixon-Coles calibrado (xi=0.001, home_advantage=0.27) perdia
# las 3 metricas gate contra team_poisson (log_loss 0.4862 vs 0.4854,
# 1x2_log_loss 1.0447 vs 1.0252, ece 0.0165 vs 0.0067). team_poisson
# queda como modelo final.
GOALS_CONFIG = TeamMeanPoissonConfig()
CORNERS_FORM_HALF_LIFE_DAYS = 120.0
CARDS_FORM_HALF_LIFE_DAYS = 90.0
CORNERS_FEATURE_NAMES = CORNERS_NAMES_WITH_TRAILING[:-2]
CARDS_FEATURE_NAMES = CARDS_NAMES_WITH_TRAILING[:-2] + XI_FEATURE_NAMES

WALK_FORWARD_METRICS = {
    "goals": {"model": "team_poisson", "log_loss": 0.4853539325, "1x2_log_loss": 1.0252293370, "ece": 0.0066871283},
    "corners": {"model": "lightgbm_nb", "log_loss": 0.5785037019, "auc": 0.7725909110, "ece": 0.0329369908},
    "cards": {"model": "lightgbm_nb", "log_loss": 0.4750991870, "auc": 0.8481721870, "ece": 0.0120774788},
}


def build_sweden_cards_rows_with_xi(
    conn, target_rows, league_id, virtual_row=None, virtual_referee_id=None,
    cards_form_half_life_days=CARDS_FORM_HALF_LIFE_DAYS,
):
    """Append XI (alineacion) features adopted after
    scripts/improve_cards_single_league.py: gana log_loss, auc Y ece
    frente a la base con half_life=90, y gana mas metricas (log_loss y
    auc) que shots_blocked, offsides y trailing-reaction, los otros
    candidatos que tambien mejoraban limpio."""
    base = build_cards_rows(
        conn, target_rows, league_id,
        cards_form_half_life_days=cards_form_half_life_days,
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


def main():
    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    conn = duckdb.connect(str(DB_PATH), read_only=True)
    fixtures = load_clean_fixtures(
        conn, league_id=LEAGUE_ID, min_season=MIN_SEASON, exclude_seasons=EXCLUDED_SEASONS,
    )
    target_rows = to_target_rows(fixtures)
    print(f"Allsvenskan: {len(target_rows)} complete-season fixtures", file=sys.stderr)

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

    # ---- tarjetas: half_life=90 + XI (alineacion), sin trailing ----
    cards_rows = build_sweden_cards_rows_with_xi(conn, target_rows, LEAGUE_ID)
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
        "league_name": "Allsvenskan (Suecia)",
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
                "extra_feature": "xi", "trailing_reaction": False,
                "alpha": cards_alpha, "artifact": f"{PREFIX}_cards_model.txt", "meta": f"{PREFIX}_cards_meta.json",
            },
        },
        "walk_forward_reference_metrics": WALK_FORWARD_METRICS,
    }
    (ARTIFACTS_DIR / f"{PREFIX}_manifest.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8", newline="\n"
    )
    print(f"Allsvenskan artifacts ready in {ARTIFACTS_DIR}", file=sys.stderr)


if __name__ == "__main__":
    main()
