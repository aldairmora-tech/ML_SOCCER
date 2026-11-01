"""Barrido round-2 para Goals O/U en Besta deild/Iceland (345) sobre el
modelo LightGBM-NB2 (scripts/experiment_goals_lgbm_nb.py): half-life x
preset LightGBM (regularizacion) x feature extra (SOT, posesion, ninguna),
evaluado en las 3 ventanas disjuntas de siempre. Guarda TODOS los runs en
JSON para poder hacer combo-search de lineas despues sin recomputar.

Uso:
    python scripts/sweep_iceland_goals_lgbm.py
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import duckdb

from scripts.experiment_goals_lgbm_nb import BASE_FEATURE_NAMES, LGBM_PRESETS, REPO_ROOT_DB, WINDOWS, load_rows, run_window

LEAGUE_ID = 345
MIN_SEASON = "2011"
HALF_LIVES = [20.0, 30.0, 45.0, 60.0, 90.0, 120.0, 180.0, 250.0]
PRESETS = list(LGBM_PRESETS)
EXTRA_FEATURES = [None, "sot", "possession"]

OUT_PATH = Path(__file__).resolve().parents[1] / "picks_log" / "sweep_iceland_goals_lgbm.json"


def main() -> None:
    conn = duckdb.connect(REPO_ROOT_DB, read_only=True)
    all_results = []
    total_configs = len(HALF_LIVES) * len(PRESETS) * len(EXTRA_FEATURES)
    i = 0
    for extra in EXTRA_FEATURES:
        feature_names = BASE_FEATURE_NAMES + (("extra_for", "extra_against") if extra else ())
        for hl in HALF_LIVES:
            rows = load_rows(conn, LEAGUE_ID, MIN_SEASON, [], hl, extra, feature_names)
            for preset in PRESETS:
                i += 1
                window_results = {}
                all_picks = {}
                for cutoff_str, test_end_str, label in WINDOWS:
                    cutoff = datetime.strptime(cutoff_str, "%Y-%m-%d")
                    test_end = datetime.strptime(test_end_str, "%Y-%m-%d")
                    picks = run_window(conn, LEAGUE_ID, rows, cutoff, test_end, label, feature_names, preset, quiet=True)
                    if picks:
                        n = len(picks)
                        roi = sum(p["profit"] for p in picks) / n * 100
                        window_results[label] = {"n": n, "roi": roi}
                        all_picks[label] = picks
                    else:
                        window_results[label] = None
                rois = [v["roi"] for v in window_results.values() if v]
                all_same_sign = len(rois) == 3 and (all(r > 0 for r in rois) or all(r < 0 for r in rois))
                config = {"half_life": hl, "preset": preset, "extra": extra}
                print(f"[{i}/{total_configs}] hl={hl:>5.0f} preset={preset:<5} extra={str(extra):<10} -> "
                      + " ".join(f"{k}={v['roi']:+.2f}%(n={v['n']})" if v else f"{k}=--" for k, v in window_results.items())
                      + ("  <-- MISMO SIGNO LAS 3" if all_same_sign and rois and rois[0] > 0 else ""))
                all_results.append({"config": config, "windows": window_results, "picks": all_picks})

    OUT_PATH.parent.mkdir(exist_ok=True)
    with open(OUT_PATH, "w") as f:
        json.dump(all_results, f, indent=2)
    print(f"\nGuardado: {OUT_PATH}")

    positive_all3 = [r for r in all_results if all(r["windows"].get(w[2]) for w in WINDOWS) and all(r["windows"][w[2]]["roi"] > 0 for w in WINDOWS)]
    print(f"\nConfigs con ROI positivo en las 3 ventanas (pooled, sin desagregar por linea): {len(positive_all3)}")
    for r in positive_all3:
        print(f"  {r['config']}")


if __name__ == "__main__":
    main()
