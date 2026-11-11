"""Experimento: ¿que contexto hace fallar a una pata de voleta?

El usuario quiere saber que factores causan los fallos (final de temporada, tecnico nuevo, XI, tabla, momento
de cada equipo) para armar mejor las voletas. Ya se rechazaron varios contra el mercado de cierre. Aqui la pregunta
es otra: entre las patas que la voleta de verdad elegiria, ¿cuales rinden peor si tienen ese contexto?

Criterio escrito antes de correr las predicciones:

Patas. Modelo de produccion de cada liga, reentrenado cada mes solo con el pasado. Una pata por partido y familia:
la de probabilidad mas cercana a 0.70 que pase el filtro de voletas (p 0.62-0.85, cuota mediana >= 1/p, 2 casas o mas).
Familias: goles_under (2.5, 3.5), goles_over (1.5, 2.5), ambos_no, tarjetas_under, corners_over, corners_under.
Solo lineas .5. MLS queda fuera porque la API no da rondas.

Factores, cada uno calculado con datos previos al partido:
  final3: ultimas 3 rondas de la etapa.
  necesidad: desde 8 rondas del final, algun equipo a 3 puntos o menos de una zona (25% arriba, 20% abajo).
  sin_meta_uno, sin_meta_ambos: definicion de scripts/experiment_fin_temporada.py. Se excluyen ligas con playoffs,
    donde esas zonas no sirven: 636, 672, 743, 764, 770, 663.
  desbalance_tabla: diferencia de puntos por partido >= 1.0, con 8 o mas jugados.
  dt_debut: un equipo estrena tecnico (distinto al de su partido anterior, ambos conocidos, 45 dias o menos).
  dt_reciente: un equipo lleva 3 o menos partidos con tecnico nuevo.
  xi_rotacion: un equipo cambia 5 o mas titulares. xi_ausentes: faltan 4 o mas de sus 11 mas usados. Se conoce tarde.
  racha_buena: un equipo con 2.2 o mas puntos por partido en sus ultimos 5.
  racha_mala: un equipo sin ganar en sus ultimos 5.
  goles_recientes: goles totales en sus ultimos 5 (media de ambos equipos) >= 0.5 sobre lo que espera el modelo.
  descanso_corto: un equipo jugo hace 3 dias o menos, segun partidos en la base (sin copas nacionales).
  brecha_mercado: el modelo 6 puntos o mas sobre el mercado sin margen.
  cuota_alta: la cuota paga 15% o mas sobre la minima.
  favorito_fuerte: el mercado da 65% o mas al favorito del 1X2.

Metrica: ROI por pata a cuota mediana, 1u. Delta = ROI con factor - ROI sin factor, DENTRO de cada liga; el delta de una
ventana es la media de esos deltas ponderada por las patas con factor. Asi no se comparan ligas entre si. Es una regla de
revision de patas, no un cambio de modelo, igual que scripts/experiment_voleta_previa.py. El detalle por liga queda en el JSON.

Ventanas: DEV 2021-07/2023-06, prueba 2023-07/2024-06, 2024-07/2025-06, 2025-07/2026-06. En tarjetas_under, por fiabilidad
de sus cuotas: DEV 2023-07/2024-06, prueba 2024-07/2025-06, 2025-07/2026-06, 2026-07/hoy. 2026-07/hoy en las demas familias
no entra al criterio: se usa como apoyo sin mirar para decidir.

Una celda (factor x familia, 16 x 6 = 96) se aprueba solo si cumple todo:
  1. n>=300 con factor en la prueba y n>=50 por ventana.
  2. Delta con el signo de DEV en las 3 ventanas de prueba.
  3. IC95 del bootstrap (2,000 repeticiones, por pata dentro de cada liga) del delta en la prueba excluye el cero.
  4. Benjamini-Hochberg q<=0.10 sobre las celdas con muestra.
  5. Mismo signo en al menos 60% de las ligas con n>=20 en ambos grupos.
  6. El residuo contra el modelo (acierto - p) tiene el mismo signo que el delta en la prueba.

Solo un delta negativo aprobado es candidato a veto; uno positivo es informacion. Ningun aprobado cambia nada solo:
lo decide el usuario. Quitar patas sube el acierto sin subir necesariamente el ROI, y por eso se mide ROI.

Uso:
    python -m scripts.experiment_factores_voleta --predecir --ligas 648,651
    python -m scripts.experiment_factores_voleta --analizar
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import duckdb
import numpy as np
import pandas as pd

from models.baselines import build_score_matrix
from models.count_dispersion import estimate_alpha_method_of_moments
from models.count_lines import build_count_matrix, derive_count_lines_from_matrix
from models.count_model import CountModel
from scripts.backtest_historical_roi_v1 import predict_goals_test
from scripts.clean_league_data import load_clean_fixtures
from scripts.experiment_fin_temporada import sin_meta, tabla
from scripts.experiment_voleta_previa import lineup_features
from scripts.predict_per_league import LEAGUE_REGISTRY, load_manifest
from scripts.train_cards_single_league import TOTAL_LINES as CARDS_LINES
from scripts.train_corners_single_league import TOTAL_LINES as CORNERS_LINES
from scripts.train_goals_single_league import to_target_rows

REPO_ROOT = Path(__file__).resolve().parents[1]
DB = REPO_ROOT / "data" / "football.duckdb"
RONDAS = REPO_ROOT / "picks_log" / "rondas_historicas.json"
DIR = REPO_ROOT / "picks_log" / "factores_voleta"
OUT = REPO_ROOT / "picks_log" / "experiment_factores_voleta.json"
START = datetime(2021, 7, 1)
REPS = 2000
LIGAS_PLAYOFFS = {636, 672, 743, 764, 770, 663}
W_NORMAL = {"dev": ("2021-07-01", "2023-07-01"), "tests": [("2023-07-01", "2024-07-01"), ("2024-07-01", "2025-07-01"), ("2025-07-01", "2026-07-01")], "apoyo": ("2026-07-01", "2027-07-01")}
W_TARJETAS = {"dev": ("2023-07-01", "2024-07-01"), "tests": [("2024-07-01", "2025-07-01"), ("2025-07-01", "2026-07-01"), ("2026-07-01", "2027-07-01")], "apoyo": None}
FACTORES = ["final3", "necesidad", "sin_meta_uno", "sin_meta_ambos", "desbalance_tabla", "dt_debut", "dt_reciente", "xi_rotacion", "xi_ausentes",
            "racha_buena", "racha_mala", "goles_recientes", "descanso_corto", "brecha_mercado", "cuota_alta", "favorito_fuerte"]
FAMILIAS = ["goles_under", "goles_over", "ambos_no", "tarjetas_under", "corners_over", "corners_under"]


# ---------------------------------------------------------------- prediccion mensual, sin mirar el futuro

def lineas_conteo(rows, train_ids: set, test_ids: set, names: tuple, lines: list, side_lines: list) -> dict:
    train = [r for r in rows if r.fixture_id in train_ids]
    test = [r for r in rows if r.fixture_id in test_ids]
    if len(train) < 100 or not test:
        return {}
    model = CountModel(names)
    model.fit(train)
    alpha = estimate_alpha_method_of_moments([float(r.value) for r in train], model.predict_batch([r.features for r in train]))
    por: dict = defaultdict(dict)
    for r, mu in zip(test, model.predict_batch([r.features for r in test])):
        por[r.fixture_id]["home" if r.is_home else "away"] = (float(mu), float(r.value))
    out = {}
    for fid, v in por.items():
        if len(v) == 2:
            matrix = build_count_matrix(v["home"][0], alpha, v["away"][0], alpha)
            over = derive_count_lines_from_matrix(matrix, lines, side_lines).total_over
            out[fid] = {"real": v["home"][1] + v["away"][1], "over": {str(k): float(p) for k, p in over.items()}}
    return out


def predecir_liga(conn, league_id: int) -> list[dict]:
    from scripts.train_cards_single_league import SIDE_LINES as CARDS_SIDE
    from scripts.train_corners_single_league import SIDE_LINES as CORNERS_SIDE

    manifest = load_manifest(league_id)
    reg = LEAGUE_REGISTRY[league_id]
    dw = manifest["data_window"]
    df = load_clean_fixtures(conn, league_id=league_id, min_season=dw["min_season"], exclude_seasons=dw["excluded_seasons"], as_of=datetime.now())
    target = sorted(to_target_rows(df), key=lambda r: (r.starting_at, r.fixture_id))
    corners_rows = reg["corners_builder"](conn, target, league_id, None)
    cards_rows = reg["cards_builder"](conn, target, league_id, None, None)
    corners_names = tuple(manifest["markets"]["corners"]["feature_names"])
    cards_names = tuple(manifest["markets"]["cards"]["feature_names"])
    salida = []
    corte = START
    hoy = datetime.now()
    while corte < hoy:
        fin = (corte.replace(day=1) + timedelta(days=32)).replace(day=1)
        train = [r for r in target if r.starting_at <= corte]
        test = [r for r in target if corte < r.starting_at <= fin]
        corte = fin
        if len(train) < 50 or not test:
            continue
        preds = predict_goals_test(conn, league_id, manifest, train[-1].starting_at, target, train, test)
        train_ids, test_ids = {r.fixture_id for r in train}, {r.fixture_id for r in test}
        cor = lineas_conteo(corners_rows, train_ids, test_ids, corners_names, CORNERS_LINES, CORNERS_SIDE)
        car = lineas_conteo(cards_rows, train_ids, test_ids, cards_names, CARDS_LINES, CARDS_SIDE)
        for r in test:
            p = preds.get(r.fixture_id)
            if p is None:
                continue
            m = p.score_matrix if p.score_matrix is not None else build_score_matrix(p.lambda_home, p.lambda_away)
            suma = lambda f: float(sum(v for i, fila in enumerate(m) for j, v in enumerate(fila) if f(i, j)))
            salida.append({
                "fixture_id": int(r.fixture_id), "league_id": league_id, "starting_at": str(r.starting_at),
                "home_goals": int(r.home_goals), "away_goals": int(r.away_goals), "lambda_total": float(p.lambda_home + p.lambda_away),
                "u25": suma(lambda i, j: i + j <= 2), "u35": suma(lambda i, j: i + j <= 3), "o15": suma(lambda i, j: i + j >= 2),
                "btts_no": suma(lambda i, j: i == 0 or j == 0), "corners": cor.get(r.fixture_id), "tarjetas": car.get(r.fixture_id),
            })
    return salida


def correr_prediccion(ligas: list[int]) -> None:
    DIR.mkdir(exist_ok=True)
    conn = duckdb.connect(str(DB), read_only=True)
    for lid in ligas:
        path = DIR / f"{lid}.json"
        if path.exists():
            continue
        t0 = time.time()
        try:
            filas = predecir_liga(conn, lid)
        except Exception as exc:  # una liga que falla no detiene a las demas; se reporta al final
            print(f"{lid} FALLO {type(exc).__name__}: {str(exc)[:300]}", flush=True)
            continue
        path.write_text(json.dumps(filas), encoding="utf-8")
        print(f"{lid}: {len(filas)} partidos en {time.time() - t0:.0f}s", flush=True)


# ---------------------------------------------------------------- patas

def cuotas(conn, ids: str) -> pd.DataFrame:
    return conn.execute(f"""
        SELECT o.fixture_id, o.market_id, TRY_CAST(o.total AS DOUBLE) AS linea, lower(o.label) AS lado, median(o.value) AS cuota
        FROM odds o JOIN fixtures f USING (fixture_id)
        WHERE o.market_id IN (1, 14, 67, 80, 255) AND o.value > 1.01 AND o.latest_bookmaker_update < f.starting_at
          AND f.starting_at >= '{START:%Y-%m-%d}' AND f.league_id IN ({ids}) AND f.home_goals IS NOT NULL
        GROUP BY 1, 2, 3, 4 HAVING count(DISTINCT o.bookmaker_id) >= 2
    """).df()


def construir_patas(pred: pd.DataFrame, q: pd.DataFrame) -> pd.DataFrame:
    tot = q[q.market_id.isin([67, 80, 255]) & q.linea.notna() & (q.linea % 1 == 0.5) & q.lado.isin(["over", "under"])]
    tot = tot.pivot_table(index=["fixture_id", "market_id", "linea"], columns="lado", values="cuota").dropna().reset_index()
    tot["mk_over"] = (1 / tot.over) / (1 / tot.over + 1 / tot.under)
    btts = q[(q.market_id == 14) & q.lado.isin(["yes", "no"])].pivot_table(index="fixture_id", columns="lado", values="cuota").dropna()
    por_fx = {k: g for k, g in tot.groupby("fixture_id")}
    btts_d = btts.to_dict("index")
    patas = []

    def agregar(r, familia, p, cuota, mk, hit, linea):
        if 0.62 <= p <= 0.85 and cuota >= 1 / p:
            patas.append((r.fixture_id, r.league_id, r.starting_at, familia, linea, p, cuota, mk, float(hit)))

    for r in pred.itertuples(index=False):
        goles = r.home_goals + r.away_goals
        g = por_fx.get(r.fixture_id)
        if g is not None:
            for x in g.itertuples(index=False):
                if x.market_id == 80 and x.linea in (2.5, 3.5):
                    agregar(r, "goles_under", r.u25 if x.linea == 2.5 else r.u35, x.under, 1 - x.mk_over, goles < x.linea, x.linea)
                if x.market_id == 80 and x.linea in (1.5, 2.5):
                    agregar(r, "goles_over", r.o15 if x.linea == 1.5 else 1 - r.u25, x.over, x.mk_over, goles > x.linea, x.linea)
                for market, campo, fam_o, fam_u in ((67, r.corners, "corners_over", "corners_under"), (255, r.tarjetas, None, "tarjetas_under")):
                    if x.market_id == market and isinstance(campo, dict) and str(x.linea) in campo["over"]:
                        po = campo["over"][str(x.linea)]
                        if fam_o:
                            agregar(r, fam_o, po, x.over, x.mk_over, campo["real"] > x.linea, x.linea)
                        agregar(r, fam_u, 1 - po, x.under, 1 - x.mk_over, campo["real"] < x.linea, x.linea)
        b = btts_d.get(r.fixture_id)
        if b:
            mk = (1 / b["no"]) / (1 / b["no"] + 1 / b["yes"])
            agregar(r, "ambos_no", r.btts_no, b["no"], mk, r.home_goals == 0 or r.away_goals == 0, None)
    df = pd.DataFrame(patas, columns=["fixture_id", "league_id", "starting_at", "familia", "linea", "p", "cuota", "mk", "hit"])
    df["d"] = (df.p - 0.70).abs()
    return df.sort_values("d").drop_duplicates(["fixture_id", "familia"]).drop(columns="d")


# ---------------------------------------------------------------- factores

def factores_tabla(fx: pd.DataFrame, store: dict) -> pd.DataFrame:
    filas = []
    for s in store["temporadas"].values():
        for fid, (etapa, grupo, ronda, total) in s["fixtures"].items():
            filas.append((int(fid), etapa, -1 if grupo is None else grupo, ronda, total))
    rondas = pd.DataFrame(filas, columns=["fixture_id", "etapa", "grupo", "ronda", "total"])
    df = fx.merge(rondas, on="fixture_id")
    out = []
    for _, g in df.groupby(["season_id", "etapa", "grupo"], sort=False):
        if g.ronda.nunique() < 10:
            continue
        total = int(g.total.iloc[0])
        equipos = sorted(set(g.home_team_id) | set(g.away_team_id))
        n = len(equipos)
        top_k, bot_k = math.ceil(0.25 * n), math.ceil(0.20 * n)
        for when, lote in g.sort_values("starting_at").groupby("starting_at", sort=True):
            t = tabla(g[g.starting_at < when])
            orden = sorted(equipos, key=lambda x: -t.get(x, (0, 0))[0])
            pts_top, pts_bot = t.get(orden[top_k - 1], (0, 0))[0], t.get(orden[n - bot_k], (0, 0))[0]
            for r in lote.itertuples(index=False):
                tarde = r.ronda >= total - 7
                h, a = r.home_team_id, r.away_team_id
                ph, jh = t.get(h, (0, 0))
                pa, ja = t.get(a, (0, 0))
                sm_h = tarde and sin_meta(h, t, equipos, total)
                sm_a = tarde and sin_meta(a, t, equipos, total)
                cerca = lambda pts: abs(pts - pts_top) <= 3 or abs(pts - pts_bot) <= 3
                out.append({"fixture_id": r.fixture_id, "final3": r.ronda >= total - 2, "necesidad": tarde and (cerca(ph) or cerca(pa)),
                            "sin_meta_uno": sm_h != sm_a, "sin_meta_ambos": sm_h and sm_a,
                            "desbalance_tabla": jh >= 8 and ja >= 8 and abs(ph / jh - pa / ja) >= 1.0})
    return pd.DataFrame(out)


def factores_equipo(fx: pd.DataFrame, pred: pd.DataFrame, coaches: pd.DataFrame) -> pd.DataFrame:
    largas = pd.concat([
        fx.rename(columns={"home_team_id": "team", "away_team_id": "rival", "home_goals": "gf", "away_goals": "gc"})[["fixture_id", "starting_at", "team", "gf", "gc"]],
        fx.rename(columns={"away_team_id": "team", "home_team_id": "rival", "away_goals": "gf", "home_goals": "gc"})[["fixture_id", "starting_at", "team", "gf", "gc"]],
    ]).sort_values(["team", "starting_at"])
    coach = {(r.fixture_id, r.team_id): r.coach_id for r in coaches.itertuples(index=False)}
    out = []
    for team, g in largas.groupby("team", sort=False):
        ultimos: deque = deque(maxlen=5)
        prev_when, prev_coach, partidos_dt = None, None, 99
        for r in g.itertuples(index=False):
            actual = coach.get((r.fixture_id, team))
            debut = False
            if actual is not None and prev_coach is not None and prev_when is not None and (r.starting_at - prev_when).days <= 45 and actual != prev_coach:
                debut, partidos_dt = True, 0
            pts = [3 if a > b else 1 if a == b else 0 for a, b in ultimos]
            out.append((r.fixture_id, team, debut, partidos_dt < 3, len(pts) == 5 and sum(pts) / 5 >= 2.2, len(pts) == 5 and max(pts) < 3,
                        (sum(a + b for a, b in ultimos) / 5) if len(ultimos) == 5 else np.nan,
                        prev_when is not None and (r.starting_at - prev_when).days <= 3))
            ultimos.append((r.gf, r.gc))
            prev_when = r.starting_at
            if actual is not None:
                prev_coach = actual
            partidos_dt += 1
    t = pd.DataFrame(out, columns=["fixture_id", "team", "dt_debut", "dt_reciente", "racha_buena", "racha_mala", "goles5", "descanso_corto"])
    a = t.groupby("fixture_id").agg(dt_debut=("dt_debut", "any"), dt_reciente=("dt_reciente", "any"), racha_buena=("racha_buena", "any"),
                                    racha_mala=("racha_mala", "any"), goles5=("goles5", "mean"), descanso_corto=("descanso_corto", "any")).reset_index()
    a = a.merge(pred[["fixture_id", "lambda_total"]], on="fixture_id", how="left")
    a["goles_recientes"] = (a.goles5 - a.lambda_total) >= 0.5
    return a.drop(columns=["goles5", "lambda_total"])


def preparar(conn) -> pd.DataFrame:
    pred = pd.concat([pd.DataFrame(json.loads(p.read_text(encoding="utf-8"))) for p in sorted(DIR.glob("*.json"))], ignore_index=True)
    pred["starting_at"] = pd.to_datetime(pred.starting_at)
    pred["corners"] = pred.corners.where(pred.corners.notna(), None)
    pred["tarjetas"] = pred.tarjetas.where(pred.tarjetas.notna(), None)
    ids = ",".join(map(str, sorted(pred.league_id.unique())))
    q = cuotas(conn, ids)
    patas = construir_patas(pred, q)
    fx = conn.execute(f"""SELECT fixture_id, league_id, season_id, starting_at, home_team_id, away_team_id, home_goals, away_goals FROM fixtures
                          WHERE league_id IN ({ids}) AND home_goals IS NOT NULL AND away_goals IS NOT NULL AND starting_at >= '2020-07-01'""").df()
    store = json.loads(RONDAS.read_text(encoding="utf-8"))
    coaches = conn.execute(f"SELECT c.fixture_id, c.team_id, c.coach_id FROM fixture_coaches c JOIN fixtures f USING (fixture_id) WHERE f.league_id IN ({ids})").df()
    patas = patas.merge(factores_tabla(fx, store), on="fixture_id", how="left").merge(factores_equipo(fx, pred, coaches), on="fixture_id", how="left")
    ids_sql = "(" + ids + ")"
    xi = lineup_features(conn, ids_sql)
    xi = xi.groupby("fixture_id").agg(cambios=("cambios", "max"), ausentes=("ausentes", "max")).reset_index()
    patas = patas.merge(xi, on="fixture_id", how="left")
    patas["xi_rotacion"] = np.where(patas.cambios.notna(), patas.cambios >= 5, np.nan)
    patas["xi_ausentes"] = np.where(patas.ausentes.notna(), patas.ausentes >= 4, np.nan)
    x = q[q.market_id == 1].copy()
    x["lado"] = x.lado.replace({"1": "home", "x": "draw", "2": "away"})
    x = x[x.lado.isin(["home", "draw", "away"])].pivot_table(index="fixture_id", columns="lado", values="cuota").dropna()
    s = 1 / x.home + 1 / x.draw + 1 / x.away
    fav = pd.DataFrame({"fav": np.maximum(1 / x.home, 1 / x.away) / s}).reset_index()
    patas = patas.merge(fav, on="fixture_id", how="left")
    patas["favorito_fuerte"] = np.where(patas.fav.notna(), patas.fav >= 0.65, np.nan)
    patas["brecha_mercado"] = (patas.p - patas.mk) >= 0.06
    patas["cuota_alta"] = patas.cuota >= 1.15 / patas.p
    patas["roi"] = patas.hit * patas.cuota - 1
    patas["res_modelo"] = patas.hit - patas.p
    for col in ("sin_meta_uno", "sin_meta_ambos"):
        patas.loc[patas.league_id.isin(LIGAS_PLAYOFFS), col] = np.nan
    return patas


# ---------------------------------------------------------------- evaluacion

def delta_liga(df: pd.DataFrame, factor: str, col: str = "roi") -> tuple[float | None, int]:
    suma, peso = 0.0, 0
    for _, g in df.groupby("league_id"):
        f = g[g[factor] == True]  # noqa: E712
        r = g[g[factor] == False]  # noqa: E712
        if len(f) and len(r):
            suma += len(f) * (f[col].mean() - r[col].mean())
            peso += len(f)
    return (suma / peso, peso) if peso else (None, 0)


def between(df: pd.DataFrame, w: tuple[str, str]) -> pd.DataFrame:
    return df[(df.starting_at >= w[0]) & (df.starting_at < w[1])]


def evaluar(df: pd.DataFrame, factor: str, familia: str, seed: int) -> dict:
    fam = df[df.familia == familia].copy()
    fam = fam[fam[factor].notna()]
    fam[factor] = fam[factor].astype(bool)
    w = W_TARJETAS if familia == "tarjetas_under" else W_NORMAL
    dev, dev_n = delta_liga(between(fam, w["dev"]), factor)
    ventanas = [dict(zip(("delta", "n"), delta_liga(between(fam, x), factor))) for x in w["tests"]]
    test = fam[(fam.starting_at >= w["tests"][0][0]) & (fam.starting_at < w["tests"][-1][1])]
    delta, n = delta_liga(test, factor)
    res = {"factor": factor, "familia": familia, "dev": dev, "dev_n": dev_n, "ventanas": ventanas, "delta": delta, "n": n,
           "tiene_muestra": n >= 300 and all(v["n"] >= 50 for v in ventanas)}
    if delta is None:
        return {**res, "ic95": None, "p": None}
    rng = np.random.default_rng(seed)
    partes = []
    for _, g in test.groupby("league_id"):
        a, b = g[g[factor]].roi.to_numpy(), g[~g[factor]].roi.to_numpy()
        if len(a) and len(b):
            partes.append((a, b))
    boot = np.empty(REPS)
    for i in range(REPS):
        s, peso = 0.0, 0
        for a, b in partes:
            s += len(a) * (rng.choice(a, len(a)).mean() - rng.choice(b, len(b)).mean())
            peso += len(a)
        boot[i] = s / peso
    ic = [float(np.percentile(boot, 2.5)), float(np.percentile(boot, 97.5))]
    p = float(math.erfc(abs(delta) / (float(boot.std()) or 1e-9) / math.sqrt(2)))
    por_liga = {}
    for lid, g in test.groupby("league_id"):
        a, b = g[g[factor]], g[~g[factor]]
        if len(a) >= 20 and len(b) >= 20:
            por_liga[int(lid)] = {"n": len(a), "delta": round(float(a.roi.mean() - b.roi.mean()), 4)}
    mismo = sum(1 for v in por_liga.values() if v["delta"] * delta > 0)
    res_m, _ = delta_liga(test, factor, "res_modelo")
    con, sin = test[test[factor]], test[~test[factor]]
    apoyo = None
    if w["apoyo"]:
        d_ap, n_ap = delta_liga(between(fam, w["apoyo"]), factor)
        apoyo = {"delta": d_ap, "n": n_ap}
    signo = None if dev is None else (1 if dev >= 0 else -1)
    return {**res, "ic95": ic, "p": p, "por_liga": por_liga, "ligas_mismo_signo": mismo, "ligas": len(por_liga), "res_modelo": res_m, "apoyo": apoyo,
            "acierto": [float(con.hit.mean()), float(sin.hit.mean())], "p_modelo": [float(con.p.mean()), float(sin.p.mean())], "p_mercado": [float(con.mk.mean()), float(sin.mk.mean())],
            "roi": [float(con.roi.mean()), float(sin.roi.mean())],
            "c_signo": signo is not None and all(v["delta"] is not None and v["delta"] * signo > 0 for v in ventanas) and delta * signo > 0,
            "c_ic": ic[0] > 0 or ic[1] < 0, "c_ligas": bool(por_liga) and mismo / len(por_liga) >= 0.6, "c_res": res_m is not None and res_m * delta > 0}


def analizar() -> None:
    conn = duckdb.connect(str(DB), read_only=True)
    df = preparar(conn)
    df.to_pickle(DIR / "patas.pkl")
    celdas = [evaluar(df, f, fam, seed=100 * i + j) for i, f in enumerate(FACTORES) for j, fam in enumerate(FAMILIAS)]
    con = sorted([c for c in celdas if c["tiene_muestra"] and c["p"] is not None], key=lambda c: c["p"])
    corte = 0
    for i, c in enumerate(con, 1):
        if c["p"] <= 0.10 * i / len(con):
            corte = i
    for i, c in enumerate(con, 1):
        c["bh"] = i <= corte
    for c in celdas:
        c["aprobada"] = bool(c.get("bh") and c.get("c_signo") and c.get("c_ic") and c.get("c_ligas") and c.get("c_res"))
    OUT.write_text(json.dumps({"criterio": "ver docstring", "patas": len(df), "por_familia": df.familia.value_counts().to_dict(), "celdas": celdas}, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    print("patas", len(df), df.familia.value_counts().to_dict())
    print(f"celdas con muestra {len(con)} de {len(celdas)}; aprobadas {sum(c['aprobada'] for c in celdas)}; pasan BH {corte}")
    for c in sorted(celdas, key=lambda c: (c["p"] is None, c["p"] or 9)):
        if not c["tiene_muestra"] or c["delta"] is None:
            continue
        v = " ".join(f"{x['delta']:+.3f}({x['n']})" if x["delta"] is not None else "-" for x in c["ventanas"])
        print(f"{c['factor']:17} {c['familia']:15} dev {c['dev'] if c['dev'] is None else round(c['dev'], 3)} | {v} | delta {c['delta']:+.3f} ic [{c['ic95'][0]:+.3f},{c['ic95'][1]:+.3f}] p {c['p']:.4f} n {c['n']} "
              f"ligas {c['ligas_mismo_signo']}/{c['ligas']} hit {c['acierto'][0]:.3f}/{c['acierto'][1]:.3f} roi {c['roi'][0]:+.3f}/{c['roi'][1]:+.3f} res {c['res_modelo']:+.3f}"
              + (" estable" if c["c_signo"] else "") + (" BH" if c.get("bh") else "") + (" APROBADA" if c["aprobada"] else ""))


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
