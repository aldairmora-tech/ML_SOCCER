"""Experimento: como armar combinadas por liga y cuanto creerle a la probabilidad de cada pata.

Nunca se habian medido combinadas completas: los experimentos previos miden patas sueltas. Usa las predicciones mensuales de
picks_log/factores_voleta/ (sin mirar el futuro) y las cuotas medianas de la base.

Criterio escrito antes de correr:

Parte A, probabilidad realista de la pata. Cada metodo se ajusta solo con partidos anteriores a la ventana que predice:
  C0 modelo crudo.
  C1 recalibracion logistica de logit(modelo) por familia.
  C2 C1 mas un desvio por liga, encogido hacia cero con 200 patas de pseudo-muestra.
  C3 mezcla fija 0.25 modelo + 0.75 mercado.
  C4 logistica por familia sobre logit(modelo) y logit(mercado).
Poblacion: patas con cuota y C0 entre 0.62 y 0.85, que es de donde sale hoy una voleta. Metricas: log-loss y sesgo (media de p - acierto).
Un metodo reemplaza a C0 si baja log-loss en las 3 ventanas de prueba y su sesgo absoluto queda bajo 2 puntos en las 3. Entre varios, el de
menor log-loss. Corrige la probabilidad que se le muestra al usuario; no promete ganancia.

Parte B, reglas para armar combinadas. Por liga y dia de Lima, una pata por partido, 2 o 3 patas, cuota total 1.80-3.00, hasta 2 voletas sin repetir partido:
  V0 actual: modelo 0.62-0.85 y cuota >= 1/modelo.
  V1 coincidencia: modelo y mercado >= 0.62, sin cuota minima.
  V2 realista: probabilidad del mejor metodo de la parte A >= 0.62, sin cuota minima; ordena por esa probabilidad.
  V3 perfil de liga: V2, solo familias de la liga con acierto real >= mercado y ROI > -5% en las ventanas anteriores (n>=60), aprendido sin mirar el futuro.
  V4 V0 por liga: V0, solo familias de la liga cuyas patas V0 tuvieron ROI > -5% en las ventanas anteriores (n>=60). Agregada tras ver la primera corrida
     y una tabla de V0 por liga, asi que no es una prueba limpia aunque aprende solo del pasado.
Metrica: ROI de la voleta a cuota mediana, 1u. Delta = ROI de la regla - ROI de V0. Ventanas iguales a los experimentos previos:
prueba 2023-07/2024-06, 2024-07/2025-06, 2025-07/2026-06. Tarjetas tiene poca cuota antes de 2024: se reporta el total igual.

Una regla se aprueba solo si cumple todo: n>=300 voletas en prueba y n>=50 por ventana, delta positivo en las 3, IC95 del bootstrap
(2,000 repeticiones por dia) excluye el cero, y Benjamini-Hochberg q<=0.10 entre las 3 reglas. Subir el acierto sin subir el ROI no aprueba:
se reporta aparte como preferencia de riesgo. Mejorar a V0 no significa ganar dinero.

Correccion tras la primera corrida: C1, C2 y C4 se entrenaban solo con modelo 0.62-0.85 y V2 los aplicaba fuera de ese rango. En ambos_no daba 67% con acierto
real de 46%. Ahora entrenan con modelo o mercado entre 0.40 y 0.90 y la poblacion de medicion de la parte A no cambia. La primera corrida no aprobo ninguna regla.

Parte C, perfil por liga y familia, para el dossier. Descriptivo: da acierto, mercado, modelo y ROI por ventana, y una etiqueta con la misma
regla de V3 calculada con todo el historial. No es una regla validada salvo que V3 se apruebe.

Uso:
    python -m scripts.experiment_combinadas_liga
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
from sklearn.linear_model import LogisticRegression

from scripts.experiment_factores_voleta import DB, DIR, cuotas
from scripts.experiment_seleccion_mercado import candidatas

REPO_ROOT = Path(__file__).resolve().parents[1]
CACHE = REPO_ROOT / "picks_log" / "factores_voleta" / "_candidatas.parquet"
OUT = REPO_ROOT / "picks_log" / "experiment_combinadas_liga.json"
PERFIL = REPO_ROOT / "picks_log" / "perfil_ligas_voleta.json"
VENTANAS = [("2023-07-01", "2024-07-01"), ("2024-07-01", "2025-07-01"), ("2025-07-01", "2026-07-01")]
APOYO = ("2026-07-01", "2027-07-01")
REPS = 2000
SHRINK = 200.0
MIN_PERFIL = 60
ROI_PISO = -0.05


def cargar() -> pd.DataFrame:
    if CACHE.exists():
        return pd.read_parquet(CACHE)
    conn = duckdb.connect(str(DB), read_only=True)
    pred = pd.concat([pd.DataFrame(json.loads(p.read_text(encoding="utf-8"))) for p in sorted(DIR.glob("*.json"))], ignore_index=True)
    pred["starting_at"] = pd.to_datetime(pred.starting_at)
    pred["corners"] = pred.corners.where(pred.corners.notna(), None)
    pred["tarjetas"] = pred.tarjetas.where(pred.tarjetas.notna(), None)
    c = candidatas(pred, cuotas(conn, ",".join(map(str, sorted(pred.league_id.unique())))))
    c = c[(c.p > 0.01) & (c.p < 0.99) & (c.mk > 0.01) & (c.mk < 0.99)].copy()
    c["dia"] = (c.starting_at - pd.Timedelta(hours=5)).dt.date.astype(str)
    c.to_parquet(CACHE)
    return c


def logit(p):
    p = np.clip(np.asarray(p, dtype=float), 1e-4, 1 - 1e-4)
    return np.log(p / (1 - p))


def inv(x):
    return 1 / (1 + np.exp(-x))


def ajustar_predecir(train: pd.DataFrame, test: pd.DataFrame) -> pd.DataFrame:
    """Probabilidades C1..C4 para `test`, ajustadas solo con `train`, por familia."""
    out = test[["p", "mk"]].copy()
    out["C0"], out["C3"] = test.p, 0.25 * test.p + 0.75 * test.mk
    out["C1"], out["C2"], out["C4"] = test.p, test.p, 0.25 * test.p + 0.75 * test.mk
    for fam, te in test.groupby("familia"):
        tr = train[train.familia == fam]
        if len(tr) < 200 or tr.hit.nunique() < 2:
            continue
        m1 = LogisticRegression(C=1e6).fit(logit(tr.p).reshape(-1, 1), tr.hit)
        z_te = m1.decision_function(logit(te.p).reshape(-1, 1))
        out.loc[te.index, "C1"] = inv(z_te)
        z_tr = m1.decision_function(logit(tr.p).reshape(-1, 1))
        res = pd.DataFrame({"league_id": tr.league_id.to_numpy(), "r": tr.hit.to_numpy() - inv(z_tr), "v": inv(z_tr) * (1 - inv(z_tr))})
        g = res.groupby("league_id").agg(s=("r", "sum"), v=("v", "sum"), n=("r", "size"))
        desvio = (g.s / (g.v + SHRINK * 0.22)).to_dict()  # paso de Newton en el logit, encogido por liga
        out.loc[te.index, "C2"] = inv(z_te + te.league_id.map(desvio).fillna(0).to_numpy())
        m4 = LogisticRegression(C=1e6).fit(np.c_[logit(tr.p), logit(tr.mk)], tr.hit)
        out.loc[te.index, "C4"] = m4.predict_proba(np.c_[logit(te.p), logit(te.mk)])[:, 1]
    return out[["C0", "C1", "C2", "C3", "C4"]]


def seleccion_actual(c: pd.DataFrame) -> pd.Series:
    return c.p.between(0.62, 0.85)


def poblacion_ajuste(c: pd.DataFrame) -> pd.Series:
    return c.p.between(0.40, 0.90) | c.mk.between(0.40, 0.90)


def calibrar_por_ventana(c: pd.DataFrame) -> pd.DataFrame:
    """Une las probabilidades fuera de muestra de cada ventana (prueba y apoyo). Antes de la primera prueba queda sin metodo."""
    partes = []
    for w in VENTANAS + [APOYO]:
        tr = c[(c.starting_at < w[0]) & poblacion_ajuste(c)]
        te = c[(c.starting_at >= w[0]) & (c.starting_at < w[1])]
        if len(te):
            partes.append(c.loc[te.index].join(ajustar_predecir(tr, te)))
    return pd.concat(partes)


def parte_a(d: pd.DataFrame) -> dict:
    res = {}
    pob = d[seleccion_actual(d)]
    for met in ["C0", "C1", "C2", "C3", "C4"]:
        filas = []
        for w in VENTANAS:
            x = pob[(pob.starting_at >= w[0]) & (pob.starting_at < w[1])]
            p = np.clip(x[met].to_numpy(), 1e-4, 1 - 1e-4)
            ll = -np.mean(x.hit * np.log(p) + (1 - x.hit) * np.log(1 - p))
            filas.append({"n": len(x), "logloss": float(ll), "sesgo": float((p - x.hit).mean())})
        res[met] = filas
    base = res["C0"]
    pasan = [m for m in ("C1", "C2", "C3", "C4")
             if all(a["logloss"] < b["logloss"] and abs(a["sesgo"]) < 0.02 for a, b in zip(res[m], base))]
    elegido = min(pasan, key=lambda m: sum(f["logloss"] for f in res[m])) if pasan else "C0"
    return {"metodos": res, "pasan": pasan, "elegido": elegido}


def perfil_previo(hist: pd.DataFrame) -> set[tuple[int, str]]:
    """Familias de cada liga que V3 acepta, solo con datos anteriores."""
    ok = set()
    x = hist[(hist.mk >= 0.62) | (hist.p >= 0.62)]
    x = x.assign(roi=x.hit * x.cuota - 1)
    for (lid, fam), g in x.groupby(["league_id", "familia"]):
        if len(g) >= MIN_PERFIL and g.hit.mean() >= g.mk.mean() and g.roi.mean() > ROI_PISO:
            ok.add((int(lid), fam))
    return ok


def perfil_v0(hist: pd.DataFrame) -> set[tuple[int, str]]:
    x = hist[hist.p.between(0.62, 0.85) & (hist.cuota >= 1 / hist.p)]
    x = x.assign(roi=x.hit * x.cuota - 1)
    ok = set()
    for (lid, fam), g in x.groupby(["league_id", "familia"]):
        if len(g) >= MIN_PERFIL and g.roi.mean() > ROI_PISO:
            ok.add((int(lid), fam))
    return ok


def por_ventana_filtrado(s: pd.DataFrame, c_hist: pd.DataFrame, fn) -> pd.DataFrame:
    partes = []
    for w in VENTANAS + [APOYO]:
        te = s[(s.starting_at >= w[0]) & (s.starting_at < w[1])]
        ok = fn(c_hist[c_hist.starting_at < w[0]])
        partes.append(te[[(int(a), b) in ok for a, b in zip(te.league_id, te.familia)]])
    return pd.concat(partes)


def elegir_patas(d: pd.DataFrame, regla: str, met: str, c_hist: pd.DataFrame) -> pd.DataFrame:
    if regla in ("V0", "V4"):
        s = d[d.p.between(0.62, 0.85) & (d.cuota >= 1 / d.p)].assign(score=lambda x: -(x.p - 0.70).abs())
        if regla == "V4":
            s = por_ventana_filtrado(s, c_hist, perfil_v0)
    elif regla == "V1":
        s = d[d.p.between(0.62, 0.85) & d.mk.between(0.62, 0.85)].assign(score=lambda x: (x.p + x.mk) / 2)
    else:
        s = d[d[met].between(0.62, 0.85)].assign(score=lambda x: x[met])
        if regla == "V3":
            s = por_ventana_filtrado(s, c_hist, perfil_previo)
    return s[(s.cuota > 1.15)]


def armar(s: pd.DataFrame) -> pd.DataFrame:
    """Voletas por liga y dia. Toma la mejor pata de cada partido y arma de 2 o 3, sin repetir partido."""
    filas = []
    s = s.sort_values("score", ascending=False).drop_duplicates("fixture_id")
    for (lid, dia), g in s.groupby(["league_id", "dia"]):
        libres = list(g.itertuples(index=False))
        hechas = 0
        while hechas < 2 and len(libres) >= 2:
            elegida = None
            for tam in (2, 3):
                if len(libres) >= tam:
                    patas = libres[:tam]
                    total = float(np.prod([x.cuota for x in patas]))
                    if 1.80 <= total <= 3.00:
                        elegida = patas
                        break
            if elegida is None:
                libres = libres[1:]
                continue
            gana = all(x.hit == 1 for x in elegida)
            filas.append({"league_id": lid, "dia": dia, "starting_at": elegida[0].starting_at, "n_patas": len(elegida), "cuota": total,
                          "gana": float(gana), "roi": total * gana - 1, "p_mercado": float(np.prod([x.mk for x in elegida]))})
            usados = {x.fixture_id for x in elegida}
            libres = [x for x in libres if x.fixture_id not in usados]
            hechas += 1
    return pd.DataFrame(filas)


def parte_b(d: pd.DataFrame, met: str, c_all: pd.DataFrame) -> dict:
    v = {r: armar(elegir_patas(d, r, met, c_all)) for r in ("V0", "V1", "V2", "V3", "V4")}
    base = v["V0"]
    res = {}
    for r, x in v.items():
        ventanas = []
        for w in VENTANAS:
            a = x[(x.starting_at >= w[0]) & (x.starting_at < w[1])]
            b = base[(base.starting_at >= w[0]) & (base.starting_at < w[1])]
            ventanas.append({"n": len(a), "acierto": float(a.gana.mean()), "roi": float(a.roi.mean()), "delta": float(a.roi.mean() - b.roi.mean()),
                             "p_mercado": float(a.p_mercado.mean()), "cuota": float(a.cuota.mean())})
        ap = x[x.starting_at >= APOYO[0]]
        res[r] = {"ventanas": ventanas, "apoyo": {"n": len(ap), "acierto": float(ap.gana.mean()) if len(ap) else None, "roi": float(ap.roi.mean()) if len(ap) else None}}
        if r == "V0":
            continue
        rng = np.random.default_rng(7)
        rango = lambda t: t[(t.starting_at >= VENTANAS[0][0]) & (t.starting_at < VENTANAS[-1][1])]
        ta, tb = rango(x), rango(base)
        dias = sorted(set(ta.dia) | set(tb.dia))
        ga, gb = {k: g.roi.to_numpy() for k, g in ta.groupby("dia")}, {k: g.roi.to_numpy() for k, g in tb.groupby("dia")}
        boot = np.empty(REPS)
        for i in range(REPS):
            elegidos = rng.choice(len(dias), len(dias))
            aa = np.concatenate([ga.get(dias[k], np.empty(0)) for k in elegidos])
            bb = np.concatenate([gb.get(dias[k], np.empty(0)) for k in elegidos])
            boot[i] = aa.mean() - bb.mean()
        dlt = float(ta.roi.mean() - tb.roi.mean())
        res[r].update({"delta": dlt, "ic95": [float(np.percentile(boot, 2.5)), float(np.percentile(boot, 97.5))], "n": len(ta),
                       "p": float(math.erfc(abs(dlt) / (float(boot.std()) or 1e-9) / math.sqrt(2)))})
    orden = sorted(("V1", "V2", "V3", "V4"), key=lambda r: res[r]["p"])
    corte = 0
    for i, r in enumerate(orden, 1):
        if res[r]["p"] <= 0.10 * i / 4:
            corte = i
    for i, r in enumerate(orden, 1):
        x = res[r]
        x["aprobada"] = bool(i <= corte and x["n"] >= 300 and all(w["n"] >= 50 and w["delta"] > 0 for w in x["ventanas"]) and x["ic95"][0] > 0)
    return res


def parte_c(c: pd.DataFrame, d: pd.DataFrame, met: str) -> dict:
    """Perfil por liga y familia."""
    nombres = dict(duckdb.connect(str(DB), read_only=True).execute("SELECT league_id, name FROM leagues").fetchall())
    # misma poblacion de la que hoy sale una voleta (V0)
    x = c[c.p.between(0.62, 0.85) & (c.cuota >= 1 / c.p)].copy()
    x["roi"] = x.hit * x.cuota - 1
    salida: dict = {}
    # factor de correccion vigente: se ajusta con todo lo jugado, para aplicarlo a partidos nuevos
    pob = c[poblacion_ajuste(c)]
    coef = {}
    for fam, tr in pob.groupby("familia"):
        if len(tr) >= 200 and tr.hit.nunique() == 2:
            m = LogisticRegression(C=1e6).fit(np.c_[logit(tr.p), logit(tr.mk)], tr.hit)
            coef[fam] = {"intercepto": float(m.intercept_[0]), "modelo": float(m.coef_[0][0]), "mercado": float(m.coef_[0][1]), "n": len(tr)}
    for (lid, fam), g in x.groupby(["league_id", "familia"]):
        filas = {}
        for w in VENTANAS + [APOYO]:
            t = g[(g.starting_at >= w[0]) & (g.starting_at < w[1])]
            filas[w[0][:4]] = {"n": len(t), "acierto": round(float(t.hit.mean()), 3) if len(t) else None, "mercado": round(float(t.mk.mean()), 3) if len(t) else None,
                               "modelo": round(float(t.p.mean()), 3) if len(t) else None, "roi": round(float(t.roi.mean()), 3) if len(t) else None}
        apta = len(g) >= MIN_PERFIL and g.roi.mean() > ROI_PISO
        salida.setdefault(str(int(lid)), {"liga": nombres.get(int(lid)), "familias": {}})["familias"][fam] = {
            "n": len(g), "acierto": round(float(g.hit.mean()), 3), "mercado": round(float(g.mk.mean()), 3), "modelo": round(float(g.p.mean()), 3),
            "roi": round(float(g.roi.mean()), 3), "etiqueta": "a_favor" if apta else ("poca_muestra" if len(g) < MIN_PERFIL else "en_contra"), "por_ventana": filas,
        }
    return {"metodo_probabilidad": met, "coeficientes_c4": coef, "ligas": salida}


def main() -> None:
    c = cargar()
    print(f"candidatas: {len(c):,} patas, {c.league_id.nunique()} ligas, {c.starting_at.min()} a {c.starting_at.max()}", flush=True)
    d = calibrar_por_ventana(c)
    a = parte_a(d)
    print("Parte A", a["pasan"], "elegido", a["elegido"])
    for m, filas in a["metodos"].items():
        print(f"  {m}: " + " | ".join(f"n={f['n']} ll={f['logloss']:.4f} sesgo={f['sesgo']:+.3f}" for f in filas))
    met = a["elegido"]
    b = parte_b(d, met, c)
    print("Parte B")
    for r, x in b.items():
        print(f"  {r}: " + " | ".join(f"n={w['n']} acierto={w['acierto']:.1%} roi={w['roi']:+.1%} delta={w['delta']:+.1%} pm={w['p_mercado']:.1%} cuota={w['cuota']:.2f}" for w in x["ventanas"]))
        print(f"      apoyo {x['apoyo']}  " + (f"delta={x['delta']:+.3f} ic={x['ic95']} aprobada={x['aprobada']}" if r != "V0" else ""))
    OUT.write_text(json.dumps({"criterio": "ver docstring", "parte_a": a, "parte_b": b}, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    perfil = parte_c(c, d, met)
    PERFIL.write_text(json.dumps(perfil, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    print("Guardado", OUT.name, PERFIL.name, "ligas", len(perfil["ligas"]))


if __name__ == "__main__":
    main()
