"""Ranking 2026-10-30: ¿en que liga/mercado el modelo sabe algo que el
mercado no?

Generaliza scripts/experiment_market_blend.py a cualquier liga, leyendo los
volcados sin leakage backtest_historico_calib_all_w{1,2,3}_*.json (todas
las combinaciones, --min-ev -1), repartidos en temporadas anuales. Por liga
y mercado:
  - gap: log-loss modelo - mercado sin margen (>0 = el modelo predice peor);
  - b: peso del modelo en p ∝ mercado^a * modelo^b, ajustado walk-forward
    (solo temporadas anteriores). b <= 0 => el modelo no aporta;
  - gain: log-loss mezcla - mercado fuera de muestra (<0 = la mezcla mejora
    al mercado);
  - ROI de apostar EV>0 con la probabilidad mezclada (cuota promedio).

Uso:
    python -m scripts.rank_leagues_model_vs_market --league-ids 770,764,663
"""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

import duckdb
import numpy as np
from scipy.optimize import minimize

from scripts.backtest_double_chance import bootstrap_ci, window_of
from scripts.experiment_market_blend import MARKETS, build_events

REPO_ROOT = Path(__file__).resolve().parents[1]
DUMPS = ["calib_all_w1_2021-10-24", "calib_all_w2_2023-10-24", "calib_all_w3_2025-10-24"]


def to_arrays(events: list[dict]):
    return (np.array([e["q"] for e in events]), np.array([e["m"] for e in events]),
            np.array([e["odds"] for e in events]), np.array([e["winner"] for e in events]))


def blend_arr(q, m, a, b):
    logp = a * np.log(q) + b * np.log(m)
    logp -= logp.max(axis=1, keepdims=True)
    p = np.exp(logp)
    return p / p.sum(axis=1, keepdims=True)


def ll(p, w):
    return float(-np.mean(np.log(np.clip(p[np.arange(len(w)), w], 1e-12, 1))))


def fit(q, m, w):
    return minimize(lambda t: ll(blend_arr(q, m, *t), w), x0=[1.0, 0.0], method="Nelder-Mead").x


def evaluate_league_market(events_by_season: dict[str, list[dict]]) -> dict | None:
    ss = sorted(s for s, e in events_by_season.items() if e)
    if len(ss) < 3:
        return None
    gaps, gains, bs, picks = [], [], [], []
    for k, s in enumerate(ss):
        q, m, odds, w = to_arrays(events_by_season[s])
        gaps.append(ll(m, w) - ll(q, w))
        if k == 0:
            continue
        tr = [e for t in ss[:k] for e in events_by_season[t]]
        a, b = fit(*[x for i, x in enumerate(to_arrays(tr)) if i != 2])
        p = blend_arr(q, m, a, b)
        bs.append(b)
        gains.append(ll(p, w) - ll(q, w))
        ev = p * odds - 1
        for i, e in enumerate(events_by_season[s]):
            for j in range(odds.shape[1]):
                if ev[i, j] > 0:
                    picks.append({"fixture_id": e["fixture_id"], "window": s,
                                  "profit": (odds[i, j] - 1) if j == w[i] else -1.0})
    res = {"seasons": ss, "gap": float(np.mean(gaps)), "b": float(np.mean(bs)), "b_min": float(np.min(bs)),
           "gain": float(np.mean(gains)), "gains_neg": sum(g < 0 for g in gains), "n_test": len(gains), "picks": picks}
    if picks:
        by = defaultdict(list)
        for p_ in picks:
            by[p_["window"]].append(p_["profit"])
        res["roi"] = float(np.mean([p_["profit"] for p_ in picks]))
        res["ci"] = bootstrap_ci(picks, 2000)
        res["by"] = {w_: (float(np.mean(v)), len(v)) for w_, v in sorted(by.items())}
    return res


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--league-ids", required=True)
    args = parser.parse_args()
    leagues = {int(x) for x in args.league_ids.split(",")}

    conn = duckdb.connect(str(REPO_ROOT / "data" / "football.duckdb"), read_only=True)
    dates = dict(conn.execute("SELECT fixture_id, starting_at FROM fixtures").fetchall())
    raw: dict[tuple, list[dict]] = defaultdict(list)
    for name in DUMPS:
        for p in json.loads((REPO_ROOT / "picks_log" / f"backtest_historico_{name}.json").read_text(encoding="utf-8"))["picks"]:
            if p["league_id"] in leagues:
                season = window_of(dates[p["fixture_id"]])
                if season:
                    raw[(p["league_id"], season)].append(p)

    print(f"{'liga':>5} {'mercado':<8} {'gap':>7} {'b':>6} {'b_min':>6} {'gain':>8} {'mejora':>6}  ROI mezcla EV>0")
    for lg in sorted(leagues):
        for market in MARKETS:
            evs = {s: build_events(ps, market) for (l, s), ps in raw.items() if l == lg}
            r = evaluate_league_market(evs)
            if r is None:
                print(f"{lg:>5} {market[:8]:<8} (menos de 3 temporadas con cuotas)")
                continue
            roi = ""
            if r["picks"]:
                lo, hi = r["ci"]
                roi = (f"n={len(r['picks']):>5} {r['roi'] * 100:+6.2f}% CI[{lo * 100:+.1f},{hi * 100:+.1f}]  "
                       + " ".join(f"{w_[2:]}:{v * 100:+.1f}({n})" for w_, (v, n) in r["by"].items()))
            print(f"{lg:>5} {market[:8]:<8} {r['gap']:+.4f} {r['b']:+.2f} {r['b_min']:+.2f} {r['gain']:+.5f} "
                  f"{r['gains_neg']}/{r['n_test']:<4}  {roi}")


if __name__ == "__main__":
    main()
