"""Experimento: al cerrar la temporada, ¿los equipos sin nada en juego cambian el resultado?

Hipotesis del usuario (2026-11-05, viendo Brasil): cerca del final los equipos no juegan con la misma
ambicion. Se pregunta si eso se nota contra el mercado, que es lo que decide si sirve para una pata.
Cada liga se mide y se decide por separado. No hay numeros agregados entre ligas.

Criterio escrito antes de abrir datos:

Datos. Rondas de la API (scripts/fetch_rondas_historicas.py). Solo etapas de liga con al menos 10 rondas
numeradas; quedan fuera eliminatorias y fases finales cortas. La tabla se arma por etapa y grupo con
partidos anteriores a cada kickoff; los partidos a la misma hora no se ven entre si.

Equipo SIN META, antes del partido y desde 8 rondas del final de la etapa:
  - no alcanza la zona alta: puntos + 3 x partidos restantes < puntos del puesto ceil(25% de N), y
  - no lo alcanza la zona baja: puntos > puntos del mejor de la zona ceil(20% de N) + 3 x sus restantes.
Es una aproximacion: las zonas reales cambian por liga, un equipo ya clasificado no cuenta como sin meta,
y en descenso por promedios o tabla anual el corte no es exacto. Una sola definicion, sin variantes.

Grupos:
  FINAL: ultimas 3 rondas de la etapa. Base: rondas 6 en adelante antes de esas 3.
  AMBOS: los dos equipos sin meta. Base: rondas 6 en adelante con ninguno sin meta.
  DISPAR: exactamente uno sin meta. Se mide si gana el que SI tiene meta, contra cero.

Residuo = acierto - probabilidad de mercado sin margen (mediana entre casas, cuotas previas al inicio,
al menos 2 casas). Mercados: mas de 2.5 goles (over25), gana el favorito 1X2 (favorito), y mas corners y
mas tarjetas en la linea .5 mas cercana a 50% (corners, tarjetas). FINAL y AMBOS usan los 4; DISPAR, uno.
Son 9 celdas por liga.

Ventanas por fecha: DEV 2021-07/2023-06. Prueba 2023-07/2024-06, 2024-07/2025-06, 2025-07/2026-06.
Las tarjetas son fiables desde cerca de 2023, asi que su DEV es debil; se deja igual.

Signo esperado: el de DEV. En DISPAR, positivo (lo pide la hipotesis).

Una celda se aprueba solo si cumple todo:
  1. Muestra: n>=5 en el grupo por ventana de prueba y n>=30 sumando las 3.
  2. Delta con el signo esperado en las 3 ventanas de prueba.
  3. IC95 del bootstrap por partido (2,000 repeticiones) del delta en las 3 ventanas excluye el cero.
  4. Benjamini-Hochberg q<=0.10 sobre todas las celdas con muestra, porque son muchas.

Ademas, descriptivo y sin decidir nada: goles, corners y tarjetas reales de cada grupo frente a su base.
Eso responde si el efecto existe aunque el mercado ya lo cobre. No se evalua el modelo de produccion:
el modelo no ve la motivacion, y lo que falle aqui contra el mercado es lo que importa para una pata.

Uso:
    python -m scripts.experiment_fin_temporada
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

from features.cards_target import build_cards_target
from scripts.predict_per_league import LEAGUE_REGISTRY

REPO_ROOT = Path(__file__).resolve().parents[1]
RONDAS = REPO_ROOT / "picks_log" / "rondas_historicas.json"
OUT = REPO_ROOT / "picks_log" / "experiment_fin_temporada.json"
START = "2021-07-01"
REPS = 2000
MIN_RONDAS = 10
ULTIMAS_META = 8
DEV = ("2021-07-01", "2023-07-01")
TESTS = [("2023-07-01", "2024-07-01"), ("2024-07-01", "2025-07-01"), ("2025-07-01", "2026-07-01")]
CELDAS = [("FINAL", m) for m in ("over25", "favorito", "corners", "tarjetas")] + \
         [("AMBOS", m) for m in ("over25", "favorito", "corners", "tarjetas")] + [("DISPAR", "con_meta")]


def tabla(partidos: pd.DataFrame) -> dict:
    t: dict = {}
    for r in partidos.itertuples(index=False):
        for team, gf, gc in ((r.home_team_id, r.home_goals, r.away_goals), (r.away_team_id, r.away_goals, r.home_goals)):
            pts, pj = t.get(team, (0, 0))
            t[team] = (pts + (3 if gf > gc else 1 if gf == gc else 0), pj + 1)
    return t


def sin_meta(team: int, t: dict, equipos: list[int], total: int) -> bool:
    n = len(equipos)
    top_k, bot_k = math.ceil(0.25 * n), math.ceil(0.20 * n)
    orden = sorted(equipos, key=lambda x: -t.get(x, (0, 0))[0])
    pts, pj = t.get(team, (0, 0))
    pts_top = t.get(orden[top_k - 1], (0, 0))[0]
    limite = orden[n - bot_k]
    pts_b, pj_b = t.get(limite, (0, 0))
    return pts + 3 * max(total - pj, 0) < pts_top and pts > pts_b + 3 * max(total - pj_b, 0)


def marcar_etapa(g: pd.DataFrame, futuros: pd.DataFrame | None = None) -> list[tuple]:
    """Para cada partido jugado, cuantos sin meta tenia antes de empezar. Sin ver partidos a la misma hora."""
    total = int(g.total.iloc[0])
    equipos = sorted(set(g.home_team_id) | set(g.away_team_id))
    out = []
    for when, lote in g.sort_values("starting_at").groupby("starting_at", sort=True):
        previos = g[g.starting_at < when]
        t = tabla(previos)
        for r in lote.itertuples(index=False):
            h = a = None
            if r.ronda >= total - ULTIMAS_META + 1:
                h, a = sin_meta(r.home_team_id, t, equipos, total), sin_meta(r.away_team_id, t, equipos, total)
            out.append((r.fixture_id, h, a))
    return out


def cargar(conn) -> pd.DataFrame:
    ids = ",".join(map(str, sorted(LEAGUE_REGISTRY)))
    fx = conn.execute(f"""
        SELECT fixture_id, league_id, season_id, starting_at, home_team_id, away_team_id, home_goals, away_goals
        FROM fixtures WHERE league_id IN ({ids}) AND starting_at >= '{START}' AND home_goals IS NOT NULL AND away_goals IS NOT NULL
    """).df()
    store = json.loads(RONDAS.read_text(encoding="utf-8"))
    filas = []
    for s in store["temporadas"].values():
        for fid, (etapa, grupo, ronda, total) in s["fixtures"].items():
            filas.append((int(fid), etapa, -1 if grupo is None else grupo, ronda, total))
    rondas = pd.DataFrame(filas, columns=["fixture_id", "etapa", "grupo", "ronda", "total"])
    df = fx.merge(rondas, on="fixture_id")
    df = df[df.total >= MIN_RONDAS].copy()
    marcas = []
    for _, g in df.groupby(["season_id", "etapa", "grupo"], sort=False):
        marcas.extend(marcar_etapa(g))
    m = pd.DataFrame(marcas, columns=["fixture_id", "h_sin", "a_sin"])
    return df.merge(m, on="fixture_id")


def cuotas(conn, ids: str) -> pd.DataFrame:
    return conn.execute(f"""
        SELECT o.fixture_id, o.market_id, TRY_CAST(o.total AS DOUBLE) AS linea, lower(o.label) AS lado, median(o.value) AS cuota
        FROM odds o JOIN fixtures f USING (fixture_id)
        WHERE o.market_id IN (1, 80, 67, 255) AND o.value > 1.01 AND o.latest_bookmaker_update < f.starting_at
          AND f.starting_at >= '{START}' AND f.league_id IN ({ids}) AND f.home_goals IS NOT NULL
          AND lower(o.label) IN ('over', 'under', 'home', 'draw', 'away', '1', 'x', '2')
        GROUP BY 1, 2, 3, 4 HAVING count(DISTINCT o.bookmaker_id) >= 2
    """).df()


def totales(q: pd.DataFrame, market: int) -> pd.DataFrame:
    x = q[(q.market_id == market) & q.linea.notna() & (q.linea % 1 == 0.5)].pivot_table(index=["fixture_id", "linea"], columns="lado", values="cuota")
    x = x.dropna(subset=["over", "under"]).reset_index()
    x["p_over"] = (1 / x.over) / (1 / x.over + 1 / x.under)
    return x


def construir(conn) -> pd.DataFrame:
    df = cargar(conn)
    ids = ",".join(map(str, sorted(df.league_id.unique())))
    q = cuotas(conn, ids)
    goles = totales(q, 80)
    goles = goles[goles.linea == 2.5][["fixture_id", "p_over"]].rename(columns={"p_over": "p_over25"})
    df = df.merge(goles, on="fixture_id", how="left")

    x = q[q.market_id == 1].copy()
    x["lado"] = x.lado.replace({"1": "home", "x": "draw", "2": "away"})
    x = x.pivot_table(index="fixture_id", columns="lado", values="cuota").dropna(subset=["home", "draw", "away"])
    s = 1 / x.home + 1 / x.draw + 1 / x.away
    df = df.merge(pd.DataFrame({"p_h": 1 / x.home / s, "p_a": 1 / x.away / s}).reset_index(), on="fixture_id", how="left")

    corners = conn.execute(f"""
        SELECT h.fixture_id, h.value + a.value AS corners_total
        FROM fixture_statistics h JOIN fixture_statistics a ON h.fixture_id = a.fixture_id AND a.type_id = 34 AND a.location = 'away'
        WHERE h.type_id = 34 AND h.location = 'home'
    """).df()
    df = df.merge(corners, on="fixture_id", how="left")
    target = [r for r in build_cards_target(conn) if not r.target_uncertain]
    df = df.merge(pd.DataFrame([{"fixture_id": r.fixture_id, "tarjetas_total": r.cards_total} for r in target]), on="fixture_id", how="left")

    for market, nombre in ((67, "corners"), (255, "tarjetas")):
        t = totales(q, market)
        t["d"] = (t.p_over - 0.5).abs()
        t = t.sort_values("d").drop_duplicates("fixture_id")[["fixture_id", "linea", "p_over"]]
        df = df.merge(t.rename(columns={"linea": f"l_{nombre}", "p_over": f"p_{nombre}"}), on="fixture_id", how="left")

    df["goles"] = df.home_goals + df.away_goals
    df["r_over25"] = (df.goles > 2.5).astype(float) - df.p_over25
    home_fav = df.p_h >= df.p_a
    gana_h, gana_a = df.home_goals > df.away_goals, df.away_goals > df.home_goals
    df["r_favorito"] = np.where(home_fav, gana_h.astype(float) - df.p_h, gana_a.astype(float) - df.p_a)
    df["r_corners"] = (df.corners_total > df.l_corners).astype(float) - df.p_corners
    df.loc[df.corners_total.isna(), "r_corners"] = np.nan
    df["r_tarjetas"] = (df.tarjetas_total > df.l_tarjetas).astype(float) - df.p_tarjetas
    df.loc[df.tarjetas_total.isna(), "r_tarjetas"] = np.nan
    h_sin, a_sin = df.h_sin.eq(True), df.a_sin.eq(True)
    df["r_con_meta"] = np.where(h_sin & ~a_sin, gana_a.astype(float) - df.p_a,
                                np.where(a_sin & ~h_sin, gana_h.astype(float) - df.p_h, np.nan))
    df["final"] = df.ronda >= df.total - 2
    df["base_final"] = (df.ronda >= 6) & ~df["final"]
    df["ambos"] = h_sin & a_sin
    df["dispar"] = h_sin ^ a_sin
    df["base_ambos"] = (df.ronda >= 6) & ~h_sin & ~a_sin
    return df


def grupos(df: pd.DataFrame, grupo: str) -> tuple[pd.DataFrame, pd.DataFrame | None]:
    if grupo == "FINAL":
        return df[df["final"]], df[df.base_final]
    if grupo == "AMBOS":
        return df[df.ambos], df[df.base_ambos]
    return df[df.dispar], None


def delta(a: np.ndarray, b: np.ndarray | None) -> float:
    return float(a.mean() - (b.mean() if b is not None else 0.0))


def between(df: pd.DataFrame, w: tuple[str, str]) -> pd.DataFrame:
    return df[(df.starting_at >= w[0]) & (df.starting_at < w[1])]


def evaluar(lg: pd.DataFrame, grupo: str, mercado: str, seed: int) -> dict:
    col = f"r_{mercado}"

    def vals(sub):
        a, b = grupos(sub, grupo)
        a = a[col].dropna().to_numpy()
        return a, (b[col].dropna().to_numpy() if b is not None else None)

    d_a, d_b = vals(between(lg, DEV))
    dev = delta(d_a, d_b) if len(d_a) and (d_b is None or len(d_b)) else None
    signo = 1 if grupo == "DISPAR" else (None if dev is None else (1 if dev >= 0 else -1))
    ventanas = []
    for w in TESTS:
        a, b = vals(between(lg, w))
        ventanas.append({"n": len(a), "delta": round(delta(a, b), 4) if len(a) and (b is None or len(b)) else None})
    test = lg[(lg.starting_at >= TESTS[0][0]) & (lg.starting_at < TESTS[-1][1])]
    a, b = vals(test)
    res = {"grupo": grupo, "mercado": mercado, "dev_n": len(d_a), "dev_delta": None if dev is None else round(dev, 4),
           "ventanas": ventanas, "n_prueba": len(a), "tiene_muestra": len(a) >= 30 and all(v["n"] >= 5 for v in ventanas)}
    if not len(a) or (b is not None and not len(b)):
        return {**res, "delta": None, "ic95": None, "p": None}
    rng = np.random.default_rng(seed)
    boot = np.empty(REPS)
    for i in range(REPS):
        boot[i] = rng.choice(a, len(a)).mean() - (rng.choice(b, len(b)).mean() if b is not None else 0.0)
    d = delta(a, b)
    se = float(boot.std()) or 1e-9
    p = float(math.erfc(abs(d) / se / math.sqrt(2)))
    same = signo is not None and all(v["delta"] is not None and v["delta"] * signo > 0 for v in ventanas)
    ic = [round(float(np.percentile(boot, 2.5)), 4), round(float(np.percentile(boot, 97.5)), 4)]
    return {**res, "delta": round(d, 4), "ic95": ic, "p": round(p, 5), "signo_estable": same,
            "ic_excluye_cero": ic[0] > 0 or ic[1] < 0}


def bh(celdas: list[dict], q: float = 0.10) -> None:
    con = sorted([c for c in celdas if c["tiene_muestra"] and c["p"] is not None], key=lambda c: c["p"])
    m = len(con)
    corte = 0
    for i, c in enumerate(con, 1):
        if c["p"] <= q * i / m:
            corte = i
    for i, c in enumerate(con, 1):
        c["bh"] = i <= corte
    for c in celdas:
        c["aprobada"] = bool(c.get("bh") and c.get("signo_estable") and c.get("ic_excluye_cero"))


def real_vs_base(lg: pd.DataFrame, grupo: str) -> dict:
    a, b = grupos(lg, grupo)
    out = {"n": len(a)}
    if b is None or not len(a):
        return out
    for col in ("goles", "corners_total", "tarjetas_total"):
        x, y = a[col].dropna().to_numpy(dtype=float), b[col].dropna().to_numpy(dtype=float)
        if len(x) and len(y):
            out[col] = {"grupo": round(float(x.mean()), 2), "base": round(float(y.mean()), 2)}
    return out


def main() -> None:
    conn = duckdb.connect(str(REPO_ROOT / "data" / "football.duckdb"), read_only=True)
    df = construir(conn)
    nombres = {r[0]: f"{r[2]} {r[1]}" for r in conn.execute("SELECT league_id, name, country FROM leagues").fetchall()}
    resultado, todas = {}, []
    for i, (lid, lg) in enumerate(df.groupby("league_id")):
        celdas = [evaluar(lg, g, m, seed=1000 * i + j) for j, (g, m) in enumerate(CELDAS)]
        todas.extend(celdas)
        resultado[int(lid)] = {"liga": nombres.get(lid, str(lid)), "partidos": len(lg), "final": int(lg["final"].sum()),
                               "ambos": int(lg.ambos.sum()), "dispar": int(lg.dispar.sum()), "celdas": celdas,
                               "real_final": real_vs_base(lg, "FINAL"), "real_ambos": real_vs_base(lg, "AMBOS")}
    bh(todas)
    OUT.write_text(json.dumps({"criterio": "ver docstring", "ligas": resultado}, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"Celdas con muestra: {sum(c['tiene_muestra'] for c in todas)} de {len(todas)}. Aprobadas: {sum(c['aprobada'] for c in todas)}")
    for lid, r in resultado.items():
        print(f"\n{lid} {r['liga']}: partidos {r['partidos']}, final {r['final']}, ambos sin meta {r['ambos']}, dispar {r['dispar']}")
        for key in ("real_final", "real_ambos"):
            print(f"  {key}: {r[key]}")
        for c in r["celdas"]:
            if c["delta"] is None:
                continue
            print(f"  {c['grupo']:6} {c['mercado']:9} dev {c['dev_delta']} ({c['dev_n']}) | "
                  + " ".join(f"{v['delta']}({v['n']})" for v in c["ventanas"])
                  + f" | n {c['n_prueba']} delta {c['delta']:+.3f} ic {c['ic95']} p {c['p']}"
                  + (" MUESTRA" if c["tiene_muestra"] else "") + (" APROBADA" if c["aprobada"] else ""))


if __name__ == "__main__":
    main()
