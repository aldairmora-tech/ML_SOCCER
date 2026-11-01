"""Busca, dentro de cada config del barrido (picks_log/sweep_iceland_goals_lgbm.json),
si alguna linea/lado individual (no el pool) es positiva en las 3 ventanas
sin excepcion -- misma tecnica que rescato a Uruguay/China/Norway/SerieB.
"""
import json
from collections import defaultdict
from pathlib import Path

PATH = Path(__file__).resolve().parents[1] / "picks_log" / "sweep_iceland_goals_lgbm.json"
MIN_N = 15

data = json.load(open(PATH))

candidates = []
for run in data:
    cfg = run["config"]
    picks_by_window = run["picks"]
    if len(picks_by_window) < 3:
        continue
    by_line_side = defaultdict(dict)
    for window, picks in picks_by_window.items():
        agg = defaultdict(lambda: [0, 0.0])
        for p in picks:
            key = (p["linea"], p["lado"])
            agg[key][0] += 1
            agg[key][1] += p["profit"]
        for key, (n, profit) in agg.items():
            by_line_side[key][window] = (n, profit)

    for key, windows in by_line_side.items():
        if len(windows) < 3:
            continue
        rois = []
        ns = []
        ok = True
        for w, (n, profit) in windows.items():
            if n < MIN_N:
                ok = False
                break
            rois.append(profit / n * 100)
            ns.append(n)
        if not ok:
            continue
        if all(r > 0 for r in rois):
            total_n = sum(ns)
            total_profit = sum(windows[w][1] for w in windows)
            candidates.append({
                "config": cfg, "linea": key[0], "lado": key[1],
                "rois": {w: round(windows[w][1] / windows[w][0] * 100, 2) for w in windows},
                "ns": {w: windows[w][0] for w in windows},
                "pooled_n": total_n, "pooled_roi": round(total_profit / total_n * 100, 2),
            })

print(f"Candidatos (linea/lado positivo en las 3 ventanas, n>={MIN_N} cada una): {len(candidates)}")
candidates.sort(key=lambda c: -c["pooled_n"])
for c in candidates[:40]:
    print(f"  hl={c['config']['half_life']:>5} preset={c['config']['preset']:<5} extra={str(c['config']['extra']):<10} "
          f"linea={c['linea']} lado={c['lado']:<6} pooled_n={c['pooled_n']:>4} pooled_roi={c['pooled_roi']:>+6.2f}%  rois={c['rois']}")
