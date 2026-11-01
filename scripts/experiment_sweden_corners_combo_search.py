"""Allsvenskan/573: "Over" en Corners nunca se desagrego por linea (el
pooled se invierte entre ventanas: +1.86%/+14.22%/-12.55%), solo se hizo
la desagregacion de "Under" (que confirmo exclusion de lado completo).
Busca si alguna linea de Over es consistente, estilo Uruguay/Noruega.
Reusa el baseline cacheado.

Uso:
    python scripts/experiment_sweden_corners_combo_search.py
"""

import json
from itertools import combinations
from pathlib import Path

WINDOWS = {
    "W0": "picks_log/backtest_historico_allsvenskan_baseline_w0_2019-10-24.json",
    "W1": "picks_log/backtest_historico_allsvenskan_baseline_w1_2021-10-24.json",
    "W2": "picks_log/backtest_historico_allsvenskan_baseline_w2_2023-10-24.json",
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

    for side in ("Over", "Under"):
        print(f"=== Por linea individual, lado {side} ===")
        for line in lines:
            rois = []
            for w in WINDOWS:
                sub = [p for p in picks_by_window[w] if p["linea"] == line and p["seleccion"].startswith(side)]
                r, n = roi(sub)
                rois.append((w, n, r))
            print(f"  linea={line}: " + "  ".join(f"{w} n={n} roi={r:+.2f}%" if r is not None else f"{w} n=0" for w, n, r in rois))
        print()

    for side in ("Over", "Under"):
        print(f"=== Combos de hasta 5 lineas ({side}), positivo en las 3 ventanas sin excepcion ===")
        found = []
        for k in range(1, min(5, len(lines)) + 1):
            for combo in combinations(lines, k):
                ok = True
                rois = []
                for w in WINDOWS:
                    sub = [p for p in picks_by_window[w] if p["linea"] in combo and p["seleccion"].startswith(side)]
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
        print()


if __name__ == "__main__":
    main()
