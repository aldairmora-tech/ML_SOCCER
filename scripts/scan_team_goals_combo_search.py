"""Busqueda de linea sobre Home/Away Team Goals O/U, liga por liga de
forma INDEPENDIENTE (regla del usuario: nada de mezcla entre ligas).

Uso:
    python scripts/scan_team_goals_combo_search.py
"""

import json
from itertools import combinations
from pathlib import Path

from scripts.predict_per_league import LEAGUE_REGISTRY

LEAGUE_IDS = sorted(lid for lid in LEAGUE_REGISTRY if lid != 292)
WINDOWS = ["W0", "W1", "W2"]
MIN_N = 30


def load_picks(market, league_id, label):
    path = Path("picks_log") / f"backtest_historico_{market}_{league_id}_{label}.json"
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    return data["picks"]


def roi(picks):
    if not picks:
        return None, 0
    n = len(picks)
    return sum(p["profit"] for p in picks) / n * 100, n


def scan_market(market):
    print(f"\n########## {market} ##########")
    for league_id in LEAGUE_IDS:
        picks_by_window = {w: load_picks(market, league_id, w) for w in WINDOWS}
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


def main():
    scan_market("teamgoalshome")
    scan_market("teamgoalsaway")


if __name__ == "__main__":
    main()
