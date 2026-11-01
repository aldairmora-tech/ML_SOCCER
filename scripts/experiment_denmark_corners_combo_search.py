"""Experimento 2026-10-27: Dinamarca/271 ya tiene Corners-Under activo
(near-breakeven en las 3 ventanas: -4.80%/-4.06%/-0.65%) pero nunca se le
hizo busqueda de linea (estilo Uruguay/770). Reusa los picks baseline ya
cacheados en picks_log/backtest_historico_superliga_baseline_w*.json -- no
hace falta re-correr el backtest.

Uso:
    python scripts/experiment_denmark_corners_combo_search.py
"""

import json
from itertools import combinations
from pathlib import Path

WINDOWS = {
    "W0": "picks_log/backtest_historico_superliga_baseline_w0_2019-10-24.json",
    "W1": "picks_log/backtest_historico_superliga_baseline_w1_2021-10-24.json",
    "W2": "picks_log/backtest_historico_superliga_baseline_w2_2023-10-24.json",
}
MIN_N = 30


def load_picks(label):
    data = json.loads(Path(WINDOWS[label]).read_text(encoding="utf-8"))
    return [p for p in data["picks"] if p["market"] == "Corners Over/Under"]


def roi(picks):
    if not picks:
        return None, 0
    n = len(picks)
    return sum(p["profit"] for p in picks) / n * 100, n


def main():
    picks_by_window = {w: load_picks(w) for w in WINDOWS}
    lines = sorted({p["linea"] for w in WINDOWS for p in picks_by_window[w]})
    print(f"Lineas disponibles: {lines}\n")

    print("=== Por linea individual, lado Under ===")
    for line in lines:
        rois = []
        for w in WINDOWS:
            sub = [p for p in picks_by_window[w] if p["linea"] == line and p["seleccion"].startswith("Under")]
            r, n = roi(sub)
            rois.append((w, n, r))
        tag = "  OK TODAS POSITIVAS" if all(n >= MIN_N and r is not None and r > 0 for _, n, r in rois) else ""
        print(f"  linea={line}: " + "  ".join(f"{w} n={n} roi={r:+.2f}%" if r is not None else f"{w} n=0" for w, n, r in rois) + tag)

    print("\n=== Combos de hasta 5 lineas (Under), buscando positivo en las 3 ventanas sin excepcion ===")
    found = []
    for k in range(1, min(5, len(lines)) + 1):
        for combo in combinations(lines, k):
            ok = True
            rois = []
            for w in WINDOWS:
                sub = [p for p in picks_by_window[w] if p["linea"] in combo and p["seleccion"].startswith("Under")]
                r, n = roi(sub)
                if r is None or n < MIN_N or r <= 0:
                    ok = False
                    break
                rois.append((w, n, r))
            if ok:
                found.append((combo, rois))
    if found:
        for combo, rois in found:
            print(f"  lineas={combo}: " + "  ".join(f"{w} n={n} roi={r:+.2f}%" for w, n, r in rois))
    else:
        print("  Ninguna combinacion sobrevive las 3 ventanas sin excepcion.")


if __name__ == "__main__":
    main()
