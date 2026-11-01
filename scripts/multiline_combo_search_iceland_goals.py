"""Busqueda EXHAUSTIVA de combinaciones de lineas (no solo una linea sola)
para Goals O/U en Besta deild/Iceland (345), sobre TODOS los picks ya
guardados de este proyecto (barridos LightGBM-NB2, XI/lineup, ensambles
2-via y 3-via) -- no recalcula modelos, solo reagrupa los picks ya
generados. Para cada config y cada lado (Over/Under), prueba cada
subconjunto no vacio de las lineas disponibles (0.5..5.5, hasta 2^6-1=63
por lado) y reporta los que dan ROI positivo en las 3 ventanas sin
excepcion, con bootstrap sobre los que pasan el filtro.

Uso:
    python scripts/multiline_combo_search_iceland_goals.py
"""
from __future__ import annotations

import json
import random
from collections import defaultdict
from itertools import combinations
from pathlib import Path

PICKS_LOG = Path(__file__).resolve().parents[1] / "picks_log"
MIN_N_PER_WINDOW = 15
MIN_LINES = 1
MAX_LINES = 4  # subconjuntos de hasta 4 lineas (2.5+3.5+4.5+5.5, etc.)


def load_all_configs():
    """Devuelve lista de (fuente, config_label, picks_by_window) -- picks_by_window:
    {window_label: [{'linea', 'lado', 'profit'}, ...]}"""
    out = []

    p = PICKS_LOG / "sweep_iceland_goals_lgbm.json"
    if p.exists():
        for run in json.load(open(p)):
            out.append(("lgbm_sweep", str(run["config"]), run["picks"]))

    p = PICKS_LOG / "sweep_iceland_goals_xi.json"
    if p.exists():
        for run in json.load(open(p)):
            out.append(("xi_sweep", str(run["config"]), run["picks"]))

    p = PICKS_LOG / "ensemble_goals_345.json"
    if p.exists():
        data = json.load(open(p))
        windows = list(data.keys())
        for w in data[windows[0]].keys():
            out.append(("ensemble2", f"w_lgbm={w}", {win: data[win][w] for win in windows}))

    p = PICKS_LOG / "ensemble3_goals_345.json"
    if p.exists():
        data = json.load(open(p))
        windows = list(data.keys())
        for wk in data[windows[0]].keys():
            out.append(("ensemble3", f"weights={wk}", {win: data[win].get(wk, []) for win in windows}))

    return out


def main():
    configs = load_all_configs()
    print(f"Configs cargadas: {len(configs)}")

    all_lines = sorted({p["linea"] for _, _, picks_by_window in configs for picks in picks_by_window.values() for p in picks})
    print(f"Lineas disponibles: {all_lines}")

    survivors = []
    for source, label, picks_by_window in configs:
        windows = list(picks_by_window.keys())
        if len(windows) < 3:
            continue
        for lado in ("Over", "Under"):
            per_window_by_line: dict = {}
            for win in windows:
                agg = defaultdict(lambda: [0, 0.0])
                for p in picks_by_window[win]:
                    if p["lado"] != lado:
                        continue
                    agg[p["linea"]][0] += 1
                    agg[p["linea"]][1] += p["profit"]
                per_window_by_line[win] = agg
            lines_here = sorted({ln for win in windows for ln in per_window_by_line[win].keys()})
            if not lines_here:
                continue
            for size in range(MIN_LINES, min(MAX_LINES, len(lines_here)) + 1):
                for combo in combinations(lines_here, size):
                    rois = []
                    ns = []
                    ok = True
                    for win in windows:
                        n = sum(per_window_by_line[win][ln][0] for ln in combo if ln in per_window_by_line[win])
                        profit = sum(per_window_by_line[win][ln][1] for ln in combo if ln in per_window_by_line[win])
                        if n < MIN_N_PER_WINDOW:
                            ok = False
                            break
                        rois.append(profit / n * 100)
                        ns.append(n)
                    if not ok:
                        continue
                    if all(r > 0 for r in rois):
                        survivors.append({
                            "source": source, "config": label, "lado": lado, "lineas": combo,
                            "rois": [round(r, 2) for r in rois], "ns": ns, "pooled_n": sum(ns),
                        })

    print(f"\nSobrevivientes (positivo en las 3 ventanas, n>={MIN_N_PER_WINDOW}/ventana): {len(survivors)}")
    survivors.sort(key=lambda s: -s["pooled_n"])
    for s in survivors[:50]:
        print(f"  [{s['source']:<12}] {s['config']:<40} lado={s['lado']:<6} lineas={s['lineas']} pooled_n={s['pooled_n']:>4} rois={s['rois']}")

    if not survivors:
        return

    print("\n--- Bootstrap de los top 15 por pooled_n ---")
    random.seed(42)
    configs_by_key = {(s["source"], s["config"]): dict(zip(["x"], ["x"])) for s in survivors}
    # Necesitamos los picks crudos de nuevo para bootstrap; reconstruimos buscando en configs
    config_lookup = {(source, label): picks_by_window for source, label, picks_by_window in configs}
    for s in sorted(survivors, key=lambda s: -s["pooled_n"])[:15]:
        picks_by_window = config_lookup[(s["source"], s["config"])]
        profits = []
        for win, picks in picks_by_window.items():
            for p in picks:
                if p["lado"] == s["lado"] and p["linea"] in s["lineas"]:
                    profits.append(p["profit"])
        n = len(profits)
        roi = sum(profits) / n * 100
        boot = []
        for _ in range(10000):
            sample = [random.choice(profits) for _ in range(n)]
            boot.append(sum(sample) / n * 100)
        boot.sort()
        lo, hi = boot[250], boot[9750]
        verdict = "PASA (no cruza 0)" if (lo > 0 or hi < 0) else "falla (cruza 0)"
        print(f"  [{s['source']:<12}] {s['config']:<40} lado={s['lado']:<6} lineas={s['lineas']} n={n} roi={roi:+.2f}%  CI95=[{lo:+.2f}%,{hi:+.2f}%]  {verdict}")


if __name__ == "__main__":
    main()
