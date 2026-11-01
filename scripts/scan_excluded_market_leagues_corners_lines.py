"""Escaneo sistematico (2026-10-28), ultimo tier: las 9 ligas donde
Corners esta excluido POR COMPLETO (ambos lados) -- 9, 72, 82, 208, 462,
600, 648, 779 (Chile/663 ya se confirmo seca con esta misma tecnica en
la ronda de "desiertos"). Busca si alguna linea especifica sobrevive
dentro de un lado aunque el lado completo no sea servible.

Uso:
    python scripts/scan_excluded_market_leagues_corners_lines.py
"""

import json
from itertools import combinations
from pathlib import Path

LEAGUES = {
    "championship_9": "championship",
    "eredivisie_72": "eredivisie",
    "bundesliga_82": "bundesliga",
    "proleague_208": "proleague",
    "ligaportugal_462": "ligaportugal",
    "superlig_600": "superlig",
    "brazil_648": "brazil",
    "mls_779": "mls",
}
MIN_N = 30


def load_picks(prefix, label):
    files = {
        "W0": f"picks_log/backtest_historico_{prefix}_baseline_w0_2019-10-24.json",
        "W1": f"picks_log/backtest_historico_{prefix}_baseline_w1_2021-10-24.json",
        "W2": f"picks_log/backtest_historico_{prefix}_baseline_w2_2023-10-24.json",
    }
    path = Path(files[label])
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    return [p for p in data["picks"] if p["market"] == "Corners Over/Under"]


def roi(picks):
    if not picks:
        return None, 0
    n = len(picks)
    return sum(p["profit"] for p in picks) / n * 100, n


def main():
    for name, prefix in LEAGUES.items():
        picks_by_window = {w: load_picks(prefix, w) for w in ("W0", "W1", "W2")}
        lines = sorted({p["linea"] for w in picks_by_window for p in picks_by_window[w]})
        print(f"\n=== {name} ===")
        for side in ("Over", "Under"):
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
