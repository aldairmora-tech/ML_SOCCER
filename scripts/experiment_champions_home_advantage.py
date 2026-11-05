"""Experimento 2026-11-04: sesgo contra el local del modelo de goles de
Champions (TeamMeanPoisson 540/8 de scripts/predict_european_competition.py).

Todo walk-forward: cada prediccion usa SOLO partidos con starting_at < T y
los partidos con el mismo timestamp no se ven entre si. La base "actual"
se calcula con el TeamMeanPoisson real, sin tocarlo.

Criterio fijado ANTES de mirar las ventanas de prueba:
  - DEV 2007-07..2016-06 elige una sola variante (y su vida media).
  - Esa variante se acepta solo si en las 3 ventanas de prueba (2016-21,
    2021-24, 2024-26) baja el log-loss 1X2 y el ECE 1X2, no empeora
    log-loss de totales ni de ambos marcan en mas de 0.001, y el IC95 del
    bootstrap pareado del delta 1X2 acumulado excluye el cero.

Rondas 2 y 3 agregadas tras ver la anterior en las mismas ventanas (no son
pruebas limpias). Resultado: ninguna variante pasa, todas empeoran el ECE 1X2
de 2016-21; ver picks_log/DIAGNOSTICO_CHAMPIONS_2.md.

Uso:
    python -m scripts.experiment_champions_home_advantage [--out resultado.json]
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
import pandas as pd

from models.baselines import TeamMeanPoisson, TeamMeanPoissonConfig
from models.score_lines import poisson_pmf
from scripts.clean_league_data import load_clean_fixtures
from scripts.train_goals_single_league import to_target_rows

REPO_ROOT = Path(__file__).resolve().parents[1]
DB_PATH = REPO_ROOT / "data" / "football.duckdb"

LEAGUE_ID = 2
HALF_LIFE = 540.0
MIN_MATCHES = 8.0
BURN_IN = 100
AS_OF = datetime(2026, 11, 5)
HA_HALF_LIVES = {"exp": None, "hl3y": 1095.0}
MAX_GOALS = 10

WINDOWS = {
    "DEV 2007-16": (datetime(2007, 7, 1), datetime(2016, 7, 1)),
    "T1 2016-21": (datetime(2016, 7, 1), datetime(2021, 7, 1)),
    "T2 2021-24": (datetime(2021, 7, 1), datetime(2024, 7, 1)),
    "T3 2024-26": (datetime(2024, 7, 1), datetime(2027, 1, 1)),
}
TEST_WINDOWS = ["T1 2016-21", "T2 2021-24", "T3 2024-26"]
TOTAL_LINES = (1.5, 2.5, 3.5)


def _none_if_nan(value):
    return None if pd.isna(value) else value


def load_rows(conn):
    df = load_clean_fixtures(conn, league_id=LEAGUE_ID, as_of=AS_OF)
    rows = sorted(to_target_rows(df), key=lambda r: (r.starting_at, r.fixture_id))
    meta = {}
    for r in df.itertuples():
        flag = _none_if_nan(r.neutral_venue)
        venue = _none_if_nan(r.venue_id)
        second_leg = _none_if_nan(r.is_second_leg)
        meta[int(r.fixture_id)] = {
            "flag": None if flag is None else bool(flag),
            "venue": None if venue is None else int(venue),
            "state": r.state_short_name,
            "second_leg": bool(second_leg) if second_leg is not None else False,
        }
    return rows, meta


def _ewma(history, now, decay, side=None):
    """(gf, ga, w) con decaimiento; side=None mezcla, 'H'/'A' filtra."""
    gf = ga = w = 0.0
    for when, for_, against, where in history:
        if when >= now or (side is not None and where != side):
            continue
        weight = math.exp(-decay * (now - when).total_seconds() / 86400.0)
        gf += for_ * weight
        ga += against * weight
        w += weight
    return gf, ga, w


def build_bases(rows, meta):
    """Lambdas base de cada variante, una fila por partido, sin mirar el futuro."""
    decay = math.log(2.0) / HALF_LIFE
    tp = TeamMeanPoisson(TeamMeanPoissonConfig(half_life_days=HALF_LIFE, min_matches=MIN_MATCHES))
    history = defaultdict(list)
    venues_seen = defaultdict(set)
    lg_home = lg_away = 0.0
    lg_n = 0
    out = []
    i = 0
    while i < len(rows):
        j = i
        while j < len(rows) and rows[j].starting_at == rows[i].starting_at:
            j += 1
        batch = rows[i:j]
        for r in batch:
            now = r.starting_at
            cur = tp.predict(r.home_team_id, r.away_team_id, r.league_id, now)
            mu_h = lg_home / lg_n if lg_n else 1.25
            mu_a = lg_away / lg_n if lg_n else 1.25
            mu = (mu_h + mu_a) / 2.0
            hf, ha, hw = _ewma(history[r.home_team_id], now, decay)
            af, aa, aw = _ewma(history[r.away_team_id], now, decay)
            h_ok, a_ok = hw >= MIN_MATCHES, aw >= MIN_MATCHES
            h_for, h_ag = (hf / hw, ha / hw) if h_ok else (mu, mu)
            a_for, a_ag = (af / aw, aa / aw) if a_ok else (mu, mu)
            # Respaldo sin localia: la media de liga mezclada en ambos lados.
            pooled_h = max(0.01, (h_for + a_ag) / 2.0)
            pooled_a = max(0.01, (a_for + h_ag) / 2.0)
            # Fuerzas multiplicativas (ataque x defensa / media).
            maher_h = max(0.01, h_for * a_ag / mu)
            maher_a = max(0.01, a_for * h_ag / mu)
            # Medias por condicion: la muestra propia se encoge hacia la mezclada.
            hf_h, ha_h, hw_h = _ewma(history[r.home_team_id], now, decay, "H")
            af_a, aa_a, aw_a = _ewma(history[r.away_team_id], now, decay, "A")
            k = MIN_MATCHES / 2.0
            split_h_for = (hf_h + k * (h_for * mu_h / mu)) / (hw_h + k)
            split_h_ag = (ha_h + k * (h_ag * mu_a / mu)) / (hw_h + k)
            split_a_for = (af_a + k * (a_for * mu_a / mu)) / (aw_a + k)
            split_a_ag = (aa_a + k * (a_ag * mu_h / mu)) / (aw_a + k)
            m = meta[r.fixture_id]
            flag = m["flag"]
            new_venue = m["venue"] is None or m["venue"] not in venues_seen[r.home_team_id]
            out.append({
                "fixture_id": r.fixture_id, "t": now, "hg": r.home_goals, "ag": r.away_goals,
                "cur": (cur.lambda_home, cur.lambda_away),
                "pooled": (pooled_h, pooled_a),
                "maher": (maher_h, maher_a),
                "split": (max(0.01, (split_h_for + split_a_ag) / 2.0), max(0.01, (split_a_for + split_h_ag) / 2.0)),
                "strata": int(h_ok) + int(a_ok),
                "flag": flag,
                "true_neutral": bool(flag) and new_venue,
                "state": m["state"], "second_leg": m["second_leg"],
            })
        for r in batch:
            tp.update(r)
            history[r.home_team_id].append((r.starting_at, r.home_goals, r.away_goals, "H"))
            history[r.away_team_id].append((r.starting_at, r.away_goals, r.home_goals, "A"))
            lg_home += r.home_goals
            lg_away += r.away_goals
            lg_n += 1
            venue = meta[r.fixture_id]["venue"]
            if venue is not None:
                venues_seen[r.home_team_id].add(venue)
        i = j
    return out


def learn_multipliers(recs, base_key, half_life, by_strata=False, neutral="same", by_flag=False):
    """Multiplicador por partido m = goles_reales / goles_base en el pasado.

    ``neutral`` decide que partidos quedan SIN localia (no aprenden ni reciben
    multiplicador):
      same = aprende sin true_neutral pero se aplica a todos (ronda 1);
      nueva = bandera cruda + sede nunca usada antes por el local (true_neutral);
      bandera = todo lo que tenga la bandera cruda.
    ``by_flag``: multiplicadores separados para bandera True y el resto.
    """
    t = np.array([r["t"].timestamp() / 86400.0 for r in recs])
    hg = np.array([r["hg"] for r in recs], float)
    ag = np.array([r["ag"] for r in recs], float)
    bh = np.array([r[base_key][0] for r in recs])
    ba = np.array([r[base_key][1] for r in recs])
    tn = np.array([r["true_neutral"] for r in recs])
    raw = np.array([bool(r["flag"]) for r in recs])
    strata = np.array([r["strata"] if by_strata else 0 for r in recs]) + (10 * raw if by_flag else 0)
    excluded = raw if neutral == "bandera" else tn
    learn = ~excluded
    mh, ma = np.ones(len(recs)), np.ones(len(recs))
    for idx in range(len(recs)):
        mask = (t < t[idx]) & learn & (strata == strata[idx])
        if mask.sum() < BURN_IN:
            continue
        w = np.ones(mask.sum()) if half_life is None else np.exp(-math.log(2.0) / half_life * (t[idx] - t[mask]))
        mh[idx] = (hg[mask] * w).sum() / (bh[mask] * w).sum()
        ma[idx] = (ag[mask] * w).sum() / (ba[mask] * w).sum()
    if neutral != "same":
        mh[excluded] = ma[excluded] = 1.0
    return np.column_stack([bh * mh, ba * ma]), np.column_stack([mh, ma])


def markets(lams):
    """Probabilidades con la misma matriz que models.score_lines (max_goals=10, sin renormalizar)."""
    pmf = np.array([[poisson_pmf(k, float(l)) for k in range(MAX_GOALS + 1)] for l in lams.ravel()])
    ph, pa = pmf[0::2], pmf[1::2]
    mats = ph[:, :, None] * pa[:, None, :]
    gi, gj = np.meshgrid(np.arange(MAX_GOALS + 1), np.arange(MAX_GOALS + 1), indexing="ij")
    out = {
        "H": (mats * (gi > gj)).sum((1, 2)), "D": (mats * (gi == gj)).sum((1, 2)),
        "A": (mats * (gi < gj)).sum((1, 2)), "BTTS": (mats * ((gi > 0) & (gj > 0))).sum((1, 2)),
    }
    for line in TOTAL_LINES:
        out[f"O{line}"] = (mats * (gi + gj > line)).sum((1, 2))
    return out


def outcomes(recs):
    hg = np.array([r["hg"] for r in recs])
    ag = np.array([r["ag"] for r in recs])
    out = {"H": hg > ag, "D": hg == ag, "A": hg < ag, "BTTS": (hg > 0) & (ag > 0)}
    for line in TOTAL_LINES:
        out[f"O{line}"] = hg + ag > line
    return out


def _clip(p):
    return np.clip(p, 1e-9, 1 - 1e-9)


def ll_1x2(p, y):
    probs = np.column_stack([p["H"], p["D"], p["A"]])
    probs = probs / probs.sum(1, keepdims=True)
    won = np.argmax(np.column_stack([y["H"], y["D"], y["A"]]), 1)
    return -np.log(_clip(probs[np.arange(len(won)), won]))


def ll_bin(p, y):
    p = _clip(p)
    return -(y * np.log(p) + (~y) * np.log(1 - p))


def ece(p, y, bins=10):
    edges = np.linspace(0, 1, bins + 1)
    idx = np.clip(np.digitize(p, edges) - 1, 0, bins - 1)
    return float(sum(abs(p[idx == b].mean() - y[idx == b].mean()) * (idx == b).sum() for b in range(bins) if (idx == b).any()) / len(p))


def score(pred, y, mask):
    p = {k: v[mask] for k, v in pred.items()}
    o = {k: v[mask] for k, v in y.items()}
    return {
        "n": int(mask.sum()),
        "ll_1x2": float(ll_1x2(p, o).mean()),
        "ece_1x2": float(np.mean([ece(p[k], o[k]) for k in "HDA"])),
        "ll_tot": float(np.mean([ll_bin(p[f"O{l}"], o[f"O{l}"]).mean() for l in TOTAL_LINES])),
        "ece_tot": float(np.mean([ece(p[f"O{l}"], o[f"O{l}"]) for l in TOTAL_LINES])),
        "ll_btts": float(ll_bin(p["BTTS"], o["BTTS"]).mean()),
        "ece_btts": ece(p["BTTS"], o["BTTS"]),
        "pred_H": float(p["H"].mean()), "obs_H": float(o["H"].mean()),
        "pred_D": float(p["D"].mean()), "obs_D": float(o["D"].mean()),
        "pred_A": float(p["A"].mean()), "obs_A": float(o["A"].mean()),
        "pred_BTTS": float(p["BTTS"].mean()), "obs_BTTS": float(o["BTTS"].mean()),
        "pred_O2.5": float(p["O2.5"].mean()), "obs_O2.5": float(o["O2.5"].mean()),
    }


def boot_ci(a, b, n=5000, seed=7):
    rng = np.random.default_rng(seed)
    d = a - b
    idx = rng.integers(0, len(d), (n, len(d)))
    means = d[idx].mean(1)
    return float(d.mean()), float(np.percentile(means, 2.5)), float(np.percentile(means, 97.5))


def print_table(results):
    print(f"{'ventana':12} {'variante':22} {'n':>5} {'LL1X2':>7} {'ECE1X2':>7} {'LLtot':>7} {'ECEtot':>7} {'LLbtts':>7} {'ECEbtts':>7}  H pred/obs  D pred/obs  BTTS pred/obs O2.5 pred/obs")
    for w, block in results.items():
        for k, s in block.items():
            print(f"{w:12} {k:22} {s['n']:5d} {s['ll_1x2']:7.4f} {s['ece_1x2']:7.4f} {s['ll_tot']:7.4f} {s['ece_tot']:7.4f} {s['ll_btts']:7.4f} {s['ece_btts']:7.4f}  "
                  f"{s['pred_H']:.3f}/{s['obs_H']:.3f} {s['pred_D']:.3f}/{s['obs_D']:.3f} {s['pred_BTTS']:.3f}/{s['obs_BTTS']:.3f} {s['pred_O2.5']:.3f}/{s['obs_O2.5']:.3f}")
        print()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=None)
    args = parser.parse_args()

    conn = duckdb.connect(str(DB_PATH), read_only=True)
    rows, meta = load_rows(conn)
    recs = build_bases(rows, meta)
    t = np.array([r["t"] for r in recs])
    y = outcomes(recs)

    variants = {"actual": np.array([r["cur"] for r in recs])}
    multipliers = {}
    for hl_name, hl in HA_HALF_LIVES.items():
        for name, base, strata in [("mult", "cur", False), ("mult_estratos", "cur", True),
                                   ("mult_pooled", "pooled", False), ("mult_maher", "maher", False)]:
            key = f"{name}_{hl_name}"
            variants[key], multipliers[key] = learn_multipliers(recs, base, hl, by_strata=strata)
        # Traslado que conserva el total: lambda_h*g, lambda_a/g con g=sqrt(mh/ma).
        _, m = learn_multipliers(recs, "pooled", hl)
        g = np.sqrt(m[:, 0] / m[:, 1])
        bases = np.array([r["pooled"] for r in recs])
        variants[f"traslado_{hl_name}"] = np.column_stack([bases[:, 0] * g, bases[:, 1] / g])
    variants["local_visita"] = np.array([r["split"] for r in recs])

    # Ronda 2 (se agrego DESPUES de ver la ronda 1 en las ventanas de prueba,
    # porque la ronda 1 le aplicaba localia a las sedes neutrales): mismas
    # reglas, pero la seleccion en DEV solo compara estas variantes.
    round2 = {}
    for hl_name, hl in HA_HALF_LIVES.items():
        round2[f"r2_nueva_{hl_name}"] = learn_multipliers(recs, "pooled", hl, neutral="nueva")[0]
        round2[f"r2_bandera_{hl_name}"] = learn_multipliers(recs, "pooled", hl, neutral="bandera")[0]
        round2[f"r2_grupos_{hl_name}"] = learn_multipliers(recs, "pooled", hl, neutral="nueva", by_flag=True)[0]
        round2[f"r2_grupos_estr_{hl_name}"] = learn_multipliers(recs, "pooled", hl, neutral="nueva", by_flag=True, by_strata=True)[0]
    variants.update(round2)

    # Ronda 3 (tras ver que todas las de la ronda 2 fallan el ECE de 2016-21
    # por sobrestimar al local con muestra chica): UNA sola variante fijada de
    # antemano, sin seleccion. Corrige solo donde el sesgo esta medido: ambos
    # equipos sobre la muestra minima y sede no neutral; el resto queda como
    # hoy. Se contrasta ademas en PRE 2002-07, ventana nunca mirada.
    strata_arr = np.array([r["strata"] for r in recs])
    _, m3 = learn_multipliers(recs, "cur", None, by_strata=True, neutral="nueva")
    m3[strata_arr != 2] = 1.0
    variants["r3_ambos_exp"] = variants["actual"] * m3
    multipliers["r3_ambos_exp"] = m3
    round3 = {"r3_ambos_exp"}

    preds = {k: markets(v) for k, v in variants.items()}
    masks = {w: (t >= a) & (t < b) for w, (a, b) in WINDOWS.items()}

    # Paso 1: la ventana DEV elige, antes de ver las de prueba.
    dev = {k: score(p, y, masks["DEV 2007-16"]) for k, p in preds.items()}
    print_table({"DEV 2007-16": dev})
    def dev_key(k):
        return dev[k]["ll_1x2"] + (dev[k]["ll_tot"] + dev[k]["ll_btts"]) / 2

    chosen = min((k for k in dev if k != "actual" and k not in round2 and k not in round3), key=dev_key)
    chosen_r2 = min(round2, key=dev_key)
    print("Elegida en DEV, ronda 1:", chosen, "| ronda 2:", chosen_r2)

    # Paso 2: ventanas de prueba.
    results = {w: {k: score(p, y, masks[w]) for k, p in preds.items()} for w in TEST_WINDOWS}
    print_table(results)
    summary = {"chosen": chosen, "chosen_r2": chosen_r2, "dev": dev, "results": results, "boot": {}}
    test_mask = masks[TEST_WINDOWS[0]] | masks[TEST_WINDOWS[1]] | masks[TEST_WINDOWS[2]]
    cur = ll_1x2(preds["actual"], y)
    for k in preds:
        if k == "actual":
            continue
        d = ll_1x2(preds[k], y)
        summary["boot"][k] = {w: boot_ci(d[masks[w]], cur[masks[w]]) for w in TEST_WINDOWS}
        summary["boot"][k]["acumulado"] = boot_ci(d[test_mask], cur[test_mask])
        print(k, {w: tuple(round(x, 4) for x in v) for w, v in summary["boot"][k].items()})

    if chosen in multipliers:
        m = multipliers[chosen]
        print("multiplicadores medios de la elegida:",
              {w: (round(float(m[masks[w], 0].mean()), 3), round(float(m[masks[w], 1].mean()), 3)) for w in WINDOWS})

    # Ronda 3 en detalle.
    r3 = preds["r3_ambos_exp"]
    extra = {}
    both = strata_arr == 2
    tn_ = np.array([r["true_neutral"] for r in recs])
    no_ot = np.array([r["state"] == "FT" for r in recs])
    segs = {
        "PRE 2002-07": (t >= datetime(2002, 7, 1)) & (t < datetime(2007, 7, 1)),
        "DEV 2007-16": masks["DEV 2007-16"],
        **{w: masks[w] for w in TEST_WINDOWS},
        "T1a pre-covid": (t >= datetime(2016, 7, 1)) & (t < datetime(2020, 3, 10)),
        "T1b covid": (t >= datetime(2020, 3, 10)) & (t < datetime(2021, 7, 1)),
    }
    print("\nRonda 3 frente a actual")
    for name, g in segs.items():
        for label, gg in [("todos", g), ("ambos con muestra", g & both & ~tn_), ("solo 90'", g & no_ot)]:
            if gg.sum() < 20:
                continue
            a, b = score(preds["actual"], y, gg), score(r3, y, gg)
            ci = boot_ci(ll_1x2(r3, y)[gg], ll_1x2(preds["actual"], y)[gg])
            extra[f"{name}|{label}"] = {"actual": a, "r3": b, "boot": ci}
            print(f"{name:14} {label:18} n={a['n']:4} LL1X2 {a['ll_1x2']:.4f}->{b['ll_1x2']:.4f} ({ci[0]:+.4f} [{ci[1]:+.4f},{ci[2]:+.4f}]) ECE {a['ece_1x2']:.4f}->{b['ece_1x2']:.4f} "
                  f"LLtot {a['ll_tot']:.4f}->{b['ll_tot']:.4f} ECEtot {a['ece_tot']:.4f}->{b['ece_tot']:.4f} LLbtts {a['ll_btts']:.4f}->{b['ll_btts']:.4f} ECEbtts {a['ece_btts']:.4f}->{b['ece_btts']:.4f} "
                  f"H {a['pred_H']:.3f}->{b['pred_H']:.3f}/{a['obs_H']:.3f} D {a['pred_D']:.3f}->{b['pred_D']:.3f}/{a['obs_D']:.3f} A {a['pred_A']:.3f}->{b['pred_A']:.3f}/{a['obs_A']:.3f} BTTS {a['pred_BTTS']:.3f}->{b['pred_BTTS']:.3f}/{a['obs_BTTS']:.3f} O25 {a['pred_O2.5']:.3f}->{b['pred_O2.5']:.3f}/{a['obs_O2.5']:.3f}")
    pooled_tests = masks[TEST_WINDOWS[0]] | masks[TEST_WINDOWS[1]] | masks[TEST_WINDOWS[2]]
    print("acumulado pruebas r3:", boot_ci(ll_1x2(r3, y)[pooled_tests], ll_1x2(preds["actual"], y)[pooled_tests]))
    print("m medios r3 (ambos con muestra):", {n: (round(float(m3[g & both & ~tn_, 0].mean()), 3), round(float(m3[g & both & ~tn_, 1].mean()), 3)) for n, g in segs.items()})

    # Sede neutral real con el multiplicador puesto o sin el (ambos con muestra).
    forced = variants["actual"] * learn_multipliers(recs, "cur", None, by_strata=True, neutral="same")[1]
    pf = markets(forced)
    for name, g in {**{k: masks[k] for k in WINDOWS}}.items():
        gg = g & tn_ & both
        if gg.sum():
            a, b = score(preds["actual"], y, gg), score(pf, y, gg)
            print(f"neutral real, ambos con muestra {name:12} n={a['n']:3} sin m: LL {a['ll_1x2']:.4f} H {a['pred_H']:.3f}/{a['obs_H']:.3f} | con m: LL {b['ll_1x2']:.4f} H {b['pred_H']:.3f}")
    summary["r3"] = extra

    # Sedes: la bandera cruda frente a la sede neutral real.
    flag = np.array([bool(r["flag"]) for r in recs])
    null_flag = np.array([r["flag"] is None for r in recs])
    tn = np.array([r["true_neutral"] for r in recs])
    base = variants["actual"]
    hg = np.array([r["hg"] for r in recs], float)
    ag = np.array([r["ag"] for r in recs], float)
    groups = {"bandera False": ~flag & ~null_flag, "bandera NULL": null_flag,
              "bandera True, sede ya usada": flag & ~tn, "bandera True, sede nueva": tn}
    print("\nGrupo de sede: n, goles reales/base local y visita, H pred/obs")
    venue_table = {}
    for name, g in groups.items():
        venue_table[name] = {}
        for w in WINDOWS:
            gw = g & masks[w]
            venue_table[name][w] = {
                "n": int(gw.sum()),
                "m_home": float(hg[gw].sum() / base[gw, 0].sum()) if gw.any() else None,
                "m_away": float(ag[gw].sum() / base[gw, 1].sum()) if gw.any() else None,
                "pred_H": float(preds["actual"]["H"][gw].mean()) if gw.any() else None,
                "obs_H": float(y["H"][gw].mean()) if gw.any() else None,
            }
            print(f"{name:30} {w:12}", json.dumps({k: (round(v, 3) if isinstance(v, float) else v) for k, v in venue_table[name][w].items()}))
    summary["venues"] = venue_table

    if args.out:
        Path(args.out).write_text(json.dumps(summary, indent=2, default=str), encoding="utf-8")


if __name__ == "__main__":
    main()
