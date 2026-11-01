import json
import random
from pathlib import Path

CANDIDATES = [
    ("serieb", "Under", (12.5,)),
    ("serieb", "Under", (12.5, 13.5)),
    ("serieb", "Under", (6.5, 12.5)),
    ("serieb", "Under", (11.5, 12.5, 13.5)),
    ("peru", "Under", (7.5, 10.5)),
    ("peru", "Under", (7.5, 9.5)),
    ("peru", "Under", (7.5, 9.5, 10.5)),
]
WINDOWS = ["W0", "W1", "W2"]
N_BOOT = 10000


def load_picks(prefix, label):
    files = {
        "W0": f"picks_log/backtest_historico_{prefix}_baseline_w0_2019-10-24.json",
        "W1": f"picks_log/backtest_historico_{prefix}_baseline_w1_2021-10-24.json",
        "W2": f"picks_log/backtest_historico_{prefix}_baseline_w2_2023-10-24.json",
    }
    data = json.loads(Path(files[label]).read_text(encoding="utf-8"))
    return [p for p in data["picks"] if p["market"] == "Corners Over/Under"]


def main():
    random.seed(42)
    for prefix, side, lines in CANDIDATES:
        profits = []
        for w in WINDOWS:
            picks = load_picks(prefix, w)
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
        print(f"{prefix} {side} {lines}: n={n} roi={mean_roi:+.2f}%  bootstrap 95% CI=[{lo:+.2f}%, {hi:+.2f}%]  {'CRUZA CERO' if lo <= 0 <= hi else 'NO cruza cero'}")


if __name__ == "__main__":
    main()
