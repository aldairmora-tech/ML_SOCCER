"""Experimento 2026-11-09: ajuste del nivel de goles de la temporada en curso.

Hipotesis (post-mortem de voletas 02-08/11): el modelo de goles en vivo espera
2.75 goles por partido y hubo 3.01 (370 partidos). En sep-oct 2026 la base
tiene 2.96 goles por partido, contra 2.65-2.78 en todos los anios desde 2007,
y 24 de 28 ligas marcan mas que su historia. Dixon-Coles con xi 0.0001-0.001
(vida media de 2 a 19 anios) y team_poisson (EWMA de 180 dias) tardan en
seguir un cambio de nivel de la liga, y eso fabrica ventajas falsas en Under.

Variante: multiplicar las dos lambdas por f = (A + k) / (E + k), donde A son los
goles reales y E los goles esperados por el modelo base en los partidos de la
misma liga de los ultimos D dias, todos con starting_at < T (los del mismo
timestamp no se ven entre si). k son goles de pseudoconteo que encogen f hacia 1.
Rejilla: D en {60, 120, 240} dias, k en {25, 75, 200}: 9 variantes por liga.

Modelo base = el de produccion de cada liga segun su manifest:
  - dixon_coles: reajuste semanal con xi, home_advantage y reg_l2 del manifest,
    usando solo partidos anteriores al lunes de la semana predicha.
  - team_poisson: walk-forward de un solo paso (build_team_mean_predictions).
  - Bundesliga (dixon_coles_residual): se evalua solo el Dixon-Coles, sin el
    booster residual (aproximacion; queda dicho en el informe).

Ventanas por liga (fijadas antes de mirar): se descartan los 2 primeros anios de
datos (arranque); el resto se parte por fecha en 4 tramos iguales:
DEV (el primero) y T1, T2, T3 (pruebas disjuntas, posteriores a DEV).

Criterio fijado ANTES de correr las ventanas de prueba, liga por liga:
  1. En DEV se elige la variante con menor log-loss medio de totales
     (Over 1.5, 2.5 y 3.5). Si ninguna mejora al base en DEV: RECHAZADO.
  2. VALIDADO solo si en CADA una de T1, T2, T3:
       - el log-loss medio de totales baja (delta < 0);
       - el ECE de Over 2.5 y el de Over 3.5 no empeoran mas de 0.005;
       - el log-loss 1X2 no empeora mas de 0.001;
     y el IC95 del bootstrap pareado por partido (2000 remuestreos) del delta
     de log-loss de totales acumulado en T1+T2+T3 queda entero bajo cero.
  3. Falla el criterio pero el delta de totales es negativo en las 3 pruebas:
     NO VALIDADO, CON SENAL. Si no: RECHAZADO.

Uso:
    python -m scripts.experiment_ajuste_goles_temporada [--ligas 384 9] [--workers 4]
Salida: picks_log/experiment_ajuste_goles_temporada.json
"""

from __future__ import annotations

import argparse
import json
import math
from collections import deque
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime, timedelta
from pathlib import Path

import duckdb
import numpy as np

from models.baselines import TeamMeanPoissonConfig, build_team_mean_predictions
from models.dixon_coles import DixonColesConfig, DixonColesModel
from models.score_lines import build_score_matrix, tau
from scripts.clean_league_data import load_clean_fixtures
from scripts.train_goals_single_league import to_target_rows

REPO_ROOT = Path(__file__).resolve().parents[1]
DB_PATH = REPO_ROOT / "data" / "football.duckdb"
ARTIFACTS = REPO_ROOT / "artifacts"
OUT_PATH = REPO_ROOT / "picks_log" / "experiment_ajuste_goles_temporada.json"
AS_OF = datetime(2026, 11, 9)
LINES = (1.5, 2.5, 3.5)
VARIANTS = [(d, k) for d in (60, 120, 240) for k in (25, 75, 200)]
WINDOWS = ["DEV", "T1", "T2", "T3"]
EPS = 1e-12


def manifests() -> dict[int, dict]:
    out = {}
    for p in sorted(ARTIFACTS.glob("*_manifest.json")):
        m = json.loads(p.read_text(encoding="utf-8"))
        out[int(m["league_id"])] = m
    return out


def matrix_for(lh: float, la: float, rho: float) -> np.ndarray:
    m = np.array(build_score_matrix(lh, la))
    if rho:
        for i in range(2):
            for j in range(2):
                m[i, j] *= tau(i, j, lh, la, rho)
    return m / m.sum()


def probs(lh: float, la: float, rho: float) -> dict:
    m = matrix_for(lh, la, rho)
    n = m.shape[0]
    tot = np.add.outer(np.arange(n), np.arange(n))
    out = {f"o{l}": float(m[tot > l].sum()) for l in LINES}
    out["h"] = float(np.tril(m, -1).sum())
    out["d"] = float(np.trace(m))
    out["a"] = float(np.triu(m, 1).sum())
    return out


def base_predictions(league_id: int, manifest: dict) -> list[dict]:
    conn = duckdb.connect(str(DB_PATH), read_only=True)
    dw = manifest["data_window"]
    df = load_clean_fixtures(conn, league_id=league_id, min_season=dw["min_season"],
                             exclude_seasons=dw["excluded_seasons"], as_of=AS_OF)
    rows = sorted(to_target_rows(df), key=lambda r: (r.starting_at, r.fixture_id))
    g = manifest["markets"]["goals"]
    preds: dict[int, tuple[float, float, float]] = {}
    if g["model"] == "team_poisson":
        tp = build_team_mean_predictions(rows, TeamMeanPoissonConfig(**g["config"]))
        preds = {fid: (p.lambda_home, p.lambda_away, 0.0) for fid, p in tp.items()}
    else:
        if "config" in g:
            cfg = DixonColesConfig(**g["config"])
        else:  # dixon_coles_residual: parametros del artefacto
            art = json.loads((ARTIFACTS / g["artifact"]).read_text(encoding="utf-8"))[str(league_id)]
            cfg = DixonColesConfig(xi=art["xi"], home_advantage=art["home_advantage"])
        start = rows[0].starting_at + timedelta(days=365)
        week = start - timedelta(days=start.weekday())
        week = week.replace(hour=0, minute=0, second=0, microsecond=0)
        end = rows[-1].starting_at
        i = 0
        while week <= end:
            nxt = week + timedelta(days=7)
            block = [r for r in rows if week <= r.starting_at < nxt]
            if block:
                train = [r for r in rows if r.starting_at < week]
                if len(train) >= 150:
                    model = DixonColesModel(cfg)
                    model.fit_all(train, [league_id])
                    rho = model._params[league_id].rho
                    for r in block:
                        p = model.predict(r.home_team_id, r.away_team_id, league_id)
                        preds[r.fixture_id] = (p.lambda_home, p.lambda_away, rho)
            week = nxt
            i += 1
    out = []
    for r in rows:
        if r.fixture_id in preds:
            lh, la, rho = preds[r.fixture_id]
            out.append({"fid": r.fixture_id, "t": r.starting_at, "hg": r.home_goals, "ag": r.away_goals,
                        "lh": lh, "la": la, "rho": rho})
    return out


def add_factors(recs: list[dict]) -> None:
    """f por variante, solo con partidos de timestamp estrictamente anterior."""
    for d, k in VARIANTS:
        key = f"f_{d}_{k}"
        q: deque = deque()
        A = E = 0.0
        i = 0
        n = len(recs)
        while i < n:
            j = i
            while j < n and recs[j]["t"] == recs[i]["t"]:
                j += 1
            t = recs[i]["t"]
            while q and q[0][0] < t - timedelta(days=d):
                _, a, e = q.popleft()
                A -= a
                E -= e
            f = (A + k) / (E + k)
            for r in recs[i:j]:
                r[key] = f
            for r in recs[i:j]:
                a, e = r["hg"] + r["ag"], r["lh"] + r["la"]
                q.append((r["t"], a, e))
                A += a
                E += e
            i = j


def ll(p: float, y: bool) -> float:
    p = min(max(p, EPS), 1 - EPS)
    return -math.log(p if y else 1 - p)


def ece(ps: list[float], ys: list[bool], bins: int = 10) -> float:
    ps, ys = np.array(ps), np.array(ys, dtype=float)
    idx = np.minimum((ps * bins).astype(int), bins - 1)
    tot = 0.0
    for b in range(bins):
        m = idx == b
        if m.any():
            tot += m.sum() * abs(ps[m].mean() - ys[m].mean())
    return tot / len(ps)


def score(recs: list[dict], fkey: str | None) -> dict:
    per_match, o25, o35, y25, y35, ll1x2, bias = [], [], [], [], [], [], []
    for r in recs:
        f = r[fkey] if fkey else 1.0
        lh, la = r["lh"] * f, r["la"] * f
        p = probs(lh, la, r["rho"])
        tot = r["hg"] + r["ag"]
        per_match.append(sum(ll(p[f"o{l}"], tot > l) for l in LINES) / len(LINES))
        o25.append(p["o2.5"]); y25.append(tot > 2.5)
        o35.append(p["o3.5"]); y35.append(tot > 3.5)
        res = "h" if r["hg"] > r["ag"] else "d" if r["hg"] == r["ag"] else "a"
        ll1x2.append(-math.log(max(p[res], EPS)))
        bias.append(lh + la - tot)
    return {"n": len(recs), "ll_tot": float(np.mean(per_match)), "per_match": per_match,
            "ece25": ece(o25, y25), "ece35": ece(o35, y35), "ll_1x2": float(np.mean(ll1x2)),
            "sesgo_goles": float(np.mean(bias)), "p_o25": float(np.mean(o25)), "real_o25": float(np.mean(y25)),
            "p_o35": float(np.mean(o35)), "real_o35": float(np.mean(y35))}


def bootstrap_ci(deltas: list[float], n_boot: int = 2000, seed: int = 7) -> tuple[float, float]:
    rng = np.random.default_rng(seed)
    d = np.array(deltas)
    means = [d[rng.integers(0, len(d), len(d))].mean() for _ in range(n_boot)]
    return float(np.percentile(means, 2.5)), float(np.percentile(means, 97.5))


def run_league(league_id: int, manifest: dict) -> dict:
    recs = base_predictions(league_id, manifest)
    if len(recs) < 800:
        return {"league_id": league_id, "nombre": manifest.get("league_name"), "veredicto": "SIN DATOS", "n": len(recs)}
    add_factors(recs)
    t0 = recs[0]["t"] + timedelta(days=730)
    t_end = recs[-1]["t"] + timedelta(seconds=1)
    span = (t_end - t0) / 4
    cuts = [t0 + span * i for i in range(5)]
    win = {w: [r for r in recs if cuts[i] <= r["t"] < cuts[i + 1]] for i, w in enumerate(WINDOWS)}

    base = {w: score(win[w], None) for w in WINDOWS}
    dev = {f"{d}_{k}": score(win["DEV"], f"f_{d}_{k}") for d, k in VARIANTS}
    best = min(dev, key=lambda v: dev[v]["ll_tot"])
    out = {"league_id": league_id, "nombre": manifest.get("league_name"), "modelo": manifest["markets"]["goals"]["model"],
           "ventanas": {w: [str(cuts[i].date()), str(cuts[i + 1].date())] for i, w in enumerate(WINDOWS)},
           "variantes_probadas": len(VARIANTS), "elegida_dev": best,
           "dev": {"base": _strip(base["DEV"]), "elegida": _strip(dev[best])}}
    if dev[best]["ll_tot"] >= base["DEV"]["ll_tot"]:
        out["veredicto"] = "RECHAZADO"
        out["motivo"] = "ninguna variante mejora al base en DEV"
        out["pruebas"] = {w: {"base": _strip(base[w])} for w in WINDOWS[1:]}
        return out

    fkey = f"f_{best}"
    pruebas, checks, deltas_all = {}, [], []
    for w in WINDOWS[1:]:
        v = score(win[w], fkey)
        b = base[w]
        dl = v["ll_tot"] - b["ll_tot"]
        ok = (dl < 0 and v["ece25"] - b["ece25"] <= 0.005 and v["ece35"] - b["ece35"] <= 0.005
              and v["ll_1x2"] - b["ll_1x2"] <= 0.001)
        checks.append((ok, dl < 0))
        deltas_all += [x - y for x, y in zip(v["per_match"], b["per_match"])]
        f_vals = [r[fkey] for r in win[w]]
        pruebas[w] = {"base": _strip(b), "variante": _strip(v), "delta_ll_tot": dl, "cumple": ok,
                      "f_medio": float(np.mean(f_vals)), "f_min": float(np.min(f_vals)), "f_max": float(np.max(f_vals))}
    lo, hi = bootstrap_ci(deltas_all)
    out["pruebas"] = pruebas
    out["ic95_delta_acumulado"] = [lo, hi]
    if all(c[0] for c in checks) and hi < 0:
        out["veredicto"] = "VALIDADO"
    elif all(c[1] for c in checks):
        out["veredicto"] = "NO VALIDADO, CON SENAL"
    else:
        out["veredicto"] = "RECHAZADO"
    # Lectura 2026 (fuera del criterio): sesgo base y variante desde agosto 2026
    rec26 = [r for r in recs if r["t"] >= datetime(2026, 8, 1)]
    if rec26:
        out["desde_ago_2026"] = {"base": _strip(score(rec26, None)), "variante": _strip(score(rec26, fkey))}
    return out


def _strip(s: dict) -> dict:
    return {k: (round(v, 5) if isinstance(v, float) else v) for k, v in s.items() if k != "per_match"}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ligas", type=int, nargs="*")
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()
    mans = manifests()
    ids = args.ligas or sorted(mans)
    results = {}
    with ProcessPoolExecutor(max_workers=args.workers) as ex:
        futs = {ex.submit(run_league, lid, mans[lid]): lid for lid in ids}
        for fut in as_completed(futs):
            lid = futs[fut]
            try:
                r = fut.result()
            except Exception as e:  # una liga rota no tumba al resto
                r = {"league_id": lid, "veredicto": "ERROR", "error": repr(e)}
            results[lid] = r
            print(f"{lid:5d} {str(r.get('nombre'))[:28]:28} {r['veredicto']:24} elegida={r.get('elegida_dev')} "
                  f"ic95={[round(x, 4) for x in r.get('ic95_delta_acumulado', [])]}", flush=True)
    OUT_PATH.write_text(json.dumps({"generado": datetime.now().isoformat(timespec="seconds"),
                                    "resultados": [results[k] for k in sorted(results)]},
                                   ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    print(f"Guardado en {OUT_PATH}")


if __name__ == "__main__":
    main()
