"""Barrido de la feature XI/lineup (nunca probada para CORNERS -- solo
existia para tarjetas en 2 ligas) sobre el modelo de corners YA EN
PRODUCCION (reusa build_corners_rows, mismo feature set que
scripts/train_corners_single_league.py), agregando 5 features de
continuidad del XI titular del equipo propio. Half-life x preset
LightGBM, 3 ventanas disjuntas, cuotas reales de Corners Over/Under.

Uso:
    python scripts/sweep_corners_xi.py --league-id 82
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path

import duckdb

from features.build_lineup_features import XIConfig, build_xi_features, load_lineup_inputs
from models.count_dispersion import estimate_alpha_method_of_moments
from models.count_lines import build_count_matrix, derive_count_lines_from_matrix
from models.count_model import CountFeatureRow, CountModel, CountModelConfig
from scripts.clean_league_data import load_clean_fixtures
from scripts.experiment_goals_lgbm_nb import LGBM_PRESETS
from scripts.predict_per_league import load_manifest
from scripts.train_corners_single_league import CORNERS_FEATURE_NAMES as GENERIC_CORNERS_FEATURE_NAMES
from scripts.train_corners_single_league import build_corners_rows
from scripts.train_goals_single_league import to_target_rows

REPO_ROOT_DB = "data/football.duckdb"
HALF_LIVES = [30.0, 45.0, 60.0, 90.0, 120.0, 180.0]
PRESETS = list(LGBM_PRESETS)
XI_FEATURE_NAMES = ("xi_continuity", "xi_delta", "xi_attenuation", "xi_usual_absent_weight", "xi_new_starters_count")
MIN_BOOKMAKERS = 3
TOTAL_LINES = [6.5, 7.5, 8.5, 9.5, 10.5, 11.5, 12.5, 13.5]

WINDOWS = [
    ("2019-10-24", "2021-10-24", "W0"),
    ("2021-10-24", "2023-10-24", "W1"),
    ("2023-10-24", "2025-10-24", "W2"),
]


CORNERS_OU_MARKET_ID = 67


def load_corners_ou_odds(conn, fixture_id: int) -> dict:
    rows = conn.execute(
        "SELECT total, label, avg(value), count(DISTINCT bookmaker_id) FROM odds "
        "WHERE fixture_id = ? AND market_id = ? AND label IN ('Over','Under') GROUP BY 1, 2",
        [fixture_id, CORNERS_OU_MARKET_ID],
    ).fetchall()
    line_strs = {f"{line:g}": line for line in TOTAL_LINES}
    out: dict[float, dict] = {}
    for total_str, label, avg_odds, n_books in rows:
        line = line_strs.get(total_str)
        if line is None:
            continue
        out.setdefault(line, {})[label.lower()] = {"odds": float(avg_odds), "n_bookmakers": int(n_books)}
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--league-id", type=int, required=True)
    args = parser.parse_args()
    league_id = args.league_id
    out_path = Path(__file__).resolve().parents[1] / "picks_log" / f"sweep_corners_xi_{league_id}.json"

    conn = duckdb.connect(REPO_ROOT_DB, read_only=True)
    manifest = load_manifest(league_id)
    dw = manifest["data_window"]
    c_cfg = manifest["markets"]["corners"]
    # El sweep siempre llama al builder GENERICO (build_corners_rows), no el
    # nativo de produccion -- usar el feature set generico, no el del
    # manifest (que puede reflejar una feature nativa distinta como
    # "passes"/"crosses"/"SOT" con otro conteo de columnas).
    include_trailing = bool(c_cfg.get("trailing_reaction", False))
    # build_corners_rows omite las ultimas 2 features (trailing-reaction)
    # del tuple cuando include_trailing=False -- ajustar el nombre-set
    # genérico para que coincida (si no, mismatch de longitud con LightGBM).
    base_feature_names = GENERIC_CORNERS_FEATURE_NAMES if include_trailing else GENERIC_CORNERS_FEATURE_NAMES[:-2]

    df = load_clean_fixtures(conn, league_id=league_id, min_season=dw["min_season"], exclude_seasons=dw["excluded_seasons"])
    target_rows = sorted(to_target_rows(df), key=lambda r: (r.starting_at, r.fixture_id))
    allowed_ids = {r.fixture_id for r in target_rows}
    print(f"Corners XI sweep -- liga {league_id} ({len(target_rows)} partidos, trailing={include_trailing})")

    print("Cargando lineups (toda la base, una sola vez)...")
    lineup_rows, quality_rows, fixture_rows = load_lineup_inputs(conn)
    xi_rows = build_xi_features(lineup_rows, quality_rows, fixture_rows, XIConfig())
    xi_by_key = {(f.fixture_id, f.team_id): f for f in xi_rows if f.fixture_id in allowed_ids}
    n_available = sum(1 for f in xi_by_key.values() if f.xi_available)
    print(f"  XI disponible para {n_available} de {len(target_rows) * 2} filas team-partido")

    results = []
    i = 0
    total = len(HALF_LIVES) * len(PRESETS)
    for hl in HALF_LIVES:
        base_rows = build_corners_rows(conn, target_rows, league_id, corners_form_half_life_days=hl, include_trailing=include_trailing)
        rows: list[CountFeatureRow] = []
        for r in base_rows:
            own_xi = xi_by_key.get((r.fixture_id, r.team_id))
            xi_feats = (
                (own_xi.xi_continuity, own_xi.xi_delta, own_xi.xi_attenuation, own_xi.xi_usual_absent_weight, float(own_xi.xi_new_starters_count))
                if (own_xi is not None and own_xi.xi_available) else (0.5, 0.0, 0.0, 0.0, 0.0)
            )
            rows.append(CountFeatureRow(fixture_id=r.fixture_id, league_id=r.league_id, starting_at=r.starting_at,
                                         team_id=r.team_id, is_home=r.is_home, value=r.value, features=r.features + xi_feats))
        rows.sort(key=lambda r: (r.starting_at, r.fixture_id))
        feature_names = base_feature_names + XI_FEATURE_NAMES
        value_by_key = {(r.fixture_id, r.is_home): r.value for r in rows}

        for preset in PRESETS:
            i += 1
            window_results = {}
            picks_by_window = {}
            for cutoff_str, test_end_str, label in WINDOWS:
                cutoff = datetime.strptime(cutoff_str, "%Y-%m-%d")
                test_end = datetime.strptime(test_end_str, "%Y-%m-%d")
                train = [r for r in rows if r.starting_at <= cutoff]
                block = [r for r in rows if cutoff < r.starting_at <= test_end]
                if len(block) < 40 or len(train) < 200:
                    window_results[label] = None
                    continue
                model = CountModel(feature_names, CountModelConfig(lgbm_params=LGBM_PRESETS[preset]))
                model.fit(train)
                train_mu = model.predict_batch([r.features for r in train])
                alpha = estimate_alpha_method_of_moments([float(r.value) for r in train], train_mu)
                block_mu = model.predict_batch([r.features for r in block])
                mu_by_key = {(r.fixture_id, r.is_home): mu for r, mu in zip(block, block_mu)}
                fixture_ids = {r.fixture_id for r in block}
                picks = []
                for fixture_id in fixture_ids:
                    mu_h, mu_a = mu_by_key.get((fixture_id, True)), mu_by_key.get((fixture_id, False))
                    val_h, val_a = value_by_key.get((fixture_id, True)), value_by_key.get((fixture_id, False))
                    if mu_h is None or mu_a is None or val_h is None or val_a is None:
                        continue
                    actual_total = val_h + val_a
                    matrix = build_count_matrix(mu_h, alpha, mu_a, alpha, max_count=25)
                    lines = derive_count_lines_from_matrix(matrix, TOTAL_LINES, [])
                    odds_lines = load_corners_ou_odds(conn, fixture_id)
                    for line in TOTAL_LINES:
                        o = odds_lines.get(line)
                        if o is None:
                            continue
                        p_over = lines.total_over[line]
                        over_o, under_o = o.get("over"), o.get("under")
                        if over_o and over_o["n_bookmakers"] >= MIN_BOOKMAKERS:
                            ev = p_over * over_o["odds"] - 1.0
                            if ev > 0:
                                gano = actual_total > line
                                profit = (over_o["odds"] - 1.0) if gano else -1.0
                                picks.append({"linea": line, "lado": "Over", "profit": profit})
                        if under_o and under_o["n_bookmakers"] >= MIN_BOOKMAKERS:
                            ev = (1.0 - p_over) * under_o["odds"] - 1.0
                            if ev > 0:
                                gano = actual_total < line
                                profit = (under_o["odds"] - 1.0) if gano else -1.0
                                picks.append({"linea": line, "lado": "Under", "profit": profit})
                if picks:
                    n = len(picks)
                    roi = sum(p["profit"] for p in picks) / n * 100
                    window_results[label] = {"n": n, "roi": roi}
                    picks_by_window[label] = picks
                else:
                    window_results[label] = None

            print(f"[{i}/{total}] hl={hl:>5.0f} preset={preset:<5} -> "
                  + " ".join(f"{k}={v['roi']:+.2f}%(n={v['n']})" if v else f"{k}=--" for k, v in window_results.items()))
            results.append({"config": {"half_life": hl, "preset": preset}, "windows": window_results, "picks": picks_by_window})

    out_path.parent.mkdir(exist_ok=True)
    with open(out_path, "w") as f:
        json.dump(results, f, indent=2)
    print(f"\nGuardado: {out_path}")

    positive_all3 = [r for r in results if all(r["windows"].get(w[2]) for w in WINDOWS) and all(r["windows"][w[2]]["roi"] > 0 for w in WINDOWS)]
    print(f"\nConfigs con ROI pooled positivo en las 3 ventanas: {len(positive_all3)}")
    for r in positive_all3:
        print(f"  {r['config']}")


if __name__ == "__main__":
    main()
