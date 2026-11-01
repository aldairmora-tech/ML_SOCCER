"""Combo search sobre los picks crudos de
experiment_denmark_corners_halflife_and_features.py (generic/possession/
passes x 8 half-lives x 3 ventanas) para Dinamarca/271 -- mismo patron de
busqueda de linea que encontro Uruguay/770 y China/989.

Uso:
    python scripts/experiment_denmark_corners_combo_search_v2.py
"""

import json
from pathlib import Path

FEATURES = ["generic", "possession", "passes"]
HALF_LIVES = [20, 30, 45, 60, 90, 120, 180, 250]
WINDOWS = ["W0", "W1", "W2"]
MIN_N = 30


def load_picks(feat, hl, label):
    path = Path("picks_log") / f"backtest_historico_denmark_corners_{feat}_hl{hl}_{label}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    return [p for p in data["picks"] if p["market"] == "Corners Over/Under"]


def roi(picks):
    if not picks:
        return None, 0
    n = len(picks)
    return sum(p["profit"] for p in picks) / n * 100, n


def main():
    found_any = False
    for feat in FEATURES:
        for hl in HALF_LIVES:
            picks_by_window = {w: load_picks(feat, hl, w) for w in WINDOWS}
            lines = sorted({p["linea"] for w in WINDOWS for p in picks_by_window[w]})
            for side in ("Over", "Under"):
                for line in lines:
                    rois = []
                    ok = True
                    for w in WINDOWS:
                        sub = [p for p in picks_by_window[w] if p["linea"] == line and p["seleccion"].startswith(side)]
                        r, n = roi(sub)
                        if r is None or n < MIN_N or r <= 0:
                            ok = False
                            break
                        rois.append((w, n, r))
                    if ok:
                        found_any = True
                        print(f"{feat} hl={hl} {side} linea={line}: " + "  ".join(f"{w} n={n} roi={r:+.2f}%" for w, n, r in rois))
    if not found_any:
        print("Ninguna combinacion feature/half-life/lado/linea es positiva en las 3 ventanas sin excepcion (min_n=30).")


if __name__ == "__main__":
    main()
