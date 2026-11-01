"""Experimento 2026-10-30: tau de Dixon-Coles aplicada 1 vez vs 2 veces.

Produccion aplica tau DOS veces en las ligas Dixon-Coles:
DixonColesModel.predict (y backtest_historical_roi_v1._fit_dc_with_residual,
predict_per_league) entregan la matriz ya corregida con tau Y ademas
`rho`, y models.score_lines.derive_lines_from_matrix vuelve a aplicar tau
si rho != 0. `rho` se estima en fit_dixon_coles con la verosimilitud
estandar (tau UNA vez), asi que produccion usa un rho ajustado para otro
modelo.

Compara tau x0 (Poisson independiente), x1 (Dixon-Coles de libro) y x2
(produccion) sobre las predicciones sin leakage ya volcadas por
`python -m scripts.backtest_asian_handicap --dump`
(picks_log/goal_diff_dist_<liga>_<bloque>.json: lambdas + rho por partido):
  - log-loss de 1X2, Over/Under 2.5 y BTTS contra el resultado real;
  - empates predichos vs reales;
  - ROI de 1X2 con la regla de produccion (EV>0, >=3 casas).
Ventanas anuales disjuntas 2021-22 .. 2025-26.

Uso:
    python -m scripts.experiment_dc_tau
"""

from __future__ import annotations

import json
import math
from collections import defaultdict
from pathlib import Path

import duckdb
import numpy as np

from models.score_lines import build_score_matrix, tau
from scripts.backtest_double_chance import bootstrap_ci, window_of
from scripts.backtest_historical_roi_v1 import load_1x2_odds_batch
from scripts.predict_per_league import LEAGUE_REGISTRY, load_manifest

REPO_ROOT = Path(__file__).resolve().parents[1]
DB_PATH = REPO_ROOT / "data" / "football.duckdb"
PICKS_LOG_DIR = REPO_ROOT / "picks_log"
TAU_VARIANTS = (0, 1, 2)
MIN_BOOKMAKERS = 3


def score_matrix(lambda_home: float, lambda_away: float, rho: float, max_goals: int, tau_applications: int) -> np.ndarray:
    m = np.array(build_score_matrix(lambda_home, lambda_away, max_goals))
    for i in range(min(2, max_goals + 1)):
        for j in range(min(2, max_goals + 1)):
            m[i, j] *= tau(i, j, lambda_home, lambda_away, rho) ** tau_applications
    return m / m.sum()


def market_probs(m: np.ndarray) -> dict[str, float]:
    i, j = np.indices(m.shape)
    return {
        "home": float(m[i > j].sum()), "draw": float(np.trace(m)), "away": float(m[i < j].sum()),
        "over25": float(m[i + j > 2.5].sum()), "btts": float(m[(i > 0) & (j > 0)].sum()),
    }


def _ll(p: float) -> float:
    return -math.log(min(max(p, 1e-12), 1.0))


def main() -> None:
    dc_leagues = sorted(
        lid for lid in LEAGUE_REGISTRY if load_manifest(lid)["markets"]["goals"]["model"] in ("dixon_coles", "dixon_coles_residual")
    )
    fixtures: dict[int, dict] = {}
    for lid in dc_leagues:
        for block in ("W1", "W2", "W3"):
            path = PICKS_LOG_DIR / f"goal_diff_dist_{lid}_{block}.json"
            for fid, v in json.loads(path.read_text(encoding="utf-8"))["fixtures"].items():
                fixtures[int(fid)] = {"league_id": lid, **v}

    conn = duckdb.connect(str(DB_PATH), read_only=True)
    ids = list(fixtures)
    conn.execute("CREATE TEMP TABLE tau_fx AS SELECT unnest(?) AS fixture_id", [ids])
    results = {
        fid: (st, hg, ag)
        for fid, st, hg, ag in conn.execute(
            "SELECT fixture_id, starting_at, home_goals, away_goals FROM fixtures JOIN tau_fx USING (fixture_id) "
            "WHERE home_goals IS NOT NULL"
        ).fetchall()
    }
    odds = load_1x2_odds_batch(conn, ids)

    # metrics[(league|"ALL", window|"ALL")][tau] -> lists
    metrics: dict[tuple, dict[int, dict[str, list]]] = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
    picks: dict[tuple, dict[int, list[dict]]] = defaultdict(lambda: defaultdict(list))
    for fid, v in fixtures.items():
        if fid not in results:
            continue
        st, hg, ag = results[fid]
        window = window_of(st)
        if window is None:
            continue
        outcome = "home" if hg > ag else ("draw" if hg == ag else "away")
        for t in TAU_VARIANTS:
            p = market_probs(score_matrix(v["lambda_home"], v["lambda_away"], v["rho"], v["max_goals"], t))
            row = {
                "ll_1x2": _ll(p[outcome]),
                "ll_ou25": _ll(p["over25"] if hg + ag > 2.5 else 1 - p["over25"]),
                "ll_btts": _ll(p["btts"] if hg > 0 and ag > 0 else 1 - p["btts"]),
                "p_draw": p["draw"], "draw": float(outcome == "draw"),
            }
            for key in ((v["league_id"], window), (v["league_id"], "ALL"), ("ALL", window), ("ALL", "ALL")):
                for k, val in row.items():
                    metrics[key][t][k].append(val)
            for side in ("home", "draw", "away"):
                o = odds.get(fid, {}).get(side)
                if o is None or o["n_bookmakers"] < MIN_BOOKMAKERS:
                    continue
                if p[side] * o["odds"] - 1.0 > 0:
                    pick = {"fixture_id": fid, "window": window, "side": side,
                            "profit": (o["odds"] - 1.0) if outcome == side else -1.0}
                    for key in ((v["league_id"], window), (v["league_id"], "ALL"), ("ALL", window), ("ALL", "ALL")):
                        picks[key][t].append(pick)

    print(f"Ligas Dixon-Coles: {dc_leagues}  ({sum(1 for f in fixtures if f in results)} partidos)\n")
    print("Log-loss (menor = mejor) y empates: tau x0 | x1 | x2 (produccion)")
    for key in sorted(metrics, key=lambda k: (str(k[0]), str(k[1]))):
        m = metrics[key]
        n = len(m[2]["ll_1x2"])
        cols = []
        for name in ("ll_1x2", "ll_ou25", "ll_btts"):
            cols.append(f"{name[3:]}: " + " | ".join(f"{np.mean(m[t][name]):.4f}" for t in TAU_VARIANTS))
        draws = f"empate real {np.mean(m[2]['draw']):.3f} pred " + " | ".join(f"{np.mean(m[t]['p_draw']):.3f}" for t in TAU_VARIANTS)
        print(f"{str(key[0]):>4} {str(key[1]):<7} n={n:>5}  " + "   ".join(cols) + f"   {draws}")

    print("\nROI 1X2 (EV>0, >=3 casas): tau x1 vs x2 (produccion)")
    for key in sorted(picks, key=lambda k: (str(k[0]), str(k[1]))):
        if key[1] != "ALL" and key[0] != "ALL":
            continue
        parts = []
        for t in (1, 2):
            ps = picks[key][t]
            if not ps:
                parts.append(f"x{t}: -")
                continue
            roi = sum(p["profit"] for p in ps) / len(ps)
            ci = f" CI[{bootstrap_ci(ps)[0] * 100:+.1f},{bootstrap_ci(ps)[1] * 100:+.1f}]" if key[1] == "ALL" else ""
            parts.append(f"x{t}: n={len(ps):>5} roi={roi * 100:+6.2f}%{ci}")
        print(f"{str(key[0]):>4} {str(key[1]):<7} " + "   ".join(parts))


if __name__ == "__main__":
    main()
