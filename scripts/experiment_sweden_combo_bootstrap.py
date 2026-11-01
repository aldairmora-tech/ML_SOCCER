"""Bootstrap de los candidatos de experiment_sweden_corners_combo_search_v2.py."""

import json
import random
from pathlib import Path

CANDIDATES = [
    ("generic", 90, "Over", 9.5),
    ("generic", 90, "Over", 13.5),
    ("generic", 180, "Over", 12.5),
    ("possession", 60, "Over", 11.5),
    ("possession", 60, "Over", 12.5),
    ("possession", 180, "Over", 11.5),
    ("passes", 60, "Over", 9.5),
    ("passes", 180, "Over", 12.5),
    ("passes", 180, "Over", 13.5),
]
WINDOWS = ["W0", "W1", "W2"]
N_BOOT = 10000


def load_picks(feat, hl, label):
    path = Path("picks_log") / f"backtest_historico_sweden_corners_{feat}_hl{hl}_{label}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    return [p for p in data["picks"] if p["market"] == "Corners Over/Under"]


def main():
    random.seed(42)
    for feat, hl, side, line in CANDIDATES:
        profits = []
        for w in WINDOWS:
            picks = load_picks(feat, hl, w)
            profits.extend(p["profit"] for p in picks if p["linea"] == line and p["seleccion"].startswith(side))
        n = len(profits)
        mean_roi = sum(profits) / n * 100
        boot_means = []
        for _ in range(N_BOOT):
            sample = [random.choice(profits) for _ in range(n)]
            boot_means.append(sum(sample) / n * 100)
        boot_means.sort()
        lo = boot_means[int(0.025 * N_BOOT)]
        hi = boot_means[int(0.975 * N_BOOT)]
        print(f"{feat} hl={hl} {side} {line}: n={n} roi={mean_roi:+.2f}%  bootstrap 95% CI=[{lo:+.2f}%, {hi:+.2f}%]  {'CRUZA CERO' if lo <= 0 <= hi else 'NO cruza cero'}")


if __name__ == "__main__":
    main()
