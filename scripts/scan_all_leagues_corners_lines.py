"""Escaneo sistematico (2026-10-28): aplica la tecnica de busqueda de
linea que encontro Uruguay/770, China/989 y Noruega/444 a las 10 ligas
restantes que tienen un lado de Corners activo (no excluido por
completo) y nunca se les hizo esta desagregacion -- reusando baseline ya
cacheado, cero backtests nuevos.

Uso:
    python scripts/scan_all_leagues_corners_lines.py
"""

import json
from itertools import combinations
from pathlib import Path

LEAGUES = {
    "ligue1_301": ("Under", "ligue1"),
    "seriea_384": ("Under", "seriea"),
    "laliga2_567": ("Under", "laliga2"),
    "argentina_636": ("Over", "argentina"),
    "serieb_651": ("Under", "serieb"),
    "betplay_672": ("Under", "betplay"),
    "ligamx_743": ("Under", "ligamx"),
    "peru_764": ("Under", "peru"),
    "j1league_968": ("Under", "j1league"),
    "kleague1_1034": ("Under", "kleague1"),
}
MIN_N = 30


def load_picks(prefix, label):
    files = {
        "W0": f"picks_log/backtest_historico_{prefix}_baseline_w0_2019-10-24.json",
        "W1": f"picks_log/backtest_historico_{prefix}_baseline_w1_2021-10-24.json",
        "W2": f"picks_log/backtest_historico_{prefix}_baseline_w2_2023-10-24.json",
    }
    data = json.loads(Path(files[label]).read_text(encoding="utf-8"))
    return [p for p in data["picks"] if p["market"] == "Corners Over/Under"]


def roi(picks):
    if not picks:
        return None, 0
    n = len(picks)
    return sum(p["profit"] for p in picks) / n * 100, n


def main():
    for name, (side, prefix) in LEAGUES.items():
        picks_by_window = {w: load_picks(prefix, w) for w in ("W0", "W1", "W2")}
        lines = sorted({p["linea"] for w in picks_by_window for p in picks_by_window[w]})
        found = []
        for k in range(1, min(5, len(lines)) + 1):
            for combo in combinations(lines, k):
                ok = True
                rois = []
                for w in ("W0", "W1", "W2"):
                    sub = [p for p in picks_by_window[w] if p["linea"] in combo and p["seleccion"].startswith(side)]
                    r, n = roi(sub)
                    if r is None or n < MIN_N or r <= 0:
                        ok = False
                        break
                    rois.append((w, n, r))
                if ok:
                    found.append((combo, rois))
        print(f"\n=== {name} (lado activo: {side}) ===")
        if found:
            # ordenar por numero de lineas (preferir mas simple) y luego por roi minimo
            found.sort(key=lambda x: (len(x[0]), -min(r for _, _, r in x[1])))
            for combo, rois in found[:5]:
                print(f"  lineas={combo}: " + "  ".join(f"{w} n={n} roi={r:+.2f}%" for w, n, r in rois))
            if len(found) > 5:
                print(f"  ... y {len(found)-5} combinaciones mas")
        else:
            print("  Ninguna combinacion sobrevive las 3 ventanas sin excepcion.")


if __name__ == "__main__":
    main()
