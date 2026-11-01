"""Experimento 2026-10-30: ¿el modelo agrega informacion al mercado?

Medicion previa (La Liga, predicciones re-entrenadas por temporada de
scripts/experiment_la_liga_annual_refit.py): el mercado (cuotas promedio
sin margen) tiene MEJOR log-loss que el modelo en 1X2, Corners y Cards en
todas las temporadas -- por eso EV>0 contra la cuota cruda elige sobre todo
los errores del modelo.

Aca se combina: p_i ∝ q_i^a * m_i^b (pooling log-lineal; q = mercado sin
margen, m = modelo), con a y b ajustados por maxima verosimilitud SOLO con
las temporadas anteriores (walk-forward) y evaluados en la siguiente. Si
b ~ 0 el modelo no agrega nada al mercado; si b > 0 y la mezcla mejora el
log-loss del mercado fuera de muestra, hay informacion propia -- y recien
ahi tiene sentido buscar picks EV>0 con la probabilidad mezclada.

Uso:
    python -m scripts.experiment_market_blend --config prod
"""

from __future__ import annotations

import argparse
import math
from collections import defaultdict

import numpy as np
from scipy.optimize import minimize

from scripts.backtest_double_chance import bootstrap_ci
from scripts.experiment_la_liga_annual_refit import load

MARKETS = {
    "1X2 (goles)": ("home", "draw", "away"),
    "Corners Over/Under": ("Over", "Under"),
    "Cards Over/Under": ("Over", "Under"),
}


def build_events(picks: list[dict], market: str) -> list[dict]:
    """Un evento = (partido, linea) con todos sus resultados cotizados y un unico ganador."""
    names = MARKETS[market]
    grouped: dict[tuple, dict] = defaultdict(dict)
    for p in picks:
        if p["market"] != market:
            continue
        side = p["seleccion"] if market == "1X2 (goles)" else p["seleccion"].split()[0]
        grouped[(p["fixture_id"], p["linea"])][side] = p
    events = []
    for (fid, line), sides in grouped.items():
        if not all(n in sides for n in names):
            continue
        winners = [i for i, n in enumerate(names) if sides[n]["gano"]]
        if len(winners) != 1:
            continue
        inv = np.array([1 / sides[n]["cuota"] for n in names])
        events.append({
            "fixture_id": fid, "q": inv / inv.sum(), "m": np.clip([sides[n]["p_modelo"] for n in names], 1e-6, 1 - 1e-6),
            "odds": np.array([sides[n]["cuota"] for n in names]), "winner": winners[0],
            "names": names, "line": line,
        })
    return events


def blend(q: np.ndarray, m: np.ndarray, a: float, b: float) -> np.ndarray:
    logp = a * np.log(q) + b * np.log(m)
    p = np.exp(logp - logp.max())
    return p / p.sum()


def fit(events: list[dict]) -> tuple[float, float]:
    def nll(theta):
        return -sum(math.log(max(blend(e["q"], e["m"], *theta)[e["winner"]], 1e-12)) for e in events) / len(events)
    return tuple(minimize(nll, x0=[1.0, 0.0], method="Nelder-Mead").x)


def logloss(events: list[dict], probs) -> float:
    return float(np.mean([-math.log(max(p[e["winner"]], 1e-12)) for e, p in zip(events, probs)]))


def picks_ev(events: list[dict], probs, min_ev: float, season: str) -> list[dict]:
    out = []
    for e, p in zip(events, probs):
        for i in range(len(e["names"])):
            ev = p[i] * e["odds"][i] - 1
            if ev > min_ev:
                out.append({"fixture_id": e["fixture_id"], "window": season, "lado": e["names"][i],
                            "profit": (e["odds"][i] - 1) if i == e["winner"] else -1.0})
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default="prod")
    args = parser.parse_args()
    data = load(args.config)
    seasons = sorted(data)

    for market in MARKETS:
        by_season = {s: build_events(data[s], market) for s in seasons}
        by_season = {s: ev for s, ev in by_season.items() if ev}
        ss = sorted(by_season)
        print(f"\n=== {market}")
        all_picks = defaultdict(list)
        for k, s in enumerate(ss):
            if k == 0:
                continue
            train = [e for t in ss[:k] for e in by_season[t]]
            a, b = fit(train)
            test = by_season[s]
            pm = [e["m"] for e in test]
            pq = [e["q"] for e in test]
            pb = [blend(e["q"], e["m"], a, b) for e in test]
            print(f"  {s}: a={a:.2f} b={b:+.2f}  logloss mercado={logloss(test, pq):.4f} modelo={logloss(test, pm):.4f} "
                  f"mezcla={logloss(test, pb):.4f}  (mezcla-mercado {logloss(test, pb) - logloss(test, pq):+.4f})")
            for thr in (0.0, 0.02, 0.05):
                all_picks[thr] += picks_ev(test, pb, thr, s)
        for thr, ps in all_picks.items():
            if not ps:
                print(f"  EV>{thr}: sin picks")
                continue
            by = defaultdict(list)
            for p in ps:
                by[p["window"]].append(p["profit"])
            lo, hi = bootstrap_ci(ps)
            print(f"  EV>{thr} con mezcla: n={len(ps)} roi={sum(p['profit'] for p in ps) / len(ps) * 100:+.2f}% "
                  f"CI[{lo * 100:+.1f},{hi * 100:+.1f}]  " + "  ".join(f"{w[2:]}:{sum(v) / len(v) * 100:+.1f}({len(v)})" for w, v in sorted(by.items())))


if __name__ == "__main__":
    main()
