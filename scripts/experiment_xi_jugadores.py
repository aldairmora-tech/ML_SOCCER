"""Experimento: ¿importa QUIENES juegan, no cuantos cambian?

experiment_voleta_previa rechazo reglas por conteo (rotacion, ausencias, goleador). Aqui se
mide el perfil de cada titular, solo con su pasado, y se separan dos preguntas:
  - efecto real: ¿el partido da mas tarjetas, goles o corners con ese XI?
  - ventaja: ¿queda algo despues de lo que el mercado casi de cierre ya descuenta?
El XI es el real del partido. Las cuotas son anteriores al inicio (mediana unos 45 min antes).

Perfil de un jugador, con todas las ligas sincronizadas y 90 min si falta el dato de un titular:
  tarjetas/90 = (tarjetas + 0.20 * 10) / (minutos/90 + 10)
  goles/90    = (goles + 0.12 * 10) / (minutos/90 + 10)
  corners     = corners de su equipo cuando fue titular, encogidos 10 partidos hacia la media reciente del equipo
  carga       = minutos en los 14 dias previos (solo ligas de la base, sin copas nacionales)
  forma       = goles/90 de sus ultimos 5 partidos - goles/90 de toda su historia
Nivel = suma del XI de ambos equipos. Delta = nivel de cada XI - media de sus 8 XI previos (minimo 5).

Pruebas, fijadas antes de abrir ventanas:
  X1  tarjetas nivel   -> menos tarjetas (veto)      X2  tarjetas delta   -> menos tarjetas (veto)
  X3  goles nivel      -> menos de 3.5 (veto)        X4  goles delta      -> menos de 3.5 (veto)
  X5  corners nivel    -> mas corners                X6  corners delta    -> mas corners
  X7  carga ambos      -> menos de 3.5 (signo DEV)   X8  carga ambos      -> menos tarjetas (signo DEV)
  X9  carga favorito - rival -> gana favorito (veto)
  X10 forma ambos      -> menos de 3.5 (veto)
  X11 favorito con XI mas flojo que el suyo (-delta goles) -> gana favorito (veto)

Patas: una por partido, mercado entre 0.50 y 0.85. Tarjetas y corners: la linea .5 mas cercana a 0.65.
Goles: linea 3.5. Grupo alto: percentil 75 o 90 de la variable, calculado solo en DEV; se elige el de mayor
|delta| en DEV con n alto >= 100. 22 variantes.

Ventanas: tarjetas DEV 2023-07/2024-06, prueba 2024-25, 2025-26 y 2026-27 hasta hoy.
Resto DEV 2022-07/2023-06, prueba 2023-24, 2024-25 y 2025-26.

Aprobacion, todo debe cumplirse:
  1. Delta con el signo esperado en las 3 ventanas.
  2. IC95 del bootstrap del delta acumulado excluye el cero.
  3. Mismo signo en al menos 60% de las ligas con n >= 50 en cada grupo.
  4. El delta supera el p95 de 300 barajados de la variable dentro de liga y ventana.
Se informa aparte si el IC ajustado por las 11 pruebas (99.55%) tambien excluye el cero.

Uso:
    python -m scripts.experiment_xi_jugadores
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import duckdb
import numpy as np
import pandas as pd

from features.cards_target import build_cards_target
from scripts.experiment_voleta_previa import DB_PATH, W_CARDS, W_XI, between, fair_1x2, fair_totals, groups, run_test
from scripts.predict_per_league import SYNCED_LEAGUE_IDS

OUT = Path(__file__).resolve().parents[1] / "picks_log" / "experiment_xi_jugadores.json"
HISTORY_START = "2019-07-01"
START = "2021-07-01"
PRIOR_CARDS, PRIOR_GOALS, PRIOR_NINETIES = 0.20, 0.12, 10.0
N_TESTS = 11
PLACEBOS = 300


@dataclass
class Player:
    minutes: float = 0.0
    goals: float = 0.0
    cards: float = 0.0
    corners: float = 0.0
    starts: int = 0
    recent: deque = field(default_factory=lambda: deque(maxlen=5))
    apps: deque = field(default_factory=deque)

    def cards_rate(self) -> float:
        return (self.cards + PRIOR_CARDS * PRIOR_NINETIES) / (self.minutes / 90 + PRIOR_NINETIES)

    def goals_rate(self) -> float:
        return (self.goals + PRIOR_GOALS * PRIOR_NINETIES) / (self.minutes / 90 + PRIOR_NINETIES)

    def corners_mean(self, team_mean: float) -> float:
        return (self.corners + team_mean * PRIOR_NINETIES) / (self.starts + PRIOR_NINETIES)

    def load(self, when) -> float:
        while self.apps and (when - self.apps[0][0]) > timedelta(days=14):
            self.apps.popleft()
        return sum(m for _, m in self.apps)

    def form(self) -> float:
        if len(self.recent) < 3:
            return 0.0
        minutes = sum(m for _, m in self.recent)
        recent_rate = sum(g for g, _ in self.recent) / max(minutes / 90, 1.0)
        return recent_rate - self.goals_rate()


def player_features(matches) -> pd.DataFrame:
    """Recibe cada XI en orden de fecha. Calcula con el pasado y recien despues actualiza."""
    players: dict = defaultdict(Player)
    team_corners: dict = defaultdict(lambda: deque(maxlen=20))
    team_levels: dict = defaultdict(lambda: {"cards": deque(maxlen=8), "goals": deque(maxlen=8), "corners": deque(maxlen=8)})
    out = []
    for m in matches:
        team, when = m["team_id"], m["when"]
        xi = [players[p] for p in m["starters"]]
        history = team_corners[team]
        team_mean = float(np.mean(history)) if len(history) >= 5 else None
        level = {"cards": sum(p.cards_rate() for p in xi), "goals": sum(p.goals_rate() for p in xi),
                 "corners": float(np.mean([p.corners_mean(team_mean) for p in xi])) if team_mean is not None else np.nan}
        past = team_levels[team]
        row = {"fixture_id": m["fixture_id"], "team_id": team, "carga": float(np.mean([p.load(when) for p in xi])),
               "forma": sum(p.form() for p in xi), **{f"{k}_nivel": v for k, v in level.items()}}
        for key in ("cards", "goals", "corners"):
            row[f"{key}_delta"] = level[key] - float(np.mean(past[key])) if len(past[key]) >= 5 and not np.isnan(level[key]) else np.nan
            if not np.isnan(level[key]):
                past[key].append(level[key])
        out.append(row)

        for pid, minutes in m["minutes"].items():
            p = players[pid]
            goals, cards = m["goals"].get(pid, 0), m["cards"].get(pid, 0)
            p.minutes += minutes
            p.goals += goals
            p.cards += cards
            if minutes > 0:
                p.recent.append((goals, minutes))
                p.apps.append((when, minutes))
        if m["corners"] is not None:
            for pid in m["starters"]:
                players[pid].corners += m["corners"]
                players[pid].starts += 1
            history.append(m["corners"])
    return pd.DataFrame(out)


def load_matches(conn, ids_sql: str) -> list[dict]:
    rows = conn.execute(f"""
        WITH valid AS (SELECT fixture_id, team_id FROM lineup_quality WHERE lineup_confirmed_valid)
        SELECT f.starting_at, l.fixture_id, l.team_id, l.player_id, l.player_name, l.type_id, l.minutes_played,
               f.home_team_id
        FROM lineups l JOIN valid v USING (fixture_id, team_id) JOIN fixtures f USING (fixture_id)
        WHERE l.type_id IN (11, 12) AND f.starting_at >= '{HISTORY_START}' AND f.league_id IN {ids_sql} AND f.home_goals IS NOT NULL
        ORDER BY f.starting_at, l.fixture_id, l.team_id
    """).fetchall()
    events = conn.execute(f"""
        SELECT e.fixture_id, e.participant_id, e.player_name, e.type_id
        FROM events e JOIN fixtures f USING (fixture_id)
        WHERE e.type_id IN (14, 16, 19, 20, 21) AND e.player_name IS NOT NULL
          AND f.starting_at >= '{HISTORY_START}' AND f.league_id IN {ids_sql}
    """).fetchall()
    goals, cards = defaultdict(int), defaultdict(int)
    for fid, team, name, tid in events:
        (goals if tid in (14, 16) else cards)[(fid, team, name)] += 1
    corners = {(fid, loc): v for fid, loc, v in conn.execute("SELECT fixture_id, location, value FROM fixture_statistics WHERE type_id = 34").fetchall()}

    matches, current, key = [], None, None
    for when, fid, team, pid, name, tid, minutes, home in rows:
        if (fid, team) != key:
            if current:
                matches.append(current)
            key = (fid, team)
            current = {"fixture_id": fid, "team_id": team, "when": when, "starters": [], "minutes": {}, "goals": {}, "cards": {},
                       "corners": corners.get((fid, "home" if team == home else "away"))}
        played = minutes if minutes is not None else (90 if tid == 11 else 0)
        if tid == 11:
            current["starters"].append(pid)
        current["minutes"][pid] = played
        if goals.get((fid, team, name)):
            current["goals"][pid] = goals[(fid, team, name)]
        if cards.get((fid, team, name)):
            current["cards"][pid] = cards[(fid, team, name)]
    if current:
        matches.append(current)
    return matches


def load_quotes(conn, ids_sql: str) -> pd.DataFrame:
    return conn.execute(f"""
        SELECT o.fixture_id, o.market_id, TRY_CAST(o.total AS DOUBLE) AS linea, lower(o.label) AS lado,
               median(o.value) AS cuota, count(DISTINCT o.bookmaker_id) AS casas
        FROM odds o JOIN fixtures f USING (fixture_id)
        WHERE o.market_id IN (1, 67, 80, 255) AND o.value > 1.01 AND o.latest_bookmaker_update < f.starting_at
          AND f.starting_at >= '{START}' AND f.league_id IN {ids_sql} AND f.home_goals IS NOT NULL
          AND lower(o.label) IN ('over', 'under', 'home', 'draw', 'away', '1', 'x', '2')
        GROUP BY 1, 2, 3, 4
    """).df()


def nearest_line(totals: pd.DataFrame, column: str) -> pd.DataFrame:
    x = totals[(totals[column] >= 0.5) & (totals[column] <= 0.85) & (totals.linea % 1 == 0.5)].copy()
    x["dist"] = (x[column] - 0.65).abs()
    return x.sort_values("dist").drop_duplicates("fixture_id")


def thresholds(df: pd.DataFrame, var: str, windows: dict) -> list[float]:
    dev = between(df, windows["dev"])[var].dropna()
    return [float(dev.quantile(0.75)), float(dev.quantile(0.90))] if len(dev) else []


def placebo_p95(df: pd.DataFrame, var: str, k: float, windows: dict, veto: bool, sign: int, seed: int = 11) -> dict:
    rng = np.random.default_rng(seed)
    pool = pd.concat([between(df, w) for w in windows["tests"]])[["league_id", "starting_at", "resid", var]].dropna().copy()
    pool["w"] = pool.starting_at.dt.year
    values = []
    for _ in range(PLACEBOS):
        shuffled = pool[var].to_numpy().copy()
        for _, idx in pool.groupby(["league_id", "w"]).indices.items():
            shuffled[idx] = rng.permutation(shuffled[idx])
        mask = shuffled >= k
        d = pool.resid.to_numpy()[mask].mean() - pool.resid.to_numpy()[~mask].mean()
        values.append(sign * (-d if veto else d))
    return {"p95": round(float(np.percentile(values, 95)), 4), "max": round(float(np.max(values)), 4)}


def adjusted_ci(alto: pd.DataFrame, resto: pd.DataFrame, veto: bool, sign: int, seed: int = 13) -> list[float]:
    rng = np.random.default_rng(seed)
    a, b = alto.resid.to_numpy(), resto.resid.to_numpy()
    ds = [sign * (-1 if veto else 1) * (rng.choice(a, len(a)).mean() - rng.choice(b, len(b)).mean()) for _ in range(4000)]
    tail = 100 * 0.05 / N_TESTS / 2
    return [round(float(np.percentile(ds, tail)), 4), round(float(np.percentile(ds, 100 - tail)), 4)]


def evaluate(name: str, df: pd.DataFrame, var: str, windows: dict, veto: bool | None, target: str, baseline: str) -> dict:
    df = df.dropna(subset=[var]).copy()
    result = run_test(name, df, var, thresholds(df, var, windows), windows, veto)
    if "k" not in result:
        return result
    pooled = pd.concat([between(df, w) for w in windows["tests"]])
    alto, resto = groups(pooled, var, result["k"])
    is_veto = bool(veto)
    result["efecto_real"] = {"variable": target, "alto": round(float(alto[target].mean()), 3), "resto": round(float(resto[target].mean()), 3),
                             "referencia_mercado": baseline, "mercado_alto": round(float(alto[baseline].mean()), 3),
                             "mercado_resto": round(float(resto[baseline].mean()), 3),
                             "correlacion": round(float(pooled[[var, target]].corr().iloc[0, 1]), 4)}
    sign = result["signo"]
    result["ic_ajustado_11"] = adjusted_ci(alto, resto, is_veto, sign)
    result["placebo"] = placebo_p95(df, var, result["k"], windows, is_veto, sign)
    observed = result["acumulado"]["delta"] * sign
    result["criterios"]["placebo"] = bool(observed > result["placebo"]["p95"])
    result["aprobada"] = bool(result["aprobada"] and result["criterios"]["placebo"])
    result["sobrevive_ajuste"] = bool(result["ic_ajustado_11"][0] > 0)
    return result


def main() -> None:
    conn = duckdb.connect(str(DB_PATH), read_only=True)
    ids_sql = "(" + ",".join(map(str, SYNCED_LEAGUE_IDS)) + ")"
    fixtures = conn.execute(f"""
        SELECT fixture_id, league_id, starting_at, home_team_id, away_team_id, home_goals, away_goals
        FROM fixtures WHERE league_id IN {ids_sql} AND starting_at >= '{START}' AND home_goals IS NOT NULL
    """).df()
    features = player_features(load_matches(conn, ids_sql))
    print("XI con perfil", len(features), flush=True)
    quotes = load_quotes(conn, ids_sql)
    print("cotizaciones", len(quotes), flush=True)

    home = features.add_prefix("h_").rename(columns={"h_fixture_id": "fixture_id", "h_team_id": "home_team_id"})
    away = features.add_prefix("a_").rename(columns={"a_fixture_id": "fixture_id", "a_team_id": "away_team_id"})
    base = fixtures.merge(home, on=["fixture_id", "home_team_id"]).merge(away, on=["fixture_id", "away_team_id"])
    for var in ("cards_nivel", "cards_delta", "goals_nivel", "goals_delta", "corners_nivel", "corners_delta", "carga", "forma"):
        base[var] = base[f"h_{var}"] + base[f"a_{var}"]
    base["goles"] = base.home_goals + base.away_goals
    corners_total = conn.execute("SELECT fixture_id, sum(value) AS corners FROM fixture_statistics WHERE type_id = 34 GROUP BY 1").df()
    base = base.merge(corners_total, on="fixture_id", how="left")

    cards_target = pd.DataFrame([{"fixture_id": r.fixture_id, "tarjetas": r.cards_total} for r in build_cards_target(conn) if not r.target_uncertain])
    cards = nearest_line(fair_totals(quotes, 255), "p_under").merge(cards_target, on="fixture_id").merge(base, on="fixture_id")
    cards["hit"] = (cards.tarjetas < cards.linea).astype(float)
    cards["p"], cards["cuota"] = cards.p_under, cards.under

    totals = fair_totals(quotes, 80)
    goals = totals[(totals.linea == 3.5) & (totals.p_under >= 0.5) & (totals.p_under <= 0.85)].merge(base, on="fixture_id")
    goals["hit"] = (goals.goles < 3.5).astype(float)
    goals["p"], goals["cuota"] = goals.p_under, goals.under

    corner_totals = fair_totals(quotes, 67)
    corner_totals["p_over"] = 1 - corner_totals.p_under
    corners = nearest_line(corner_totals, "p_over").merge(base, on="fixture_id").dropna(subset=["corners"])
    corners["hit"] = (corners.corners > corners.linea).astype(float)
    corners["p"], corners["cuota"] = corners.p_over, corners.over

    fav = base.merge(fair_1x2(quotes), on="fixture_id")
    is_home = fav.p_home >= fav.p_away
    fav["hit"] = np.where(is_home, fav.home_goals > fav.away_goals, fav.away_goals > fav.home_goals).astype(float)
    fav["p"] = np.where(is_home, fav.p_home, fav.p_away)
    fav["cuota"] = np.where(is_home, fav.c_home, fav.c_away)
    fav["carga_dif"] = np.where(is_home, fav.h_carga - fav.a_carga, fav.a_carga - fav.h_carga)
    fav["xi_flojo"] = -np.where(is_home, fav.h_goals_delta, fav.a_goals_delta)

    for frame in (cards, goals, corners, fav):
        frame["resid"] = frame.hit - frame.p

    tests = [
        ("X1 tarjetas del XI vs menos tarjetas", cards, "cards_nivel", W_CARDS, True, "tarjetas", "linea"),
        ("X2 tarjetas delta vs menos tarjetas", cards, "cards_delta", W_CARDS, True, "tarjetas", "linea"),
        ("X3 goles del XI vs menos de 3.5", goals, "goals_nivel", W_XI, True, "goles", "p_under"),
        ("X4 goles delta vs menos de 3.5", goals, "goals_delta", W_XI, True, "goles", "p_under"),
        ("X5 corners del XI vs mas corners", corners, "corners_nivel", W_XI, False, "corners", "linea"),
        ("X6 corners delta vs mas corners", corners, "corners_delta", W_XI, False, "corners", "linea"),
        ("X7 carga vs menos de 3.5", goals, "carga", W_XI, None, "goles", "p_under"),
        ("X8 carga vs menos tarjetas", cards, "carga", W_CARDS, None, "tarjetas", "linea"),
        ("X9 carga favorito menos rival vs gana favorito", fav, "carga_dif", W_XI, True, "hit", "p"),
        ("X10 forma del XI vs menos de 3.5", goals, "forma", W_XI, True, "goles", "p_under"),
        ("X11 favorito con XI flojo vs gana favorito", fav, "xi_flojo", W_XI, True, "hit", "p"),
    ]
    results = []
    for args in tests:
        r = evaluate(*args)
        results.append(r)
        print(r["prueba"], "aprobada", r["aprobada"], "delta", (r.get("acumulado") or {}).get("delta"), "ic", r.get("ic95_delta"), flush=True)
    OUT.write_text(json.dumps({"variantes": 22, "resultados": results}, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Guardado en {OUT}")


if __name__ == "__main__":
    main()
