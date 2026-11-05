"""Experimento 2026-11-05: equipos con poca historia en Europa League (5) y
Conference League (2286).

Problema: scripts/predict_european_competition.py usa TeamMeanPoisson 540/8. Si
un equipo tiene peso < 8 en ESA competicion, usa el promedio de la competicion.
Con dos equipos asi, el 1X2 sale identico aunque jueguen equipos muy distintos:
5 partidos de cada competicion el 5 de noviembre de 2026 (48/25/27 y 48/24/27).

Cada competicion se mide y se decide por separado. Todo es hacia adelante: cada
prediccion usa solo partidos con starting_at < T, los de la misma hora no se ven
entre si y `b` se reajusta cada julio con partidos anteriores.

Variantes, todas fijadas antes de correr (k=8, sin barrido):
  - actual: TeamMeanPoisson 540/8 real, sin tocarlo.
  - encoge: en vez del corte duro, (w*media + k*promedio)/(w+k) con la historia
    de la competicion.
  - uefa: igual, con historia del equipo en Champions + Europa + Conference.
  - todas: igual, con historia del equipo en todas las competiciones de la base.
  - elo: como `encoge`, pero en vez del promedio de la competicion encoge hacia
    lambda = promedio * exp(+-b * dif_elo / 400), con un Elo unico de todas las
    competiciones (K=20, local +65, inicial 1500).

Criterio, fijado ANTES de mirar las ventanas de prueba, por competicion:
  1. DEV elige UNA variante: la de menor log-loss 1X2, con ECE 1X2 <= actual+0.005
     y log-loss de totales y de ambos marcan <= actual+0.001. Si ninguna cumple,
     RECHAZADO y no se abren las ventanas de prueba.
  2. Se acepta solo si, en CADA una de las 3 ventanas de prueba:
     a. baja el log-loss 1X2 en todos los partidos;
     b. ECE 1X2 <= actual+0.005;
     c. log-loss de totales y de ambos marcan <= actual+0.001;
     d. baja el log-loss 1X2 en los partidos con algun equipo bajo el minimo.
  3. Y el IC95 del bootstrap pareado por partido del delta 1X2 acumulado en las
     pruebas excluye el cero a favor de la variante.

Solo se imprimen las ventanas de prueba de la variante elegida.

Uso:
    python -m scripts.experiment_uefa_equipos_sin_historial [--out resultado.json]
"""

from __future__ import annotations

import argparse
import json
import math
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import duckdb
import numpy as np

from features.goals_target import GoalsTargetRow
from models.baselines import TeamMeanPoisson, TeamMeanPoissonConfig
from scripts.clean_league_data import load_clean_fixtures
from scripts.experiment_champions_home_advantage import boot_ci, ll_1x2, markets, outcomes, score
from scripts.train_goals_single_league import to_target_rows

REPO_ROOT = Path(__file__).resolve().parents[1]
DB_PATH = REPO_ROOT / "data" / "football.duckdb"

AS_OF = datetime(2026, 11, 5)
HALF_LIFE, MIN_MATCHES, K_SHRINK = 540.0, 8.0, 8.0
ELO_K, ELO_HOME, ELO_START = 20.0, 65.0, 1500.0
B_DEFAULT, B_MIN_ROWS = 0.5, 200
B_GRID = np.arange(0.0, 2.01, 0.02)
UEFA_LEAGUES = {2, 5, 2286}
TOL_ECE, TOL_LL = 0.005, 0.001
CANDIDATES = ("encoge", "uefa", "todas", "elo")


def _d(y, m, d=1):
    return datetime(y, m, d)


COMPETITIONS = {
    5: {"dev": (_d(2012, 7), _d(2017, 7)),
        "tests": [(_d(2017, 7), _d(2021, 7)), (_d(2021, 7), _d(2024, 7)), (_d(2024, 7), AS_OF)]},
    2286: {"dev": (_d(2021, 7), _d(2023, 7)),
           "tests": [(_d(2023, 7), _d(2024, 7)), (_d(2024, 7), _d(2025, 7)), (_d(2025, 7), AS_OF)]},
}


def load_all_rows(conn) -> list[GoalsTargetRow]:
    rows = conn.execute(
        """SELECT fixture_id, league_id, starting_at, home_team_id, away_team_id, home_goals, away_goals, season_id
           FROM fixtures WHERE home_goals IS NOT NULL AND away_goals IS NOT NULL AND state_short_name IN ('FT','AET','FTP')
             AND starting_at < ? ORDER BY starting_at, fixture_id""",
        [AS_OF],
    ).fetchall()
    return [GoalsTargetRow(fixture_id=r[0], league_id=r[1], starting_at=r[2], home_team_id=r[3], away_team_id=r[4],
                           home_goals=r[5], away_goals=r[6], season_id=r[7]) for r in rows]


def shrink(stats, prior: float, side: str) -> float:
    mean = stats.mean_for if side == "for" else stats.mean_against
    return (stats.weight * mean + K_SHRINK * prior) / (stats.weight + K_SHRINK)


def soft_landing(lam_h: float, lam_a: float, league_total: float) -> tuple[float, float]:
    """El mismo ajuste de TeamMeanPoisson.predict para lambdas extremas."""
    lam_h, lam_a = max(0.01, lam_h), max(0.01, lam_a)
    if lam_h > 4.5 or lam_a > 4.5:
        return (lam_h + league_total / 2) / 2, (lam_a + league_total / 2) / 2
    return lam_h, lam_a


def fit_b(history: list[tuple[float, float, float, int, int]]) -> float:
    if len(history) < B_MIN_ROWS:
        return B_DEFAULT
    a = np.array(history, dtype=float)
    d, lh, la, hg, ag = a[:, 0], a[:, 1], a[:, 2], a[:, 3], a[:, 4]
    ll = [float((hg * b * d - lh * np.exp(b * d) + ag * (-b * d) - la * np.exp(-b * d)).sum()) for b in B_GRID]
    return float(B_GRID[int(np.argmax(ll))])


def walk_forward(all_rows: list[GoalsTargetRow], comp_rows: list[GoalsTargetRow], league_id: int) -> tuple[list[dict], dict]:
    cfg = TeamMeanPoissonConfig(half_life_days=HALF_LIFE, min_matches=MIN_MATCHES)
    tp_comp, tp_uefa, tp_all = TeamMeanPoisson(cfg), TeamMeanPoisson(cfg), TeamMeanPoisson(cfg)
    comp_ids = {r.fixture_id for r in comp_rows}
    elo: dict[int, float] = defaultdict(lambda: ELO_START)
    league_home = league_away = 0.0
    n_league = 0
    b_history: list[tuple[float, float, float, int, int]] = []
    b, b_year = B_DEFAULT, None
    recs, preds = [], defaultdict(list)

    blocks: dict[datetime, list[GoalsTargetRow]] = defaultdict(list)
    for r in all_rows:
        blocks[r.starting_at].append(r)
    extra = [r for r in comp_rows if r.starting_at not in blocks]
    for r in extra:
        blocks[r.starting_at].append(r)

    for when in sorted(blocks):
        block = blocks[when]
        season_year = when.year if when.month >= 7 else when.year - 1
        if season_year != b_year:
            b, b_year = fit_b(b_history), season_year
        for r in block:
            if r.fixture_id not in comp_ids:
                continue
            mean_h = league_home / n_league if n_league else 1.25
            mean_a = league_away / n_league if n_league else 1.25
            total = mean_h + mean_a
            h_c, a_c = tp_comp._team_ewma(r.home_team_id, when), tp_comp._team_ewma(r.away_team_id, when)
            base = tp_comp.predict(r.home_team_id, r.away_team_id, league_id, when)
            preds["actual"].append((base.lambda_home, base.lambda_away))

            for name, tp in (("encoge", tp_comp), ("uefa", tp_uefa), ("todas", tp_all)):
                hs, aws = tp._team_ewma(r.home_team_id, when), tp._team_ewma(r.away_team_id, when)
                preds[name].append(soft_landing((shrink(hs, mean_h, "for") + shrink(aws, mean_h, "against")) / 2,
                                                (shrink(aws, mean_a, "for") + shrink(hs, mean_a, "against")) / 2, total))

            diff = (elo[r.home_team_id] - elo[r.away_team_id]) / 400.0
            prior_h, prior_a = mean_h * math.exp(b * diff), mean_a * math.exp(-b * diff)
            preds["elo"].append(soft_landing((shrink(h_c, prior_h, "for") + shrink(a_c, prior_h, "against")) / 2,
                                             (shrink(a_c, prior_a, "for") + shrink(h_c, prior_a, "against")) / 2, total))

            recs.append({"fixture_id": r.fixture_id, "when": when, "hg": r.home_goals, "ag": r.away_goals,
                         "cold": h_c.weight < MIN_MATCHES or a_c.weight < MIN_MATCHES})
            b_history.append((diff, mean_h, mean_a, r.home_goals, r.away_goals))

        for r in block:
            if r.fixture_id in comp_ids:
                tp_comp.update(r)
                league_home += r.home_goals
                league_away += r.away_goals
                n_league += 1
            if r.league_id in UEFA_LEAGUES:
                tp_uefa.update(r)
            tp_all.update(r)
        # Elo despues de predecir todo el bloque, para que no se vean entre si.
        for r in block:
            rh, ra = elo[r.home_team_id], elo[r.away_team_id]
            expected = 1.0 / (1.0 + 10 ** ((ra - rh - ELO_HOME) / 400.0))
            result = 1.0 if r.home_goals > r.away_goals else 0.5 if r.home_goals == r.away_goals else 0.0
            elo[r.home_team_id] = rh + ELO_K * (result - expected)
            elo[r.away_team_id] = ra - ELO_K * (result - expected)

    return recs, {k: np.array(v) for k, v in preds.items()}


def check_reproduces_production(comp_rows: list[GoalsTargetRow], recs: list[dict], lams: np.ndarray, league_id: int) -> None:
    """La base `actual` debe ser lo que da produccion, partido por partido en una muestra."""
    tp = TeamMeanPoisson(TeamMeanPoissonConfig(half_life_days=HALF_LIFE, min_matches=MIN_MATCHES))
    by_id = {rec["fixture_id"]: i for i, rec in enumerate(recs)}
    done = 0
    blocks: dict[datetime, list[GoalsTargetRow]] = defaultdict(list)
    for r in comp_rows:
        blocks[r.starting_at].append(r)
    for idx, when in enumerate(sorted(blocks)):
        # Por bloque, como en vivo: los partidos de la misma hora no se ven entre si.
        if idx % 25 == 0:
            for r in blocks[when]:
                p = tp.predict(r.home_team_id, r.away_team_id, league_id, when)
                assert abs(p.lambda_home - lams[by_id[r.fixture_id], 0]) < 1e-9, (r.fixture_id, p.lambda_home)
                assert abs(p.lambda_away - lams[by_id[r.fixture_id], 1]) < 1e-9, (r.fixture_id, p.lambda_away)
                done += 1
        for r in blocks[when]:
            tp.update(r)
    print(f"  base reproduce TeamMeanPoisson real: {done} partidos comparados, iguales")


def evaluate(league_id: int, all_rows, conn) -> dict:
    spec = COMPETITIONS[league_id]
    comp_rows = sorted(to_target_rows(load_clean_fixtures(conn, league_id=league_id, as_of=AS_OF)), key=lambda r: (r.starting_at, r.fixture_id))
    recs, lams = walk_forward(all_rows, comp_rows, league_id)
    check_reproduces_production(comp_rows, recs, lams["actual"], league_id)

    pred = {k: markets(v) for k, v in lams.items()}
    y = outcomes(recs)
    when = np.array([r["when"] for r in recs], dtype="datetime64[s]")
    cold = np.array([r["cold"] for r in recs])

    def window_mask(a, b):
        return (when >= np.datetime64(a)) & (when < np.datetime64(b))

    dev = window_mask(*spec["dev"])
    base = score(pred["actual"], y, dev)
    print(f"\n=== Liga {league_id} | DEV {spec['dev'][0]:%Y-%m}..{spec['dev'][1]:%Y-%m} | n={base['n']} | con algun equipo bajo el minimo: {int((dev & cold).sum())}")
    print(f"  {'actual':8} LL1X2 {base['ll_1x2']:.4f} ECE {base['ece_1x2']:.4f} LLtot {base['ll_tot']:.4f} LLbtts {base['ll_btts']:.4f}")
    eligible = {}
    for name in CANDIDATES:
        s = score(pred[name], y, dev)
        ok = s["ece_1x2"] <= base["ece_1x2"] + TOL_ECE and s["ll_tot"] <= base["ll_tot"] + TOL_LL and s["ll_btts"] <= base["ll_btts"] + TOL_LL
        print(f"  {name:8} LL1X2 {s['ll_1x2']:.4f} ECE {s['ece_1x2']:.4f} LLtot {s['ll_tot']:.4f} LLbtts {s['ll_btts']:.4f} {'elegible' if ok else 'descartada'}")
        if ok:
            eligible[name] = s["ll_1x2"]
    result = {"league_id": league_id, "dev_base": base, "variantes_probadas": len(CANDIDATES)}
    if not eligible:
        print("  VEREDICTO: RECHAZADO, ninguna variante cumple en DEV")
        return {**result, "elegida": None, "veredicto": "RECHAZADO"}
    chosen = min(eligible, key=eligible.get)
    print(f"  Elegida: {chosen}")

    passed, rows, test_mask = True, [], np.zeros(len(recs), dtype=bool)
    for a, b in spec["tests"]:
        mask = window_mask(a, b)
        test_mask |= mask
        s0, s1 = score(pred["actual"], y, mask), score(pred[chosen], y, mask)
        cold_mask = mask & cold
        c0, c1 = score(pred["actual"], y, cold_mask), score(pred[chosen], y, cold_mask)
        checks = {
            "a_ll1x2": s1["ll_1x2"] < s0["ll_1x2"], "b_ece1x2": s1["ece_1x2"] <= s0["ece_1x2"] + TOL_ECE,
            "c_lltot": s1["ll_tot"] <= s0["ll_tot"] + TOL_LL, "c_llbtts": s1["ll_btts"] <= s0["ll_btts"] + TOL_LL,
            "d_ll1x2_sin_historia": c1["ll_1x2"] < c0["ll_1x2"],
        }
        passed &= all(checks.values())
        label = f"{a:%Y-%m}..{b:%Y-%m}"
        print(f"  {label} n={s0['n']} (sin historia {c0['n']})")
        print(f"    LL1X2 {s0['ll_1x2']:.4f}->{s1['ll_1x2']:.4f} | ECE {s0['ece_1x2']:.4f}->{s1['ece_1x2']:.4f} | LLtot {s0['ll_tot']:.4f}->{s1['ll_tot']:.4f} | LLbtts {s0['ll_btts']:.4f}->{s1['ll_btts']:.4f}")
        print(f"    sin historia LL1X2 {c0['ll_1x2']:.4f}->{c1['ll_1x2']:.4f} | H pred {s1['pred_H']:.3f} obs {s1['obs_H']:.3f} | D pred {s1['pred_D']:.3f} obs {s1['obs_D']:.3f} | O2.5 pred {s1['pred_O2.5']:.3f} obs {s1['obs_O2.5']:.3f}")
        print(f"    {checks}")
        rows.append({"ventana": label, "actual": s0, "variante": s1, "sin_historia_actual": c0, "sin_historia_variante": c1, "checks": checks})

    p0 = {k: v[test_mask] for k, v in pred["actual"].items()}
    p1 = {k: v[test_mask] for k, v in pred[chosen].items()}
    o = {k: v[test_mask] for k, v in y.items()}
    delta, lo, hi = boot_ci(ll_1x2(p1, o), ll_1x2(p0, o))
    ci_ok = hi < 0
    print(f"  Delta LL1X2 acumulado {delta:+.5f}, IC95 [{lo:+.5f}, {hi:+.5f}] {'excluye cero' if ci_ok else 'incluye cero o empeora'}")
    verdict = "VALIDADO" if passed and ci_ok else ("NO VALIDADO, CON SENAL" if delta < 0 else "RECHAZADO")
    print(f"  VEREDICTO: {verdict}")
    return {**result, "elegida": chosen, "ventanas": rows, "delta": delta, "ic95": [lo, hi], "veredicto": verdict}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=None)
    args = parser.parse_args()
    conn = duckdb.connect(str(DB_PATH), read_only=True)
    all_rows = load_all_rows(conn)
    print(f"Partidos de todas las competiciones: {len(all_rows)}")
    results = [evaluate(league_id, all_rows, conn) for league_id in COMPETITIONS]
    conn.close()
    if args.out:
        Path(args.out).write_text(json.dumps(results, indent=2, default=str), encoding="utf-8")


if __name__ == "__main__":
    main()
