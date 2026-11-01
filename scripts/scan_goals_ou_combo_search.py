"""Busqueda de linea sobre los picks de Goals O/U guardados por
scan_goals_ou_all_leagues.py -- MISMA liga, MISMAS 3 ventanas, por cada
una de las 27 ligas de forma COMPLETAMENTE INDEPENDIENTE (regla del
usuario, 2026-10-28: nada de mezcla entre ligas). Se imprime un bloque
por liga; ninguna metrica se agrega entre ligas.

Uso:
    python scripts/scan_goals_ou_combo_search.py
"""

import json
from itertools import combinations
from pathlib import Path

from scripts.predict_per_league import LEAGUE_REGISTRY

LEAGUE_IDS = sorted(lid for lid in LEAGUE_REGISTRY if lid != 292)
WINDOWS = ["W0", "W1", "W2"]
MIN_N = 30


def load_picks(league_id, label):
    path = Path("picks_log") / f"backtest_historico_goalsou_{league_id}_{label}.json"
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    return data["picks"]


def roi(picks):
    if not picks:
        return None, 0
    n = len(picks)
    return sum(p["profit"] for p in picks) / n * 100, n


def main():
    for league_id in LEAGUE_IDS:
        # Esta liga se analiza sola: sus propios picks, sus propias
        # ventanas, su propio resultado -- nunca combinado con otra liga.
        picks_by_window = {w: load_picks(league_id, w) for w in WINDOWS}
        if not any(picks_by_window.values()):
            continue
        lines = sorted({p["linea"] for w in WINDOWS for p in picks_by_window[w]})
        found = []
        for side in ("Over", "Under"):
            for k in range(1, min(4, len(lines)) + 1):
                for combo in combinations(lines, k):
                    ok = True
                    rois = []
                    for w in WINDOWS:
                        sub = [p for p in picks_by_window[w] if p["linea"] in combo and p["lado"] == side]
                        r, n = roi(sub)
                        if r is None or n < MIN_N or r <= 0:
                            ok = False
                            break
                        rois.append((w, n, r))
                    if ok:
                        found.append((side, combo, rois))
        if found:
            found.sort(key=lambda x: (len(x[1]), -min(r for _, _, r in x[2])))
            print(f"\n=== liga {league_id}: {len(found)} combinacion(es) positivas en las 3 ventanas sin excepcion ===")
            for side, combo, rois in found[:5]:
                print(f"  {side} lineas={combo}: " + "  ".join(f"{w} n={n} roi={r:+.2f}%" for w, n, r in rois))
        # Si no hay nada, no se imprime nada para esta liga (silencio = sin hallazgo).


if __name__ == "__main__":
    main()
