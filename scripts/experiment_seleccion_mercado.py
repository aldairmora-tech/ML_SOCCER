"""Experimento: ¿elegir las patas con ayuda del mercado rinde mejor que con el modelo solo?

scripts/experiment_factores_voleta.py mostro que el filtro actual infla la probabilidad: el modelo se pasa en las 27 ligas.
Aqui se cambia la regla que elige la pata. Usa las predicciones mensuales de picks_log/factores_voleta/, sin reentrenar.

Criterio escrito antes de correr:

Reglas, todas con cuota mediana de 2 casas o mas, lineas .5 y una pata por partido y familia (la mas cercana a 0.70):
  R0 actual: p modelo 0.62-0.85 y cuota >= 1/p.
  R1 mezcla: pm = (modelo + mercado) / 2, pm 0.62-0.85 y cuota >= 1/pm.
  R2 coincidencia: R0, y ademas mercado sin margen >= 0.62.
  R3 mercado manda: pm = 0.25 modelo + 0.75 mercado, pm 0.62-0.85 y cuota >= 1/pm.
Familias: goles_under, goles_over, ambos_no, tarjetas_under, corners_over, corners_under.

Metrica: ROI por pata a cuota mediana, 1u. Delta = ROI de la regla - ROI de R0, dentro de cada liga, ponderado por patas de la regla.
Ventanas: DEV 2021-07/2023-06 (solo se reporta), prueba 2023-07/2024-06, 2024-07/2025-06, 2025-07/2026-06. Tarjetas: prueba
2024-07/2025-06, 2025-07/2026-06, 2026-07/hoy, y DEV 2023-07/2024-06.

Una celda (regla x familia, 3 x 6 = 18) se aprueba solo si cumple todo:
  1. n>=300 patas de la regla en prueba y n>=50 por ventana.
  2. Delta positivo en las 3 ventanas.
  3. IC95 del bootstrap (2,000 repeticiones, por partido dentro de cada liga) del delta excluye el cero.
  4. Benjamini-Hochberg q<=0.10 sobre las celdas con muestra.
  5. Delta positivo en al menos 60% de las ligas con n>=20 en ambas reglas.

Tambien se reporta, sin decidir: ROI absoluto (ligas positivas y mediana), acierto, y calibracion de la probabilidad que usa la regla.
Mejorar a R0 no significa ganar dinero: una regla aprobada con ROI negativo solo pierde menos. Una combinada multiplica el margen.
No mide cuota jugada ni mejor casa. Cada liga se decide aparte al usar sus resultados; aqui se combinan deltas por poca muestra.

Uso:
    python -m scripts.experiment_seleccion_mercado
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import duckdb
import numpy as np
import pandas as pd

from scripts.experiment_factores_voleta import DB, DIR, FAMILIAS, W_NORMAL, W_TARJETAS, cuotas

REPO_ROOT = Path(__file__).resolve().parents[1]
OUT = REPO_ROOT / "picks_log" / "experiment_seleccion_mercado.json"
REPS = 2000
REGLAS = {"R1_mezcla": 0.5, "R2_coincidencia": None, "R3_mercado": 0.75}


def candidatas(pred: pd.DataFrame, q: pd.DataFrame) -> pd.DataFrame:
    """Todas las patas con cuota y modelo, sin filtrar."""
    tot = q[q.market_id.isin([67, 80, 255]) & q.linea.notna() & (q.linea % 1 == 0.5) & q.lado.isin(["over", "under"])]
    tot = tot.pivot_table(index=["fixture_id", "market_id", "linea"], columns="lado", values="cuota").dropna().reset_index()
    tot["mk_over"] = (1 / tot.over) / (1 / tot.over + 1 / tot.under)
    btts = q[(q.market_id == 14) & q.lado.isin(["yes", "no"])].pivot_table(index="fixture_id", columns="lado", values="cuota").dropna().to_dict("index")
    por_fx = {k: g for k, g in tot.groupby("fixture_id")}
    filas = []
    for r in pred.itertuples(index=False):
        goles = r.home_goals + r.away_goals
        base = (r.fixture_id, r.league_id, r.starting_at)
        g = por_fx.get(r.fixture_id)
        if g is not None:
            for x in g.itertuples(index=False):
                if x.market_id == 80 and x.linea in (2.5, 3.5):
                    filas.append(base + ("goles_under", x.linea, r.u25 if x.linea == 2.5 else r.u35, x.under, 1 - x.mk_over, float(goles < x.linea)))
                if x.market_id == 80 and x.linea in (1.5, 2.5):
                    filas.append(base + ("goles_over", x.linea, r.o15 if x.linea == 1.5 else 1 - r.u25, x.over, x.mk_over, float(goles > x.linea)))
                for market, campo, fam_o, fam_u in ((67, r.corners, "corners_over", "corners_under"), (255, r.tarjetas, None, "tarjetas_under")):
                    if x.market_id == market and isinstance(campo, dict) and str(x.linea) in campo["over"]:
                        po = campo["over"][str(x.linea)]
                        if fam_o:
                            filas.append(base + (fam_o, x.linea, po, x.over, x.mk_over, float(campo["real"] > x.linea)))
                        filas.append(base + (fam_u, x.linea, 1 - po, x.under, 1 - x.mk_over, float(campo["real"] < x.linea)))
        b = btts.get(r.fixture_id)
        if b:
            mk = (1 / b["no"]) / (1 / b["no"] + 1 / b["yes"])
            filas.append(base + ("ambos_no", None, r.btts_no, b["no"], mk, float(r.home_goals == 0 or r.away_goals == 0)))
    return pd.DataFrame(filas, columns=["fixture_id", "league_id", "starting_at", "familia", "linea", "p", "cuota", "mk", "hit"])


def elegir(c: pd.DataFrame, regla: str) -> pd.DataFrame:
    if regla == "R0":
        pu = c.p
        ok = c.p.between(0.62, 0.85) & (c.cuota >= 1 / c.p)
    elif regla == "R2_coincidencia":
        pu = c.p
        ok = c.p.between(0.62, 0.85) & (c.cuota >= 1 / c.p) & (c.mk >= 0.62)
    else:
        w = REGLAS[regla]
        pu = (1 - w) * c.p + w * c.mk
        ok = pu.between(0.62, 0.85) & (c.cuota >= 1 / pu)
    s = c[ok].assign(pu=pu[ok])
    s["d"] = (s.pu - 0.70).abs()
    s = s.sort_values("d").drop_duplicates(["fixture_id", "familia"]).drop(columns="d")
    s["roi"] = s.hit * s.cuota - 1
    return s


def between(df: pd.DataFrame, w: tuple[str, str]) -> pd.DataFrame:
    return df[(df.starting_at >= w[0]) & (df.starting_at < w[1])]


def delta(a: pd.DataFrame, b: pd.DataFrame) -> tuple[float | None, int]:
    suma, peso = 0.0, 0
    for lid, g in a.groupby("league_id"):
        h = b[b.league_id == lid]
        if len(h):
            suma += len(g) * (g.roi.mean() - h.roi.mean())
            peso += len(g)
    return (suma / peso, peso) if peso else (None, 0)


def evaluar(c: pd.DataFrame, regla: str, familia: str, seed: int) -> dict:
    fam = c[c.familia == familia]
    a, b = elegir(fam, regla), elegir(fam, "R0")
    w = W_TARJETAS if familia == "tarjetas_under" else W_NORMAL
    ventanas = [dict(zip(("delta", "n"), delta(between(a, x), between(b, x)))) for x in w["tests"]]
    rango = lambda d: d[(d.starting_at >= w["tests"][0][0]) & (d.starting_at < w["tests"][-1][1])]
    ta, tb = rango(a), rango(b)
    dlt, n = delta(ta, tb)
    dev, dev_n = delta(between(a, w["dev"]), between(b, w["dev"]))
    res = {"regla": regla, "familia": familia, "dev": dev, "dev_n": dev_n, "ventanas": ventanas, "delta": dlt, "n": n, "n_r0": len(tb),
           "tiene_muestra": n >= 300 and all(v["n"] >= 50 for v in ventanas)}
    if dlt is None:
        return {**res, "ic95": None, "p": None}
    rng = np.random.default_rng(seed)
    partes = [(g.roi.to_numpy(), tb[tb.league_id == lid].roi.to_numpy()) for lid, g in ta.groupby("league_id") if (tb.league_id == lid).any()]
    boot = np.empty(REPS)
    for i in range(REPS):
        s, peso = 0.0, 0
        for x, y in partes:
            s += len(x) * (rng.choice(x, len(x)).mean() - rng.choice(y, len(y)).mean())
            peso += len(x)
        boot[i] = s / peso
    ic = [float(np.percentile(boot, 2.5)), float(np.percentile(boot, 97.5))]
    p = float(math.erfc(abs(dlt) / (float(boot.std()) or 1e-9) / math.sqrt(2)))
    por_liga = {}
    for lid, g in ta.groupby("league_id"):
        h = tb[tb.league_id == lid]
        if len(g) >= 20 and len(h) >= 20:
            por_liga[int(lid)] = {"n": len(g), "roi": round(float(g.roi.mean()), 4), "roi_r0": round(float(h.roi.mean()), 4)}
    positivas = sum(v["roi"] > v["roi_r0"] for v in por_liga.values())
    return {**res, "ic95": ic, "p": p, "por_liga": por_liga, "ligas_mejor": positivas, "ligas": len(por_liga),
            "ligas_roi_positivo": sum(v["roi"] > 0 for v in por_liga.values()), "roi_mediano": float(np.median([v["roi"] for v in por_liga.values()])) if por_liga else None,
            "roi_mediano_r0": float(np.median([v["roi_r0"] for v in por_liga.values()])) if por_liga else None,
            "acierto": float(ta.hit.mean()), "acierto_r0": float(tb.hit.mean()), "p_usada": float(ta.pu.mean()), "p_usada_r0": float(tb.pu.mean()), "p_mercado": float(ta.mk.mean()),
            "c_signo": all(v["delta"] is not None and v["delta"] > 0 for v in ventanas), "c_ic": ic[0] > 0, "c_ligas": bool(por_liga) and positivas / len(por_liga) >= 0.6}


def main() -> None:
    conn = duckdb.connect(str(DB), read_only=True)
    pred = pd.concat([pd.DataFrame(json.loads(p.read_text(encoding="utf-8"))) for p in sorted(DIR.glob("*.json"))], ignore_index=True)
    pred["starting_at"] = pd.to_datetime(pred.starting_at)
    pred["corners"] = pred.corners.where(pred.corners.notna(), None)
    pred["tarjetas"] = pred.tarjetas.where(pred.tarjetas.notna(), None)
    c = candidatas(pred, cuotas(conn, ",".join(map(str, sorted(pred.league_id.unique())))))
    celdas = [evaluar(c, r, f, seed=100 * i + j) for i, r in enumerate(REGLAS) for j, f in enumerate(FAMILIAS)]
    con = sorted([x for x in celdas if x["tiene_muestra"] and x["p"] is not None], key=lambda x: x["p"])
    corte = 0
    for i, x in enumerate(con, 1):
        if x["p"] <= 0.10 * i / len(con):
            corte = i
    for i, x in enumerate(con, 1):
        x["bh"] = i <= corte
    for x in celdas:
        x["aprobada"] = bool(x.get("bh") and x.get("c_signo") and x.get("c_ic") and x.get("c_ligas"))
    OUT.write_text(json.dumps({"criterio": "ver docstring", "celdas": celdas}, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    print(f"celdas con muestra {len(con)} de {len(celdas)}; aprobadas {sum(x['aprobada'] for x in celdas)}; pasan BH {corte}")
    for x in celdas:
        if x["delta"] is None:
            print(x["regla"], x["familia"], "sin datos")
            continue
        v = " ".join(f"{w['delta']:+.3f}({w['n']})" if w["delta"] is not None else "-" for w in x["ventanas"])
        print(f"{x['regla']:16} {x['familia']:15} dev {x['dev'] if x['dev'] is None else round(x['dev'], 3)} | {v} | delta {x['delta']:+.3f} ic [{x['ic95'][0]:+.3f},{x['ic95'][1]:+.3f}] p {x['p']:.4f} n {x['n']}/{x['n_r0']} "
              f"ligas {x['ligas_mejor']}/{x['ligas']} roi+ {x['ligas_roi_positivo']} roi med {x['roi_mediano']} vs {x['roi_mediano_r0']} hit {x['acierto']:.3f}/{x['acierto_r0']:.3f} pu {x['p_usada']:.3f}/{x['p_usada_r0']:.3f}"
              + (" MUESTRA" if x["tiene_muestra"] else "") + (" APROBADA" if x["aprobada"] else ""))


if __name__ == "__main__":
    main()
