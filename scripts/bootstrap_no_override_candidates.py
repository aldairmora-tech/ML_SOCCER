import json
import random
from pathlib import Path

LEAGUES = {
    "premier_8": {
        "W1": "picks_log/backtest_historico_premier_baseline_w1_2021-10-24.json",
        "W2": "picks_log/backtest_historico_premier_baseline_w2_2023-10-24.json",
    },
    "saudi_944": {
        "W1": "picks_log/backtest_historico_saudi_baseline_w1_2021-10-24.json",
        "W2": "picks_log/backtest_historico_saudi_baseline_w2_2023-10-24.json",
    },
}
CANDIDATES = [
    ("premier_8", "Under", (7.5,)),
    ("premier_8", "Under", (7.5, 8.5)),
    ("saudi_944", "Over", (9.5,)),
    ("saudi_944", "Over", (8.5,)),
    ("saudi_944", "Over", (9.5, 12.5)),
    ("saudi_944", "Under", (12.5,)),
]
N_BOOT = 10000


def load_picks(name, label):
    data = json.loads(Path(LEAGUES[name][label]).read_text(encoding="utf-8"))
    return [p for p in data["picks"] if p["market"] == "Corners Over/Under"]


def main():
    random.seed(42)
    for name, side, lines in CANDIDATES:
        profits = []
        for w in LEAGUES[name]:
            picks = load_picks(name, w)
            profits.extend(p["profit"] for p in picks if p["linea"] in lines and p["seleccion"].startswith(side))
        n = len(profits)
        mean_roi = sum(profits) / n * 100
        boot_means = []
        for _ in range(N_BOOT):
            sample = [random.choice(profits) for _ in range(n)]
            boot_means.append(sum(sample) / n * 100)
        boot_means.sort()
        lo = boot_means[int(0.025 * N_BOOT)]
        hi = boot_means[int(0.975 * N_BOOT)]
        print(f"{name} {side} {lines}: n={n} roi={mean_roi:+.2f}%  bootstrap 95% CI=[{lo:+.2f}%, {hi:+.2f}%]  {'CRUZA CERO' if lo <= 0 <= hi else 'NO cruza cero'}")


if __name__ == "__main__":
    main()
