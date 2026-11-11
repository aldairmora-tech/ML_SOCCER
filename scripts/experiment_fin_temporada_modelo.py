"""Experimento: ¿el modelo de produccion, que no ve la motivacion, falla en las rondas finales?

Sigue a scripts/experiment_fin_temporada.py, que no encontro residuo contra el mercado. Cada liga se mide y
se decide por separado. No hay numeros agregados entre ligas.

Criterio escrito antes de correr el modelo:

Prediccion. El modelo de produccion de cada liga (manifest + builders de LEAGUE_REGISTRY, mismo codigo que
scripts/backtest_historical_roi_v1.py). Por cada etapa de liga con al menos 10 rondas distintas se entrena
solo con partidos anteriores a la ronda T-7 y se predicen las rondas T-7 a T. Asi un modelo no queda viejo
solo en el grupo final: FINAL y CERCA salen del mismo corte. MLS queda fuera porque la API no da rondas.

Grupos: FINAL = rondas T-2 a T. CERCA = rondas T-7 a T-3. Delta = residuo medio FINAL - residuo medio CERCA.

Metricas y signo fijado por la hipotesis:
  goles: goles reales - lambda local - lambda visita. Esperado positivo (mas goles de lo que dice el modelo).
  under35: acierto de menos de 3.5 - P(modelo). Esperado negativo (es la pata que mas usan las voletas).
  tarjetas: tarjetas reales - media del modelo. Esperado negativo.
  corners: corners reales - media del modelo. Sin direccion previa en los datos: signo de DEV.

Ventanas: DEV 2021-07/2023-06. Prueba 2023-07/2024-06, 2024-07/2025-06, 2025-07/2026-06.

Una celda (liga x metrica) se aprueba solo si cumple todo:
  1. n>=5 en FINAL por ventana y n>=30 sumando las 3.
  2. Delta con el signo esperado en las 3 ventanas.
  3. IC95 del bootstrap por partido (2,000 repeticiones) del delta en las 3 ventanas excluye el cero.
  4. Benjamini-Hochberg q<=0.10 sobre todas las celdas con muestra.

Aprobar solo diria que el modelo falla ahi. No probaria ganancia, porque el mercado ya cobra el efecto.
Por eso se agrega, descriptivo y sin decidir nada, para under35: residuo del mercado, brecha modelo - mercado
y ROI de las patas que pasarian el filtro de voletas (p 0.62-0.85 y cuota >= 1/p), a cuota mediana.

Uso:
    python -m scripts.experiment_fin_temporada_modelo --predecir [--ligas 648,651]
    python -m scripts.experiment_fin_temporada_modelo --analizar
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import duckdb
import numpy as np
import pandas as pd

from models.baselines import build_score_matrix
from models.count_dispersion import estimate_alpha_method_of_moments
from models.count_model import CountModel
from scripts.backtest_historical_roi_v1 import predict_goals_test
from scripts.clean_league_data import load_clean_fixtures
from scripts.predict_per_league import LEAGUE_REGISTRY, load_manifest
from scripts.train_goals_single_league import to_target_rows

REPO_ROOT = Path(__file__).resolve().parents[1]
RONDAS = REPO_ROOT / "picks_log" / "rondas_historicas.json"
DIR = REPO_ROOT / "picks_log" / "fin_temporada_modelo"
OUT = REPO_ROOT / "picks_log" / "experiment_fin_temporada_modelo.json"
START = "2021-07-01"
REPS = 2000
DEV = ("2021-07-01", "2023-07-01")
TESTS = [("2023-07-01", "2024-07-01"), ("2024-07-01", "2025-07-01"), ("2025-07-01", "2026-07-01")]
SIGNOS = {"goles": 1, "under35": -1, "tarjetas": -1, "corners": None}


def etapas_de_liga(store: dict, league_id: int) -> list[pd.DataFrame]:
    filas = []
    for sid, s in store["temporadas"].items():
        if s["league_id"] != league_id:
            continue
        for fid, (etapa, grupo, ronda, total) in s["fixtures"].items():
            filas.append((int(fid), int(sid), etapa, ronda, total))
    if not filas:
        return []
    df = pd.DataFrame(filas, columns=["fixture_id", "season_id", "etapa", "ronda", "total"])
    salida = []
    for _, g in df.groupby(["season_id", "etapa"]):
        if g.ronda.nunique() >= 10:
            salida.append(g)
    return salida


def predecir_conteo(rows, train_ids: set, test_ids: set, feature_names: tuple) -> dict[int, float]:
    train = [r for r in rows if r.fixture_id in train_ids]
    test = [r for r in rows if r.fixture_id in test_ids]
    if len(train) < 100 or not test:
        return {}
    model = CountModel(feature_names)
    model.fit(train)
    mus = model.predict_batch([r.features for r in test])
    por: dict = defaultdict(dict)
    for r, mu in zip(test, mus):
        por[r.fixture_id]["home" if r.is_home else "away"] = (float(mu), float(r.value))
    return {f: (v["home"][0] + v["away"][0], v["home"][1] + v["away"][1]) for f, v in por.items() if len(v) == 2}


def predecir_liga(conn, league_id: int, store: dict) -> list[dict]:
    manifest = load_manifest(league_id)
    reg = LEAGUE_REGISTRY[league_id]
    dw = manifest["data_window"]
    ahora = datetime.now()
    df = load_clean_fixtures(conn, league_id=league_id, min_season=dw["min_season"], exclude_seasons=dw["excluded_seasons"], as_of=ahora)
    target = sorted(to_target_rows(df), key=lambda r: (r.starting_at, r.fixture_id))
    por_id = {r.fixture_id: r for r in target}
    corners_rows = reg["corners_builder"](conn, target, league_id, None)
    cards_rows = reg["cards_builder"](conn, target, league_id, None, None)
    corners_names = tuple(manifest["markets"]["corners"]["feature_names"])
    cards_names = tuple(manifest["markets"]["cards"]["feature_names"])

    salida = []
    for g in etapas_de_liga(store, league_id):
        t_max = int(g.total.iloc[0])
        tramo = g[g.ronda >= t_max - 7]
        tramo = tramo[tramo.fixture_id.isin(por_id)]
        if tramo.empty:
            continue
        cuando = [por_id[f].starting_at for f in tramo.fixture_id]
        if max(cuando) < datetime.fromisoformat(START):
            continue
        # Corte: justo antes del primer partido de la ronda T-7, con el calendario habitual de esa ronda.
        primeros = [por_id[f].starting_at for f in tramo[tramo.ronda == t_max - 7].fixture_id] or cuando
        corte = sorted(primeros)[len(primeros) // 2] - timedelta(days=4)
        train = [r for r in target if r.starting_at <= corte]
        test = [por_id[f] for f in tramo.fixture_id if por_id[f].starting_at > corte]
        if len(train) < 50 or len(test) < 10:
            continue
        preds = predict_goals_test(conn, league_id, manifest, corte, target, train, test)
        train_ids, test_ids = {r.fixture_id for r in train}, {r.fixture_id for r in test}
        cor = predecir_conteo(corners_rows, train_ids, test_ids, corners_names)
        car = predecir_conteo(cards_rows, train_ids, test_ids, cards_names)
        rondas = dict(zip(tramo.fixture_id, tramo.ronda))
        for r in test:
            p = preds.get(r.fixture_id)
            if p is None:
                continue
            matrix = p.score_matrix if p.score_matrix is not None else build_score_matrix(p.lambda_home, p.lambda_away)
            under = sum(v for i, fila in enumerate(matrix) for j, v in enumerate(fila) if i + j <= 3)
            salida.append({
                "fixture_id": int(r.fixture_id), "starting_at": str(r.starting_at), "ronda": int(rondas[r.fixture_id]), "total": t_max,
                "goles_real": int(r.home_goals + r.away_goals), "goles_modelo": float(p.lambda_home + p.lambda_away), "p_under35": float(under),
                "corners_modelo": cor.get(r.fixture_id, (None, None))[0], "corners_real": cor.get(r.fixture_id, (None, None))[1],
                "tarjetas_modelo": car.get(r.fixture_id, (None, None))[0], "tarjetas_real": car.get(r.fixture_id, (None, None))[1],
            })
    return salida


def correr_prediccion(ligas: list[int]) -> None:
    DIR.mkdir(exist_ok=True)
    conn = duckdb.connect(str(REPO_ROOT / "data" / "football.duckdb"), read_only=True)
    store = json.loads(RONDAS.read_text(encoding="utf-8"))
    for lid in ligas:
        path = DIR / f"{lid}.json"
        if path.exists():
            continue
        t0 = time.time()
        try:
            filas = predecir_liga(conn, lid, store)
        except Exception as exc:  # una liga que falla no detiene a las demas; se reporta al final
            print(f"{lid} FALLO {type(exc).__name__}: {str(exc)[:200]}", flush=True)
            continue
        path.write_text(json.dumps(filas), encoding="utf-8")
        print(f"{lid}: {len(filas)} partidos en {time.time() - t0:.0f}s", flush=True)


def cuotas_under35(conn, ids: list[int]) -> pd.DataFrame:
    lista = ",".join(map(str, ids))
    x = conn.execute(f"""
        SELECT o.fixture_id, lower(o.label) AS lado, median(o.value) AS cuota
        FROM odds o JOIN fixtures f USING (fixture_id)
        WHERE o.market_id = 80 AND TRY_CAST(o.total AS DOUBLE) = 3.5 AND o.value > 1.01 AND o.latest_bookmaker_update < f.starting_at
          AND o.fixture_id IN ({lista}) AND lower(o.label) IN ('over', 'under')
        GROUP BY 1, 2 HAVING count(DISTINCT o.bookmaker_id) >= 2
    """).df().pivot_table(index="fixture_id", columns="lado", values="cuota").dropna().reset_index()
    x["p_mercado"] = (1 / x.under) / (1 / x.under + 1 / x.over)
    return x[["fixture_id", "under", "p_mercado"]].rename(columns={"under": "cuota"})


def between(df: pd.DataFrame, w: tuple[str, str]) -> pd.DataFrame:
    return df[(df.starting_at >= w[0]) & (df.starting_at < w[1])]


def delta_grupos(df: pd.DataFrame, col: str) -> tuple[np.ndarray, np.ndarray]:
    return df[df.final][col].dropna().to_numpy(dtype=float), df[~df.final][col].dropna().to_numpy(dtype=float)


def evaluar(df: pd.DataFrame, metrica: str, seed: int) -> dict:
    col = f"r_{metrica}"
    a, b = delta_grupos(between(df, DEV), col)
    dev = float(a.mean() - b.mean()) if len(a) and len(b) else None
    signo = SIGNOS[metrica] if SIGNOS[metrica] is not None else (None if dev is None else (1 if dev >= 0 else -1))
    ventanas = []
    for w in TESTS:
        a, b = delta_grupos(between(df, w), col)
        ventanas.append({"n": len(a), "n_cerca": len(b), "delta": round(float(a.mean() - b.mean()), 4) if len(a) and len(b) else None})
    a, b = delta_grupos(df[(df.starting_at >= TESTS[0][0]) & (df.starting_at < TESTS[-1][1])], col)
    res = {"metrica": metrica, "dev_n": int((between(df, DEV).final & between(df, DEV)[col].notna()).sum()),
           "dev_delta": None if dev is None else round(dev, 4), "ventanas": ventanas, "n_final": len(a), "n_cerca": len(b),
           "tiene_muestra": len(a) >= 30 and all(v["n"] >= 5 for v in ventanas)}
    if not len(a) or not len(b):
        return {**res, "delta": None, "ic95": None, "p": None}
    rng = np.random.default_rng(seed)
    boot = np.array([rng.choice(a, len(a)).mean() - rng.choice(b, len(b)).mean() for _ in range(REPS)])
    d = float(a.mean() - b.mean())
    p = float(math.erfc(abs(d) / (float(boot.std()) or 1e-9) / math.sqrt(2)))
    ic = [round(float(np.percentile(boot, 2.5)), 4), round(float(np.percentile(boot, 97.5)), 4)]
    return {**res, "delta": round(d, 4), "ic95": ic, "p": round(p, 5),
            "signo_estable": signo is not None and all(v["delta"] is not None and v["delta"] * signo > 0 for v in ventanas),
            "ic_excluye_cero": ic[0] > 0 or ic[1] < 0}


def bh(celdas: list[dict], q: float = 0.10) -> None:
    con = sorted([c for c in celdas if c["tiene_muestra"] and c["p"] is not None], key=lambda c: c["p"])
    corte = 0
    for i, c in enumerate(con, 1):
        if c["p"] <= q * i / len(con):
            corte = i
    for i, c in enumerate(con, 1):
        c["bh"] = i <= corte
    for c in celdas:
        c["aprobada"] = bool(c.get("bh") and c.get("signo_estable") and c.get("ic_excluye_cero"))


def describir_under(df: pd.DataFrame) -> dict:
    out = {}
    test = df[(df.starting_at >= TESTS[0][0]) & (df.starting_at < TESTS[-1][1])]
    for nombre, g in (("final", test[test.final]), ("cerca", test[~test.final])):
        m = g.dropna(subset=["p_mercado"])
        filtro = m[(m.p_under35 >= 0.62) & (m.p_under35 <= 0.85) & (m.cuota >= 1 / m.p_under35)]
        acierta = filtro.goles_real < 3.5
        out[nombre] = {
            "n": len(g), "acierto": round(float((g.goles_real < 3.5).mean()), 3) if len(g) else None,
            "p_modelo": round(float(g.p_under35.mean()), 3) if len(g) else None,
            "n_mercado": len(m), "p_mercado": round(float(m.p_mercado.mean()), 3) if len(m) else None,
            "brecha": round(float((m.p_under35 - m.p_mercado).mean()), 3) if len(m) else None,
            "patas_filtro": len(filtro), "acierto_filtro": round(float(acierta.mean()), 3) if len(filtro) else None,
            "roi_filtro": round(float((acierta * filtro.cuota - 1).mean()), 3) if len(filtro) else None,
        }
    return out


def analizar() -> None:
    conn = duckdb.connect(str(REPO_ROOT / "data" / "football.duckdb"), read_only=True)
    nombres = {r[0]: f"{r[2]} {r[1]}" for r in conn.execute("SELECT league_id, name, country FROM leagues").fetchall()}
    resultado, todas = {}, []
    for i, path in enumerate(sorted(DIR.glob("*.json"), key=lambda p: int(p.stem))):
        lid = int(path.stem)
        df = pd.DataFrame(json.loads(path.read_text(encoding="utf-8")))
        if df.empty:
            continue
        df["starting_at"] = pd.to_datetime(df.starting_at)
        df = df[df.starting_at >= START].copy()
        df["final"] = df.ronda >= df.total - 2
        df = df.merge(cuotas_under35(conn, df.fixture_id.tolist()), on="fixture_id", how="left")
        df["r_goles"] = df.goles_real - df.goles_modelo
        df["r_under35"] = (df.goles_real < 3.5).astype(float) - df.p_under35
        df["r_tarjetas"] = pd.to_numeric(df.tarjetas_real, errors="coerce") - pd.to_numeric(df.tarjetas_modelo, errors="coerce")
        df["r_corners"] = pd.to_numeric(df.corners_real, errors="coerce") - pd.to_numeric(df.corners_modelo, errors="coerce")
        celdas = [evaluar(df, m, seed=1000 * i + j) for j, m in enumerate(SIGNOS)]
        todas.extend(celdas)
        resultado[lid] = {"liga": nombres.get(lid, str(lid)), "partidos": len(df), "celdas": celdas, "under35": describir_under(df)}
    bh(todas)
    OUT.write_text(json.dumps({"criterio": "ver docstring", "ligas": resultado}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Celdas con muestra: {sum(c['tiene_muestra'] for c in todas)} de {len(todas)}. Aprobadas: {sum(c['aprobada'] for c in todas)}")
    for lid, r in resultado.items():
        print(f"\n{lid} {r['liga']}: {r['partidos']} partidos")
        for c in r["celdas"]:
            if c["delta"] is None:
                continue
            print(f"  {c['metrica']:9} dev {c['dev_delta']} ({c['dev_n']}) | " + " ".join(f"{v['delta']}({v['n']})" for v in c["ventanas"])
                  + f" | final {c['n_final']} cerca {c['n_cerca']} delta {c['delta']:+.3f} ic {c['ic95']} p {c['p']}"
                  + (" MUESTRA" if c["tiene_muestra"] else "") + (" estable" if c.get("signo_estable") else "") + (" APROBADA" if c["aprobada"] else ""))
        print(f"  under35: {r['under35']}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--predecir", action="store_true")
    parser.add_argument("--analizar", action="store_true")
    parser.add_argument("--ligas", default="")
    args = parser.parse_args()
    if args.predecir:
        ligas = [int(x) for x in args.ligas.split(",") if x] or [l for l in sorted(LEAGUE_REGISTRY) if l != 779]
        correr_prediccion(ligas)
    if args.analizar:
        analizar()


if __name__ == "__main__":
    main()
