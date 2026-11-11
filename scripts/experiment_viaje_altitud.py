"""¿El mercado deja sin precio el viaje y la altitud del visitante?

HIPOTESIS. En Peru (764), Colombia (672), Mexico (743), Brasil (648) y MLS (779),
la altitud que gana el visitante y la distancia que viaja agregan informacion a la
probabilidad del mercado. Se mide contra el mercado y no contra el modelo porque el
mercado ya le gana al modelo: si esto no aporta sobre el mercado, llevarlo al modelo
solo lo acercaria a lo que el mercado ya sabe, sin ROI. No prueba si el modelo mejoraria
en si mismo.

CRITERIO, FIJADO ANTES DE CORRER. Cada liga y mercado se decide por separado.
- Mercados: gana local (1), Over de la linea principal de goles (80) y de corners (67).
  Probabilidad del mercado: promedio entre casas de la cuota sin margen, solo cuotas
  actualizadas antes del inicio. Linea principal: la x.5 con probabilidad mas cerca de 50%.
- Base: logit(y) = logit(mercado) + a. Variante: base + b*x. Se reajustan cada mes solo
  con partidos anteriores a ese mes (minimo 300).
- Variantes (3): alt_gain (altitud de la sede menos la de la sede habitual del visitante,
  si es positiva, en km), viaje (km entre ambas, en miles), ambas.
  La sede habitual es la mas usada de local en los 730 dias previos (minimo 3 partidos).
- DEV 2021-01-01 a 2022-12-31: se elige la variante con menor log-loss. Si ninguna le gana
  a la base, la celda queda RECHAZADA sin abrir las pruebas.
- Pruebas disjuntas: 2023; 2024; 2025-01-01 a 2026-11-01. Minimo 100 partidos por ventana.
- VALIDADO si se cumplen las tres:
    1. log-loss de la variante menor que la base en las 3 ventanas, sin tolerancia;
    2. IC95 del bootstrap pareado por partido del delta acumulado excluye el cero;
    3. pasa Benjamini-Hochberg q=0.05 sobre todas las celdas evaluadas.
- NO VALIDADO, CON SENAL si cumple la 1 pero no todo lo demas. RECHAZADO en otro caso.
- El ROI a cuota promedio (EV > 2%) se reporta, pero no decide.

LIMITES. La altitud es de la ciudad. La sede de un partido futuro puede cambiar a ultima hora.

Uso:
    python -m scripts.experiment_viaje_altitud
"""

from __future__ import annotations

import json
import math
import sys
from collections import Counter, defaultdict, deque
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import duckdb
import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
DB_PATH = REPO_ROOT / "data" / "football.duckdb"
GEO_PATH = REPO_ROOT / "data" / "processed" / "venue_geo.csv"
OUT_PATH = REPO_ROOT / "picks_log" / "viaje_altitud_resultados.json"

LIGAS = {764: "Peru", 672: "Colombia", 743: "Mexico", 648: "Brasil", 779: "MLS"}
MERCADOS = ("local", "goles", "corners")
VARIANTES = {"alt_gain": ["alt_gain"], "viaje": ["viaje"], "ambas": ["alt_gain", "viaje"]}
DEV = ("2021-01-01", "2023-01-01")
PRUEBAS = {"2023": ("2023-01-01", "2024-01-01"), "2024": ("2024-01-01", "2025-01-01"), "2025-26": ("2025-01-01", "2026-11-01")}
MIN_TRAIN, MIN_VENTANA, N_BOOT = 300, 100, 5000
CORNERS_TYPE_ID = 34
MARATHONBET, MARATHONBET_INI, MARATHONBET_FIN = 16, "2021-08-01", "2022-05-01"  # 1X2 corrupto en esas fechas


def haversine_km(lat1, lon1, lat2, lon2) -> float:
    a = math.sin(math.radians(lat2 - lat1) / 2) ** 2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(a))


def features_viaje(partidos: pd.DataFrame, geo: dict[int, tuple[float, float, float]]) -> pd.DataFrame:
    """Sede habitual solo con partidos previos. `partidos` puede tener sedes sin coordenadas."""
    historial: dict[int, deque] = defaultdict(deque)
    filas = []
    for row in partidos.sort_values("starting_at").itertuples():
        limite = row.starting_at - timedelta(days=730)
        visitas = historial[row.away_team_id]
        while visitas and visitas[0][0] < limite:
            visitas.popleft()
        conteo = Counter(v for _, v in visitas if v in geo)
        alt_gain = viaje = None
        if row.venue_id in geo and sum(conteo.values()) >= 3:
            base = geo[conteo.most_common(1)[0][0]]
            sede = geo[row.venue_id]
            alt_gain = max(0.0, sede[2] - base[2]) / 1000
            viaje = haversine_km(base[0], base[1], sede[0], sede[1]) / 1000
        filas.append((row.fixture_id, alt_gain, viaje))
        if pd.notna(row.venue_id):
            historial[row.home_team_id].append((row.starting_at, row.venue_id))
    return pd.DataFrame(filas, columns=["fixture_id", "alt_gain", "viaje"])


def ajustar(offset: np.ndarray, X: np.ndarray, y: np.ndarray, ridge: float = 1.0) -> np.ndarray:
    """Logistica con offset por Newton. El intercepto (columna 0) no se penaliza."""
    beta = np.zeros(X.shape[1])
    pena = np.full(X.shape[1], ridge)
    pena[0] = 0
    for _ in range(25):
        p = 1 / (1 + np.exp(-(offset + X @ beta)))
        w = np.clip(p * (1 - p), 1e-6, None)
        grad = X.T @ (y - p) - pena * beta
        hess = (X * w[:, None]).T @ X + np.diag(pena)
        paso = np.linalg.solve(hess, grad)
        beta = beta + paso
        if np.abs(paso).max() < 1e-7:
            break
    return beta


def walk_forward(df: pd.DataFrame, columnas: list[str]) -> np.ndarray:
    """Probabilidad por partido; cada mes usa solo partidos anteriores a ese mes. NaN si falta historia."""
    salida = np.full(len(df), np.nan)
    offset = np.log(df.p_mkt.values / (1 - df.p_mkt.values))
    y = df.y.values.astype(float)
    x = df[columnas].values.astype(float) if columnas else np.empty((len(df), 0))
    meses = df.starting_at.dt.to_period("M")
    for mes in meses[df.starting_at >= pd.Timestamp(DEV[0])].unique():
        inicio = mes.start_time
        train = (df.starting_at < inicio).values
        test = (meses == mes).values
        if train.sum() < MIN_TRAIN:
            continue
        mu, sd = x[train].mean(axis=0), x[train].std(axis=0)
        sd = np.where(sd > 0, sd, 1)
        Xtr = np.column_stack([np.ones(train.sum()), (x[train] - mu) / sd])
        Xte = np.column_stack([np.ones(test.sum()), (x[test] - mu) / sd])
        beta = ajustar(offset[train], Xtr, y[train])
        salida[test] = 1 / (1 + np.exp(-(offset[test] + Xte @ beta)))
    return salida


def logloss(p: np.ndarray, y: np.ndarray) -> np.ndarray:
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return -(y * np.log(p) + (1 - y) * np.log(1 - p))


def roi(p: np.ndarray, df: pd.DataFrame, solo_si: bool = False) -> dict:
    """Apuesta plana a cuota promedio con EV > 2%. Gana local solo apuesta a local."""
    si = p * df.odd_si.values - 1 > 0.02
    no = (1 - p) * df.odd_no.values - 1 > 0.02 if not solo_si else np.zeros(len(df), bool)
    y = df.y.values
    ganancia = np.concatenate([(df.odd_si.values[si] - 1) * y[si] - (1 - y[si]), (df.odd_no.values[no] - 1) * (1 - y[no]) - y[no]])
    return {"n": int(len(ganancia)), "roi_pct": round(float(ganancia.mean() * 100), 2) if len(ganancia) else None}


def cargar_partidos(con, liga: int) -> pd.DataFrame:
    return con.execute(f"""
        SELECT f.fixture_id, f.starting_at, f.home_team_id, f.away_team_id, f.venue_id, f.home_goals, f.away_goals,
               s.corners
        FROM fixtures f
        LEFT JOIN (SELECT fixture_id, sum(value) corners, count(*) k FROM fixture_statistics
                   WHERE type_id = {CORNERS_TYPE_ID} GROUP BY 1 HAVING count(*) = 2) s USING (fixture_id)
        WHERE f.league_id = {liga} AND f.state_short_name = 'FT' AND f.starting_at >= '2015-01-01'
          AND f.home_goals IS NOT NULL AND f.away_goals IS NOT NULL
    """).df()


def cargar_mercado_local(con, liga: int) -> pd.DataFrame:
    return con.execute(f"""
        WITH base AS (
            SELECT o.fixture_id, o.bookmaker_id, f.starting_at,
                   CASE lower(o.label) WHEN 'home' THEN 'h' WHEN '1' THEN 'h' WHEN 'draw' THEN 'd' WHEN 'x' THEN 'd' WHEN 'away' THEN 'a' WHEN '2' THEN 'a' END lado,
                   o.value, o.latest_bookmaker_update u
            FROM odds o JOIN fixtures f USING (fixture_id)
            WHERE f.league_id = {liga} AND o.market_id = 1 AND o.value > 1.01 AND o.value < 100
              AND o.latest_bookmaker_update <= f.starting_at
              AND NOT (o.bookmaker_id = {MARATHONBET} AND f.starting_at >= '{MARATHONBET_INI}' AND f.starting_at < '{MARATHONBET_FIN}')
        ), cierre AS (
            SELECT * FROM base WHERE lado IS NOT NULL
            QUALIFY row_number() OVER (PARTITION BY fixture_id, bookmaker_id, lado ORDER BY u DESC) = 1
        ), casa AS (
            SELECT fixture_id, bookmaker_id,
                   max(value) FILTER (lado='h') oh, max(value) FILTER (lado='d') od, max(value) FILTER (lado='a') oa
            FROM cierre GROUP BY 1, 2 HAVING count(*) = 3
        ), limpia AS (
            SELECT *, 1/oh + 1/od + 1/oa m FROM casa WHERE 1/oh + 1/od + 1/oa BETWEEN 1.0 AND 1.25
        )
        SELECT fixture_id, avg((1/oh)/m) p_mkt, avg(oh) odd_si, count(*) casas FROM limpia GROUP BY 1 HAVING count(*) >= 2
    """).df().assign(odd_no=np.nan, linea=np.nan)


def cargar_mercado_ou(con, liga: int, market_id: int) -> pd.DataFrame:
    return con.execute(f"""
        WITH base AS (
            SELECT o.fixture_id, o.bookmaker_id, o.total, lower(o.label) lado, o.value, o.latest_bookmaker_update u
            FROM odds o JOIN fixtures f USING (fixture_id)
            WHERE f.league_id = {liga} AND o.market_id = {market_id} AND lower(o.label) IN ('over', 'under')
              AND o.value > 1.01 AND o.value < 100 AND o.total LIKE '%.5'
              AND o.latest_bookmaker_update <= f.starting_at
        ), cierre AS (
            SELECT * FROM base
            QUALIFY row_number() OVER (PARTITION BY fixture_id, bookmaker_id, total, lado ORDER BY u DESC) = 1
        ), casa AS (
            SELECT fixture_id, bookmaker_id, total,
                   max(value) FILTER (lado='over') oo, max(value) FILTER (lado='under') ou
            FROM cierre GROUP BY 1, 2, 3 HAVING count(*) = 2
        ), linea AS (
            SELECT fixture_id, total, avg((1/oo)/(1/oo + 1/ou)) p_mkt, avg(oo) odd_si, avg(ou) odd_no, count(*) casas
            FROM casa WHERE 1/oo + 1/ou BETWEEN 1.0 AND 1.2 GROUP BY 1, 2 HAVING count(*) >= 2
        )
        SELECT fixture_id, p_mkt, odd_si, odd_no, casas, CAST(total AS DOUBLE) linea FROM linea
        QUALIFY row_number() OVER (PARTITION BY fixture_id ORDER BY abs(p_mkt - 0.5), total) = 1
    """).df()


def evaluar_celda(df: pd.DataFrame, solo_si: bool, rng: np.random.Generator) -> dict:
    df = df.sort_values("starting_at").reset_index(drop=True)
    y = df.y.values.astype(float)
    p_base = walk_forward(df, [])
    en = lambda v: ((df.starting_at >= pd.Timestamp(v[0])) & (df.starting_at < pd.Timestamp(v[1])) & ~np.isnan(p_base)).values
    dev = en(DEV)
    res: dict = {"n_total": int(len(df)), "n_dev": int(dev.sum())}
    if dev.sum() < MIN_VENTANA:
        return {**res, "veredicto": "SIN DATOS", "motivo": f"DEV con n={int(dev.sum())}"}

    probs = {k: walk_forward(df, c) for k, c in VARIANTES.items()}
    ll_base = logloss(p_base, y)
    deltas_dev = {k: float((logloss(p, y)[dev] - ll_base[dev]).mean()) for k, p in probs.items()}
    res["delta_dev"] = {k: round(v, 5) for k, v in deltas_dev.items()}
    elegida = min(deltas_dev, key=deltas_dev.get)
    if deltas_dev[elegida] >= 0:
        return {**res, "veredicto": "RECHAZADO", "motivo": "ninguna variante gana a la base en DEV", "elegida": None}
    res["elegida"] = elegida

    p_var = probs[elegida]
    ll_var = logloss(p_var, y)
    res["ventanas"] = {}
    ok_ventanas = True
    union = np.zeros(len(df), bool)
    for nombre, v in PRUEBAS.items():
        m = en(v)
        if m.sum() < MIN_VENTANA:
            return {**res, "veredicto": "SIN DATOS", "motivo": f"ventana {nombre} con n={int(m.sum())}"}
        delta = float((ll_var[m] - ll_base[m]).mean())
        ok_ventanas &= delta < 0
        union |= m
        res["ventanas"][nombre] = {
            "n": int(m.sum()), "ll_mercado": round(float(logloss(df.p_mkt.values[m], y[m]).mean()), 5),
            "ll_base": round(float(ll_base[m].mean()), 5), "ll_variante": round(float(ll_var[m].mean()), 5),
            "delta": round(delta, 5), "roi_base": roi(p_base[m], df[m], solo_si), "roi_variante": roi(p_var[m], df[m], solo_si),
        }
    d = (ll_var - ll_base)[union]
    medias = np.array([d[rng.integers(0, len(d), len(d))].mean() for _ in range(N_BOOT)])
    lo, hi = np.percentile(medias, [2.5, 97.5])
    res.update({
        "delta_acumulado": round(float(d.mean()), 5), "ic95": [round(float(lo), 5), round(float(hi), 5)],
        "p_una_cola": float(max((medias >= 0).mean(), 1 / N_BOOT)), "ventanas_ok": bool(ok_ventanas), "ic_excluye_cero": bool(hi < 0),
    })
    return res


def aplicar_bh(celdas: list[dict], q: float = 0.05) -> None:
    """Benjamini-Hochberg sobre las celdas que abrieron pruebas, y veredicto final."""
    evaluadas = sorted((c for c in celdas if "p_una_cola" in c), key=lambda c: c["p_una_cola"])
    m = len(evaluadas)
    corte = max((i + 1 for i, c in enumerate(evaluadas) if c["p_una_cola"] <= q * (i + 1) / m), default=0)
    for i, c in enumerate(evaluadas):
        c["pasa_fdr"] = i < corte
        if c["ventanas_ok"] and c["ic_excluye_cero"] and c["pasa_fdr"]:
            c["veredicto"] = "VALIDADO"
        elif c["ventanas_ok"]:
            c["veredicto"] = "NO VALIDADO, CON SENAL"
        else:
            c["veredicto"] = "RECHAZADO"


def main() -> None:
    rng = np.random.default_rng(20261107)
    geo_csv = pd.read_csv(GEO_PATH).dropna(subset=["lat", "lon", "elevation"])
    con = duckdb.connect(str(DB_PATH), read_only=True)
    venues = con.execute("SELECT venue_id, COALESCE(NULLIF(city, ''), name) clave, city, name FROM venues").df()
    celdas: list[dict] = []
    for liga, nombre in LIGAS.items():
        g = geo_csv[geo_csv.league_id == liga].set_index("city")
        geo = {}
        for v in venues.itertuples():
            clave = v.city if isinstance(v.city, str) and v.city else v.name
            if clave in g.index:
                f = g.loc[clave]
                geo[v.venue_id] = (float(f.lat), float(f.lon), float(f.elevation))
        partidos = cargar_partidos(con, liga)
        partidos["starting_at"] = pd.to_datetime(partidos["starting_at"])
        tabla = partidos.merge(features_viaje(partidos, geo), on="fixture_id")
        print(f"\n== {nombre}/{liga}: {len(partidos)} partidos FT, {tabla.alt_gain.notna().sum()} con features", flush=True)
        for mercado in MERCADOS:
            if mercado == "local":
                mk = cargar_mercado_local(con, liga)
            else:
                mk = cargar_mercado_ou(con, liga, 80 if mercado == "goles" else 67)
            df = tabla.merge(mk, on="fixture_id").dropna(subset=["alt_gain", "viaje", "p_mkt"])
            if mercado == "local":
                df["y"] = (df.home_goals > df.away_goals).astype(int)
            elif mercado == "goles":
                df["y"] = (df.home_goals + df.away_goals > df.linea).astype(int)
            else:
                df = df.dropna(subset=["corners"])
                df["y"] = (df.corners > df.linea).astype(int)
            df = df[(df.p_mkt > 0.01) & (df.p_mkt < 0.99)]
            celda = {"liga": liga, "nombre": nombre, "mercado": mercado,
                     **evaluar_celda(df, mercado == "local", rng)} if len(df) else {"liga": liga, "nombre": nombre, "mercado": mercado, "veredicto": "SIN DATOS", "motivo": "sin filas"}
            celdas.append(celda)
            print(f"  {mercado}: {celda.get('n_total', 0)} filas, elegida={celda.get('elegida')}, delta={celda.get('delta_acumulado')}, ic={celda.get('ic95')}", flush=True)
    aplicar_bh(celdas)

    print("\nRESULTADO (delta negativo = la variante mejora)")
    for c in celdas:
        ventanas = " / ".join(f"{k} {v['delta']:+.5f} n={v['n']}" for k, v in c.get("ventanas", {}).items())
        print(f"{c['nombre']:9s} {c['mercado']:8s} {c['veredicto']:24s} {c.get('elegida') or '-':9s} {ventanas} {c.get('ic95', c.get('motivo', ''))}")
    OUT_PATH.write_text(json.dumps({"variantes_probadas": len(VARIANTES), "celdas": celdas}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\nGuardado en {OUT_PATH}")


if __name__ == "__main__":
    main()
