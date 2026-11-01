"""Escaneo sistematico (2026-10-28), continuacion: las 3 ligas SIN
ningun override de Corners (ambos lados activos) -- Premier/8, La
Liga/564, Saudi/944. Premier y Saudi solo tienen 2 ventanas utilizables
en cache (W0 de Saudi tiene n=12, descartada por la regla de oro; W0 de
Premier nunca se cacheo porque no hay cuota 1X2 confiable ahi tampoco,
pero si hay Corners -- se usa igual si existe el archivo). La Liga solo
tiene "purebaseline" para W1/W2.

Uso:
    python scripts/scan_no_override_leagues_corners_lines.py
"""

import json
from itertools import combinations
from pathlib import Path

LEAGUES = {
    "premier_8": {
        "W1": "picks_log/backtest_historico_premier_baseline_w1_2021-10-24.json",
        "W2": "picks_log/backtest_historico_premier_baseline_w2_2023-10-24.json",
    },
    "laliga_564": {
        "W1": "picks_log/backtest_historico_laliga_purebaseline_w1_2021-10-24.json",
        "W2": "picks_log/backtest_historico_laliga_purebaseline_w2_2023-10-24.json",
    },
    "saudi_944": {
        "W1": "picks_log/backtest_historico_saudi_baseline_w1_2021-10-24.json",
        "W2": "picks_log/backtest_historico_saudi_baseline_w2_2023-10-24.json",
    },
}
MIN_N = 30


def load_picks(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return [p for p in data["picks"] if p["market"] == "Corners Over/Under"]


def roi(picks):
    if not picks:
        return None, 0
    n = len(picks)
    return sum(p["profit"] for p in picks) / n * 100, n


def main():
    for name, files in LEAGUES.items():
        picks_by_window = {w: load_picks(p) for w, p in files.items()}
        lines = sorted({p["linea"] for w in picks_by_window for p in picks_by_window[w]})
        print(f"\n=== {name} (ventanas: {list(files.keys())}) ===")
        for side in ("Over", "Under"):
            found = []
            for k in range(1, min(5, len(lines)) + 1):
                for combo in combinations(lines, k):
                    ok = True
                    rois = []
                    for w in files:
                        sub = [p for p in picks_by_window[w] if p["linea"] in combo and p["seleccion"].startswith(side)]
                        r, n = roi(sub)
                        if r is None or n < MIN_N or r <= 0:
                            ok = False
                            break
                        rois.append((w, n, r))
                    if ok:
                        found.append((combo, rois))
            if found:
                found.sort(key=lambda x: (len(x[0]), -min(r for _, _, r in x[1])))
                print(f"  {side}:")
                for combo, rois in found[:5]:
                    print(f"    lineas={combo}: " + "  ".join(f"{w} n={n} roi={r:+.2f}%" for w, n, r in rois))
                if len(found) > 5:
                    print(f"    ... y {len(found)-5} combinaciones mas")
            else:
                print(f"  {side}: ninguna combinacion sobrevive sin excepcion.")


if __name__ == "__main__":
    main()
