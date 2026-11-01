"""Bootstrap de los candidatos de experiment_norway_corners_combo_search.py."""

import json
import random
from pathlib import Path

WINDOWS = {
    "W0": "picks_log/backtest_historico_eliteserien_baseline_w0_2019-10-24.json",
    "W1": "picks_log/backtest_historico_eliteserien_baseline_w1_2021-10-24.json",
    "W2": "picks_log/backtest_historico_eliteserien_baseline_w2_2023-10-24.json",
}
CANDIDATES = [
    ("Under", (7.5,)),
    ("Under", (6.5, 7.5)),
    ("Under", (7.5, 8.5)),
    ("Under", (6.5, 7.5, 8.5)),
]
N_BOOT = 10000


def load_picks(label):
    data = json.loads(Path(WINDOWS[label]).read_text(encoding="utf-8"))
    return [p for p in data["picks"] if p["market"] == "Corners Over/Under"]


def main():
    random.seed(42)
    picks_by_window = {w: load_picks(w) for w in WINDOWS}
    for side, lines in CANDIDATES:
        profits = []
        for w in WINDOWS:
            profits.extend(p["profit"] for p in picks_by_window[w] if p["linea"] in lines and p["seleccion"].startswith(side))
        n = len(profits)
        mean_roi = sum(profits) / n * 100
        boot_means = []
        for _ in range(N_BOOT):
            sample = [random.choice(profits) for _ in range(n)]
            boot_means.append(sum(sample) / n * 100)
        boot_means.sort()
        lo = boot_means[int(0.025 * N_BOOT)]
        hi = boot_means[int(0.975 * N_BOOT)]
        print(f"{side} {lines}: n={n} roi={mean_roi:+.2f}%  bootstrap 95% CI=[{lo:+.2f}%, {hi:+.2f}%]  {'CRUZA CERO' if lo <= 0 <= hi else 'NO cruza cero'}")


if __name__ == "__main__":
    main()
