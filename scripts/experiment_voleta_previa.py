"""Experimento: lo que se ve cerca del inicio (arbitro y XI), ¿cambia una pata de voleta?

Decide las reglas de la revision previa de /voletas. Compara el resultado real contra
el mercado casi de cierre (cuotas anteriores al inicio, mediana entre casas, sin margen).
Ese mercado ya vio buena parte del XI: lo que se mide es si queda algo tras su reaccion,
que es el escenario de quien apuesta unos minutos antes. No prueba si la noticia movio
la cuota, porque `odds` guarda una sola cotizacion por linea. El XI es el real del partido.

Pruebas, fijadas antes de abrir ventanas:
  T1 arbitro -> menos tarjetas. Grupo alto: tasa del arbitro - media de liga >= k, k en {0.25, 0.5},
     muestra efectiva >= 15. Cambio antes de abrir sus ventanas de prueba: con {0.5, 1.0} y n>=100 no habia
     muestra en DEV (68 y 0), asi que T1 usa {0.25, 0.5} y n>=50. Delta = residuo(resto) - residuo(alto). Positivo: vetar sirve.
  T2 rotacion -> menos de 3.5 goles. Grupo alto: el favorito cambia >= k titulares respecto a su
     partido anterior, k en {3, 4, 5}. Delta = residuo(alto) - residuo(resto). Positivo: el under
     mejora con rotacion; negativo: empeora. El signo se fija en DEV.
  T3 ausencias -> gana el favorito. Grupo alto: faltan >= k de sus 11 mas usados en sus 8 partidos
     previos, k en {2, 3, 4}. Delta = residuo(resto) - residuo(alto). Positivo: vetar sirve.

  T4 y T5, agregadas despues de ver T2 y T3 rechazadas, y antes de abrirlas: el conteo no distingue a una
     figura. Grupo alto: falta el goleador del favorito (mas goles en sus 10 partidos previos, minimo 3).
     T4 mide gana el favorito (delta como T3). T5 mide menos de 3.5 goles (signo fijado en DEV, como T2).

Residuo = acierto - probabilidad de mercado. En T1 y T2 se usa una pata por partido con mercado
entre 0.50 y 0.85 (en T1, la linea mas cercana a 0.65).

Ventanas por fecha:
  T1: DEV 2023-07/2024-06. Prueba 2024-07/2025-06, 2025-07/2026-06, 2026-07/hoy (tarjetas fiables desde 2023).
  T2 y T3: DEV 2022-07/2023-06. Prueba 2023-07/2024-06, 2024-07/2025-06, 2025-07/2026-06.

Regla de seleccion en DEV: el k con mayor |delta| y n del grupo alto >= 100.

Criterio de aprobacion (todo debe cumplirse), para cada prueba:
  1. Delta con el signo esperado en las 3 ventanas de prueba.
  2. IC95 del bootstrap por partido (2,000 repeticiones) del delta acumulado excluye el cero.
  3. Mismo signo en al menos 60% de las ligas con n>=50 en cada grupo.

Se agrupan ligas porque es una regla de revision de patas, no un cambio de modelo: no se
sirve ni se ajusta nada por liga. Variantes: 4 + 3 + 3 + 1 + 1 = 12. Si no se aprueba, no entra como
regla; se describe solo como informacion. Tampoco prueba nada sobre noticias, que no tienen historico.

Uso:
    python -m scripts.experiment_voleta_previa
"""

from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict, deque
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import duckdb
import numpy as np
import pandas as pd

from features.build_referee_features import build_referee_card_rate_features
from features.cards_target import build_cards_target
from features.referee import RefereeFeatureConfig, RefereeWindowStrategy
from scripts.predict_per_league import SYNCED_LEAGUE_IDS

REPO_ROOT = Path(__file__).resolve().parents[1]
DB_PATH = REPO_ROOT / "data" / "football.duckdb"
OUT = REPO_ROOT / "picks_log" / "experiment_voleta_previa.json"
START = "2021-07-01"
REPS = 2000
MIN_ALTO_DEV = 100
MIN_LIGA = 50
W_CARDS = {"dev": ("2023-07-01", "2024-07-01"), "tests": [("2024-07-01", "2025-07-01"), ("2025-07-01", "2026-07-01"), ("2026-07-01", "2027-07-01")]}
W_XI = {"dev": ("2022-07-01", "2023-07-01"), "tests": [("2023-07-01", "2024-07-01"), ("2024-07-01", "2025-07-01"), ("2025-07-01", "2026-07-01")]}


def load_quotes(conn, ids_sql: str) -> pd.DataFrame:
    """Mediana entre casas por partido, mercado, linea y lado. Solo cuotas anteriores al inicio."""
    return conn.execute(f"""
        SELECT o.fixture_id, o.market_id, TRY_CAST(o.total AS DOUBLE) AS linea, lower(o.label) AS lado,
               median(o.value) AS cuota, count(DISTINCT o.bookmaker_id) AS casas,
               median(date_diff('minute', o.latest_bookmaker_update, f.starting_at)) AS min_antes
        FROM odds o JOIN fixtures f USING (fixture_id)
        WHERE o.market_id IN (1, 80, 255) AND o.value > 1.01 AND o.latest_bookmaker_update < f.starting_at
          AND f.starting_at >= '{START}' AND f.league_id IN {ids_sql} AND f.home_goals IS NOT NULL
          AND lower(o.label) IN ('over', 'under', 'home', 'draw', 'away', '1', 'x', '2')
        GROUP BY 1, 2, 3, 4
    """).df()


def fair_totals(q: pd.DataFrame, market: int) -> pd.DataFrame:
    x = q[(q.market_id == market) & q.linea.notna() & (q.casas >= 2)].pivot_table(index=["fixture_id", "linea"], columns="lado", values="cuota")
    x = x.dropna(subset=["over", "under"]).reset_index()
    x["p_under"] = (1 / x.under) / (1 / x.under + 1 / x.over)
    return x


def fair_1x2(q: pd.DataFrame) -> pd.DataFrame:
    x = q[(q.market_id == 1) & (q.casas >= 2)].copy()
    x["lado"] = x.lado.replace({"1": "home", "x": "draw", "2": "away"})
    x = x.pivot_table(index="fixture_id", columns="lado", values="cuota").dropna(subset=["home", "draw", "away"])
    s = 1 / x.home + 1 / x.draw + 1 / x.away
    return pd.DataFrame({"p_home": 1 / x.home / s, "p_away": 1 / x.away / s, "c_home": x.home, "c_away": x.away}).reset_index()


def lineup_features(conn, ids_sql: str) -> pd.DataFrame:
    """Cambios respecto al partido anterior y ausentes entre los 11 mas usados, solo con el pasado de cada equipo."""
    rows = conn.execute(f"""
        WITH valid AS (SELECT fixture_id, team_id FROM lineup_quality WHERE lineup_confirmed_valid)
        SELECT f.starting_at, l.fixture_id, l.team_id, l.player_id
        FROM lineups l JOIN valid v USING (fixture_id, team_id) JOIN fixtures f USING (fixture_id)
        WHERE l.type_id = 11 AND f.starting_at >= '{START}' AND f.league_id IN {ids_sql}
        ORDER BY f.starting_at, l.fixture_id
    """).df()
    out = []
    for team, g in rows.groupby("team_id", sort=False):
        history: deque = deque(maxlen=8)
        for (when, fid), xi in g.groupby(["starting_at", "fixture_id"], sort=True):
            players = set(xi.player_id)
            cambios = ausentes = np.nan
            if history:
                gap = (when - history[-1][0]).days
                if gap <= 30:
                    cambios = 11 - len(players & history[-1][1])
            if len(history) >= 5:
                top = [p for p, _ in Counter(p for _, xi_ in history for p in xi_).most_common(11)]
                ausentes = sum(p not in players for p in top)
            out.append((fid, team, cambios, ausentes))
            history.append((when, players))
    return pd.DataFrame(out, columns=["fixture_id", "team_id", "cambios", "ausentes"])


def scorer_features(conn, ids_sql: str) -> pd.DataFrame:
    """1 si el goleador del equipo en sus 10 partidos previos (minimo 3 goles) no es titular; 0 si lo es."""
    xi = conn.execute(f"""
        WITH valid AS (SELECT fixture_id, team_id FROM lineup_quality WHERE lineup_confirmed_valid)
        SELECT f.starting_at, l.fixture_id, l.team_id, l.player_name
        FROM lineups l JOIN valid v USING (fixture_id, team_id) JOIN fixtures f USING (fixture_id)
        WHERE l.type_id = 11 AND f.starting_at >= '{START}' AND f.league_id IN {ids_sql}
    """).df()
    goals = conn.execute(f"""
        SELECT e.fixture_id, e.participant_id AS team_id, e.player_name, count(*) AS goles
        FROM events e JOIN fixtures f USING (fixture_id)
        WHERE e.type_id IN (14, 16) AND e.player_name IS NOT NULL AND f.starting_at >= '{START}' AND f.league_id IN {ids_sql}
        GROUP BY 1, 2, 3
    """).df()
    by_match = defaultdict(list)
    for r in goals.itertuples(index=False):
        by_match[(r.fixture_id, r.team_id)].append((r.player_name, r.goles))
    out = []
    for team, g in xi.groupby("team_id", sort=False):
        history: deque = deque(maxlen=10)
        for (_, fid), rows in g.groupby(["starting_at", "fixture_id"], sort=True):
            totals = Counter()
            for match in history:
                for name, n in match:
                    totals[name] += n
            ausente = np.nan
            if len(history) == 10 and totals:
                top, n = sorted(totals.items(), key=lambda kv: (-kv[1], kv[0]))[0]
                if n >= 3:
                    ausente = float(top not in set(rows.player_name))
            out.append((fid, team, ausente))
            history.append(by_match.get((fid, team), []))
    return pd.DataFrame(out, columns=["fixture_id", "team_id", "goleador_ausente"])


def between(df: pd.DataFrame, window: tuple[str, str]) -> pd.DataFrame:
    return df[(df.starting_at >= window[0]) & (df.starting_at < window[1])]


def groups(df: pd.DataFrame, var: str, k: float) -> tuple[pd.DataFrame, pd.DataFrame]:
    return df[df[var] >= k], df[df[var] < k]


def signed_delta(alto: pd.DataFrame, resto: pd.DataFrame, veto: bool) -> float:
    d = alto.resid.mean() - resto.resid.mean()
    return -d if veto else d


def describe(alto: pd.DataFrame, resto: pd.DataFrame, veto: bool) -> dict:
    return {
        "n_alto": len(alto), "n_resto": len(resto), "delta": round(float(signed_delta(alto, resto, veto)), 4),
        "acierto_alto": round(float(alto.hit.mean()), 4), "acierto_resto": round(float(resto.hit.mean()), 4),
        "mercado_alto": round(float(alto.p.mean()), 4), "mercado_resto": round(float(resto.p.mean()), 4),
        "roi_alto": round(float((alto.hit * alto.cuota - 1).mean()), 4), "roi_resto": round(float((resto.hit * resto.cuota - 1).mean()), 4),
    }


def bootstrap(alto: pd.DataFrame, resto: pd.DataFrame, veto: bool, seed: int = 7) -> list[float]:
    rng = np.random.default_rng(seed)
    a, b = alto.resid.to_numpy(), resto.resid.to_numpy()
    ds = np.empty(REPS)
    for i in range(REPS):
        d = rng.choice(a, len(a)).mean() - rng.choice(b, len(b)).mean()
        ds[i] = -d if veto else d
    return [round(float(np.percentile(ds, 2.5)), 4), round(float(np.percentile(ds, 97.5)), 4)]


def run_test(name: str, df: pd.DataFrame, var: str, ks: list[float], windows: dict, veto: bool | None, min_dev: int = MIN_ALTO_DEV) -> dict:
    dev = between(df, windows["dev"])
    candidates = {}
    for k in ks:
        alto, resto = groups(dev, var, k)
        if len(alto) >= min_dev and len(resto) >= min_dev:
            candidates[k] = describe(alto, resto, bool(veto))
    if not candidates:
        return {"prueba": name, "aprobada": False, "motivo": "sin muestra en DEV", "dev": {}}
    k = max(candidates, key=lambda c: abs(candidates[c]["delta"]))
    # En T2 el signo esperado sale de DEV; se expresa como positivo.
    sign = 1 if candidates[k]["delta"] >= 0 else -1
    if veto is not None:
        sign = 1
    tests = []
    pool = []
    for w in windows["tests"]:
        sub = between(df, w)
        alto, resto = groups(sub, var, k)
        tests.append({"ventana": list(w), **describe(alto, resto, bool(veto))})
        pool.append(sub)
    pooled = pd.concat(pool)
    alto, resto = groups(pooled, var, k)
    ci = bootstrap(alto, resto, bool(veto))
    leagues = defaultdict(dict)
    agree = total = 0
    for lg, sub in pooled.groupby("league_id"):
        a, r = groups(sub, var, k)
        if len(a) >= MIN_LIGA and len(r) >= MIN_LIGA:
            total += 1
            agree += sign * signed_delta(a, r, bool(veto)) > 0
    c1 = all(sign * t["delta"] > 0 for t in tests)
    c2 = ci[0] > 0 if sign > 0 else ci[1] < 0
    c3 = total > 0 and agree / total >= 0.6
    return {"prueba": name, "k": k, "signo": sign, "dev": candidates, "pruebas": tests,
            "acumulado": describe(alto, resto, bool(veto)), "ic95_delta": ci,
            "ligas_mismo_signo": f"{agree}/{total}",
            "criterios": {"3_ventanas": bool(c1), "ic95": bool(c2), "ligas": bool(c3)}, "aprobada": bool(c1 and c2 and c3)}


def main() -> None:
    conn = duckdb.connect(str(DB_PATH), read_only=True)
    ids_sql = "(" + ",".join(map(str, SYNCED_LEAGUE_IDS)) + ")"
    fixtures = conn.execute(f"""
        SELECT fixture_id, league_id, starting_at, home_team_id, away_team_id, home_goals, away_goals
        FROM fixtures WHERE league_id IN {ids_sql} AND starting_at >= '{START}' AND home_goals IS NOT NULL
    """).df()
    print("partidos", len(fixtures), flush=True)
    quotes = load_quotes(conn, ids_sql)
    print("cotizaciones", len(quotes), "mediana min antes del inicio", quotes.min_antes.median(), flush=True)
    x12 = fair_1x2(quotes)
    goals = fair_totals(quotes, 80)
    cards = fair_totals(quotes, 255)

    # T1
    target = [r for r in build_cards_target(conn) if not r.target_uncertain]
    ref = build_referee_card_rate_features(target, RefereeFeatureConfig(strategy=RefereeWindowStrategy.FULL_HISTORY_SHRINKAGE, min_sample=15.0))
    ref_df = pd.DataFrame([{"fixture_id": r.fixture_id, "ref_delta": r.referee_card_rate - r.league_mean_cards_prior, "eff": r.referee_effective_sample} for r in ref])
    tot = pd.DataFrame([{"fixture_id": r.fixture_id, "tarjetas": r.cards_total} for r in target])
    c = cards[(cards.p_under >= 0.5) & (cards.p_under <= 0.85) & (cards.linea % 1 == 0.5)].copy()
    c["dist"] = (c.p_under - 0.65).abs()
    c = c.sort_values("dist").drop_duplicates("fixture_id")
    t1 = c.merge(tot, on="fixture_id").merge(ref_df, on="fixture_id").merge(fixtures, on="fixture_id")
    t1 = t1[t1.eff >= 15].copy()
    t1["hit"] = (t1.tarjetas < t1.linea).astype(float)
    t1["p"], t1["cuota"] = t1.p_under, t1.under
    t1["resid"] = t1.hit - t1.p
    print("T1 filas", len(t1), flush=True)

    # T2 y T3: variables del favorito
    xi = lineup_features(conn, ids_sql)
    print("XI filas", len(xi), flush=True)
    fav = fixtures.merge(x12, on="fixture_id")
    fav["fav_local"] = fav.p_home >= fav.p_away
    fav["fav_team"] = np.where(fav.fav_local, fav.home_team_id, fav.away_team_id)
    fav = fav.merge(xi, left_on=["fixture_id", "fav_team"], right_on=["fixture_id", "team_id"])

    g = goals[(goals.linea == 3.5) & (goals.p_under >= 0.5) & (goals.p_under <= 0.85)]
    t2 = fav.merge(g, on="fixture_id").dropna(subset=["cambios"]).copy()
    t2["hit"] = ((t2.home_goals + t2.away_goals) < 3.5).astype(float)
    t2["p"], t2["cuota"] = t2.p_under, t2.under
    t2["resid"] = t2.hit - t2.p

    t3 = fav.dropna(subset=["ausentes"]).copy()
    t3["hit"] = np.where(t3.fav_local, t3.home_goals > t3.away_goals, t3.away_goals > t3.home_goals).astype(float)
    t3["p"] = np.where(t3.fav_local, t3.p_home, t3.p_away)
    t3["cuota"] = np.where(t3.fav_local, t3.c_home, t3.c_away)
    t3["resid"] = t3.hit - t3.p

    scorers = scorer_features(conn, ids_sql)
    t4 = t3.merge(scorers, left_on=["fixture_id", "fav_team"], right_on=["fixture_id", "team_id"], suffixes=("", "_g")).dropna(subset=["goleador_ausente"])
    t5 = t2.merge(scorers, left_on=["fixture_id", "fav_team"], right_on=["fixture_id", "team_id"], suffixes=("", "_g")).dropna(subset=["goleador_ausente"])

    # Diagnostico sin resultados: cobertura de T1 por ventana.
    for w in [W_CARDS["dev"], *W_CARDS["tests"]]:
        sub = between(t1, w)
        print("T1 cobertura", w[0], len(sub), "alto>=0.5", int((sub.ref_delta >= 0.5).sum()), "alto>=1.0", int((sub.ref_delta >= 1.0).sum()),
              "p50 ref_delta", round(float(sub.ref_delta.median()), 2) if len(sub) else None, flush=True)

    results = [
        run_test("T1 arbitro alto vs menos tarjetas", t1, "ref_delta", [0.25, 0.5], W_CARDS, True, min_dev=50),
        run_test("T2 rotacion favorito vs menos de 3.5 goles", t2, "cambios", [3, 4, 5], W_XI, None),
        run_test("T3 ausencias favorito vs gana favorito", t3, "ausentes", [2, 3, 4], W_XI, True),
        run_test("T4 falta el goleador vs gana favorito", t4, "goleador_ausente", [1], W_XI, True),
        run_test("T5 falta el goleador vs menos de 3.5 goles", t5, "goleador_ausente", [1], W_XI, None),
    ]
    payload = {"mediana_min_antes_inicio": float(quotes.min_antes.median()), "variantes": 12, "resultados": results}
    OUT.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(payload, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
