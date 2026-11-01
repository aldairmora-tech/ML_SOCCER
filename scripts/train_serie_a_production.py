"""Ajuste FINAL (toda la historia, sin bloque reservado) de los 3 modelos
de Serie A Italia (league_id=384), config validada por walk-forward en
esta sesion.

    goles:    Dixon-Coles (xi=0.0003, home_advantage=0.32), SIN residual
              (mismo trade-off que La Liga/Premier League: el residual
              mejora 1X2 pero empeora ECE ~30%, no se adopta).
    corners:  LightGBM-NB, half_life_days=90, CON XI/alineacion titular
              (features/build_lineup_features.py), preset LightGBM "reg"
              (num_leaves=7, min_data_in_leaf=40, learning_rate=0.03,
              num_iterations=150), SIN trailing-reaction. Cambio aplicado
              2026-10-29 tras `scripts/sweep_corners_xi.py --league-id 384`
              (18 configs: 6 half-lives x 3 presets): la linea 10.5 Under
              es positiva en las 3 ventanas disjuntas en el 100% de los
              half-lives bajo el preset "reg" (6/6) -- la cross-config
              robustness mas alta encontrada en todo el proyecto para esta
              feature (supera el 6/8 de Noruega/444) -- y 3 de 5 bootstraps
              (10k resamples) no tocan cero: hl=45 n=458 roi=+8.87%
              CI=[+0.80%,+17.04%]; hl=90 n=491 roi=+8.73%
              CI=[+1.00%,+16.39%] (el mas limpio); hl=180 n=498 roi=+7.63%
              CI=[+0.18%,+15.10%]. Confirmado por ablacion contra el
              baseline sin XI (mismas 3 ventanas): sin XI la linea 10.5
              Under fallaba solo en W2 (-5.61%); con XI+reg, W2 se vuelve
              positiva en los 6 half-lives sin excepcion. El preset
              "default" (sin regularizar) NO rescata W2 -- el efecto es
              especifico de la regularizacion media, no un artefacto
              generico de agregar XI. Se eligio half_life=90 (el bootstrap
              mas limpio de los 3 candidatos). `corners_lines_allowed:
              {10.5}` en LEAGUE_SELECTION_OVERRIDES[384] restringe el
              mercado a esta unica linea validada -- picks_log/
              DIAGNOSTICO_SERIEA_384.md documenta el detalle completo.
    tarjetas: LightGBM-NB, config DEFAULT completa (half_life=60 +
              trailing-reaction) -- esta liga ya estaba casi optima de
              entrada (AUC 0.852 sin tocar nada); ninguna variable nueva
              aporto lo suficiente para justificar el cambio.

Uso:
    python scripts/train_serie_a_production.py
"""

import json
import sys
from pathlib import Path

import duckdb

from features.build_lineup_features import XIConfig, build_xi_features, load_lineup_inputs
from models.count_dispersion import estimate_alpha_method_of_moments
from models.count_model import CountFeatureRow, CountModel, CountModelConfig, DEFAULT_LGBM_PARAMS
from models.dixon_coles import DixonColesConfig, fit_dixon_coles
from scripts.clean_league_data import load_clean_fixtures
from scripts.train_cards_single_league import CARDS_FEATURE_NAMES, build_cards_rows
from scripts.train_corners_single_league import CORNERS_FEATURE_NAMES as CORNERS_FEATURE_NAMES_WITH_TRAILING
from scripts.train_corners_single_league import build_corners_rows
from scripts.train_goals_single_league import to_target_rows

REPO_ROOT = Path(__file__).resolve().parents[1]
DB_PATH = REPO_ROOT / "data" / "football.duckdb"
ARTIFACTS_DIR = REPO_ROOT / "artifacts"

LEAGUE_ID = 384
DC_CONFIG = DixonColesConfig(xi=0.0003, home_advantage=0.32)
CORNERS_FORM_HALF_LIFE_DAYS = 90.0
# Preset "reg" de scripts/experiment_goals_lgbm_nb.py (no se importa ese
# modulo directo -- crea un import circular con predict_per_league.py via
# experiment_goals_over_under.load_manifest).
CORNERS_LGBM_PARAMS = dict(DEFAULT_LGBM_PARAMS, num_leaves=7, min_data_in_leaf=40, learning_rate=0.03, num_iterations=150)
CORNERS_BASE_FEATURE_NAMES = CORNERS_FEATURE_NAMES_WITH_TRAILING[:-2]
# Subconjunto de 5 features de XI usado por scripts/sweep_corners_xi.py --
# NO el XI_FEATURE_NAMES de 8 campos de features/build_lineup_features.py
# (ese es el set completo que usan Portugal/Suecia/Championship para
# Cards; el hallazgo validado aqui se barrio con este subconjunto de 5,
# hay que reproducirlo exacto).
XI_FEATURE_NAMES = ("xi_continuity", "xi_delta", "xi_attenuation", "xi_usual_absent_weight", "xi_new_starters_count")
CORNERS_FEATURE_NAMES = CORNERS_BASE_FEATURE_NAMES + XI_FEATURE_NAMES

WALK_FORWARD_METRICS = {
    "goals": {"model": "dixon_coles", "1x2_log_loss": 1.0013, "totals_log_loss": 0.4916, "ece": 0.0114},
    "corners": {"model": "lightgbm_nb", "log_loss": 0.5789, "auc": 0.770, "ece": 0.0298},
    "cards": {"model": "lightgbm_nb", "log_loss": 0.4774, "auc": 0.852, "ece": 0.0077},
}


def build_corners_rows_with_xi(conn, target_rows, league_id: int, virtual_row=None) -> list[CountFeatureRow]:
    """Corners genericos (half_life=90, fijo) + 5 features de continuidad
    del XI titular (validado en `scripts/sweep_corners_xi.py --league-id
    384`, ver docstring del modulo). Firma `(conn, target_rows, league_id,
    virtual_row=None)` -- misma convencion posicional que el resto de los
    builders nativos de corners del proyecto (crosses/passes/SOT), para
    que encaje con las llamadas posicionales del harness de backtest."""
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


def main() -> None:
    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    conn = duckdb.connect(str(DB_PATH), read_only=True)

    df = load_clean_fixtures(conn, league_id=LEAGUE_ID)
    target_rows = to_target_rows(df)
    print(f"Serie A: {len(target_rows)} partidos limpios", file=sys.stderr)

    # ---- goles: Dixon-Coles final, sin residual ----
    dc_params = fit_dixon_coles(target_rows, LEAGUE_ID, DC_CONFIG)
    dc_json = {
        str(LEAGUE_ID): {
            "attack": {str(t): v for t, v in dc_params.attack.items()},
            "defense": {str(t): v for t, v in dc_params.defense.items()},
            "rho": dc_params.rho, "home_advantage": dc_params.home_advantage, "xi": DC_CONFIG.xi,
        }
    }
    (ARTIFACTS_DIR / "serie_a_384_dixon_coles.json").write_text(json.dumps(dc_json, indent=2), encoding="utf-8", newline="\n")
    print("Goles (Dixon-Coles) ajustado y guardado.", file=sys.stderr)

    # ---- corners: half_life=90, CON XI, preset LightGBM "reg" ----
    corners_rows = build_corners_rows_with_xi(conn, target_rows, LEAGUE_ID)
    corners_model = CountModel(CORNERS_FEATURE_NAMES, CountModelConfig(lgbm_params=CORNERS_LGBM_PARAMS))
    corners_model.fit(corners_rows)
    corners_mu = corners_model.predict_batch([r.features for r in corners_rows])
    corners_alpha = estimate_alpha_method_of_moments([float(r.value) for r in corners_rows], corners_mu)
    corners_model.booster.save_model(str(ARTIFACTS_DIR / "serie_a_384_corners_model.txt"))
    (ARTIFACTS_DIR / "serie_a_384_corners_meta.json").write_text(
        json.dumps({"feature_names": list(CORNERS_FEATURE_NAMES), "alpha": corners_alpha}, indent=2),
        encoding="utf-8", newline="\n",
    )
    print(f"Corners ajustado sobre {len(corners_rows):,} filas y guardado.", file=sys.stderr)

    # ---- tarjetas: config default completa (half_life=60 + trailing) ----
    cards_rows = build_cards_rows(conn, target_rows, LEAGUE_ID)
    cards_model = CountModel(CARDS_FEATURE_NAMES)
    cards_model.fit(cards_rows)
    cards_mu = cards_model.predict_batch([r.features for r in cards_rows])
    cards_alpha = estimate_alpha_method_of_moments([float(r.value) for r in cards_rows], cards_mu)
    cards_model.booster.save_model(str(ARTIFACTS_DIR / "serie_a_384_cards_model.txt"))
    (ARTIFACTS_DIR / "serie_a_384_cards_meta.json").write_text(
        json.dumps({"feature_names": list(CARDS_FEATURE_NAMES), "alpha": cards_alpha}, indent=2),
        encoding="utf-8", newline="\n",
    )
    print(f"Tarjetas ajustado sobre {len(cards_rows):,} filas y guardado.", file=sys.stderr)

    manifest = {
        "league_id": LEAGUE_ID,
        "league_name": "Serie A (Italia)",
        "data_window": {"min_season": None, "excluded_seasons": [], "n_fixtures": len(target_rows)},
        "markets": {
            "goals": {
                "model": "dixon_coles",
                "config": {"xi": DC_CONFIG.xi, "home_advantage": DC_CONFIG.home_advantage},
                "residual_boost": False,
                "artifact": "serie_a_384_dixon_coles.json",
            },
            "corners": {
                "model": "lightgbm_nb", "feature_names": list(CORNERS_FEATURE_NAMES),
                "corners_form_half_life_days": CORNERS_FORM_HALF_LIFE_DAYS, "trailing_reaction": False, "alpha": corners_alpha,
                "artifact": "serie_a_384_corners_model.txt", "meta": "serie_a_384_corners_meta.json",
            },
            "cards": {
                "model": "lightgbm_nb", "feature_names": list(CARDS_FEATURE_NAMES),
                "cards_form_half_life_days": 60.0, "trailing_reaction": True, "alpha": cards_alpha,
                "artifact": "serie_a_384_cards_model.txt", "meta": "serie_a_384_cards_meta.json",
            },
        },
        "walk_forward_reference_metrics": WALK_FORWARD_METRICS,
    }
    (ARTIFACTS_DIR / "serie_a_384_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8", newline="\n")
    print(f"Listo. Artefactos de Serie A en {ARTIFACTS_DIR}", file=sys.stderr)


if __name__ == "__main__":
    main()
