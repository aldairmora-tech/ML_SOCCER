"""Candidatos de voleta (combinada de 2-3 partidos, cuota total ~1.8-3.0) por
liga, desde las predicciones del modelo + cuotas reales, con el contexto
reciente de cada partido para que la capa cualitativa (skill /voletas)
tome la decision final.

Mercados: ademas de los 3 de produccion (1X2, corners O/U, tarjetas O/U),
deriva del MISMO modelo (lambdas de goles Dixon-Coles, mus NB de corners y
tarjetas) doble oportunidad, handicap asiatico, goles O/U, ambos marcan,
goles/corners/tarjetas por equipo, handicap de corners y de tarjetas, y
"mas corners". Solo lineas .5 (sin push), para que la probabilidad de la
pata sea exacta y la cuota combinada sea el producto simple.

Cada pata lleva:
  - p_modelo y p_mercado (consenso des-vigorizado de las casas);
  - `respaldo`: validada (regla de produccion probada en 2-3 ventanas),
    neutral, sin_backtest (mercado derivado nunca backtesteado),
    rechazada_global (AH/DC 0-for-29, 1X2 apagado por ROI en vivo) o
    rechazada_liga (excluida en LEAGUE_SELECTION_OVERRIDES; se descarta).
La probabilidad de la voleta usa p_mezcla = (p_modelo + p_mercado) / 2:
el mercado le gana al modelo en log-loss en las 29 ligas, asi que el
modelo solo inclina, no manda.

ADVERTENCIA: una combinada multiplica el margen de la casa. Nada de esto
esta validado todavia; por eso cada voleta final se loguea y se liquida
con scripts/settle_voletas.py para medir si la capa cualitativa aporta.

Uso:
    python -m scripts.build_voletas --date 2026-11-02 --fetch-odds
    python -m scripts.build_voletas --date 2026-11-02 --league-ids 564 384 --news
"""

from __future__ import annotations

import argparse
import itertools
import json
import math
import re
import statistics
import sys
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import duckdb
import httpx

from models.count_lines import build_count_matrix
from models.score_lines import build_score_matrix, tau
from scripts.generate_picks_per_league import LEAGUE_SELECTION_OVERRIDES
from scripts.predict_per_league import ARTIFACTS_DIR, LEAGUE_REGISTRY, load_manifest

REPO_ROOT = Path(__file__).resolve().parents[1]
DB_PATH = REPO_ROOT / "data" / "football.duckdb"
PICKS_LOG_DIR = REPO_ROOT / "picks_log"
ODDS_CACHE_DIR = REPO_ROOT / "data" / "raw" / "odds_extra"
PREFERRED_BOOKMAKER_ID = 35  # 1xbet, misma casa que produccion

CORNERS_TYPE_ID, YELLOW_TYPE_ID, RED_TYPE_ID = 34, 84, 83

FAMILY = {"goals": "goles", "corners": "corners", "cards": "tarjetas"}
MARKET_FAMILY = {
    "1x2": "goals", "dc": "goals", "goals_ah": "goals", "goals_total": "goals", "btts": "goals",
    "goals_team_home": "goals", "goals_team_away": "goals",
    "corners_total": "corners", "corners_team_home": "corners", "corners_team_away": "corners",
    "corners_ah": "corners", "corners_1x2": "corners",
    "cards_total": "cards", "cards_team_home": "cards", "cards_team_away": "cards", "cards_ah": "cards",
}
OU_MARKETS = {80: "goals_total", 67: "corners_total", 255: "cards_total", 20: "goals_team_home", 21: "goals_team_away"}
TEAM_MARKETS = {86: "goals_team", 74: "corners_team", 281: "cards_team"}
AH_MARKETS = {6: "goals_ah", 62: "corners_ah", 273: "cards_ah"}
THREE_WAY = {1: "1x2", 269: "corners_1x2"}
# Mercados que casi solo cotiza una casa (bet365): exigir 2 los borraria siempre.
SINGLE_BOOK_MARKETS = {"corners_team_home", "corners_team_away", "cards_team_home", "cards_team_away", "cards_ah"}
# Con el mercado ganandole al modelo, una discrepancia enorme suele ser error
# del modelo (sobre todo en mercados por equipo nunca calibrados), no ventaja:
# el edge suma al puntaje solo hasta EDGE_CAP y sobre EDGE_SUSPICIOUS se marca.
EDGE_CAP, EDGE_SUSPICIOUS = 0.06, 0.12
RESPALDO_BONUS = {"validada": 0.03, "neutral": 0.0, "sin_backtest": -0.01, "rechazada_global": -0.03}


# ---------------------------------------------------------------- modelo

def model_params(league_id: int) -> dict:
    manifest = load_manifest(league_id)
    goals = manifest["markets"]["goals"]
    rho = 0.0
    if goals["model"] != "team_poisson":
        rho = json.loads((ARTIFACTS_DIR / goals["artifact"]).read_text(encoding="utf-8"))[str(league_id)]["rho"]
    alphas = {}
    for m in ("corners", "cards"):
        alphas[m] = json.loads((ARTIFACTS_DIR / manifest["markets"][m]["meta"]).read_text(encoding="utf-8"))["alpha"]
    return {"rho": rho, **alphas}


def _normalized(matrix: list[list[float]]) -> list[list[float]]:
    s = sum(map(sum, matrix))
    return [[c / s for c in row] for row in matrix]


def match_matrices(pred: dict, params: dict) -> dict:
    g, c, k = pred["goals"], pred["corners"], pred["cards"]
    goals = build_score_matrix(g["lambda_home"], g["lambda_away"], 10)
    # Igual que produccion (backtest_asian_handicap.goal_diff_distribution):
    # los modelos DC aplican tau dos veces; team_poisson (rho=0) ninguna.
    applications = 2 if params["rho"] else 0
    for i in range(2):
        for j in range(2):
            goals[i][j] *= tau(i, j, g["lambda_home"], g["lambda_away"], params["rho"]) ** applications
    return {
        "goals": _normalized(goals),
        "corners": _normalized(build_count_matrix(c["mu_home"], params["corners"], c["mu_away"], params["corners"], 25)),
        "cards": _normalized(build_count_matrix(k["mu_home"], params["cards"], k["mu_away"], params["cards"], 15)),
    }


def model_prob(matrices: dict, mk: str, sel: str, line: float | None) -> float:
    m = matrices[MARKET_FAMILY[mk]]
    kind = mk.split("_", 1)[1] if "_" in mk else mk
    if mk == "dc":
        kind = "dc"

    def ok(i: int, j: int) -> bool:
        if kind == "total":
            return (i + j > line) == (sel == "over")
        if kind == "team_home":
            return (i > line) == (sel == "over")
        if kind == "team_away":
            return (j > line) == (sel == "over")
        if kind == "ah":
            return (i - j + line > 0) == (sel == "home")
        if kind in ("1x2", "x2"):
            return {"home": i > j, "draw": i == j, "away": i < j}[sel]
        if kind == "dc":
            return {"1X": i >= j, "X2": i <= j, "12": i != j}[sel]
        if kind == "btts":
            return (i > 0 and j > 0) == (sel == "yes")
        raise ValueError(mk)

    return sum(p for i, row in enumerate(m) for j, p in enumerate(row) if ok(i, j))


# ---------------------------------------------------------------- cuotas

def _num(raw) -> float | None:
    if raw is None:
        return None
    s = str(raw).strip()
    if not s or "/" in s or "," in s:
        return None
    found = re.findall(r"[-+]?\d+(?:\.\d+)?", s)
    return float(found[-1]) if len(found) == 1 else None


def _is_half(x: float | None) -> bool:
    return x is not None and abs((x * 2) % 2 - 1) < 1e-9


def _side(text) -> str | None:
    t = str(text or "").strip().lower()
    if t.startswith("over"):
        return "over"
    if t.startswith("under"):
        return "under"
    return None


def load_db_odds(conn, fixture_id: int) -> list[dict]:
    rows = conn.execute(
        "SELECT bookmaker_id, market_id, label, total, handicap, value FROM odds WHERE fixture_id = ?", [fixture_id]
    ).fetchall()
    return [{"bookmaker_id": r[0], "market_id": r[1], "label": r[2], "total": r[3], "handicap": r[4], "value": r[5]} for r in rows]


def fetch_extra_odds(fixture_id: int, max_age_hours: float) -> list[dict] | None:
    """Todos los mercados del fixture (la API los devuelve juntos). Cache en
    data/raw/odds_extra/ para no gastar requests en corridas repetidas."""
    ODDS_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path = ODDS_CACHE_DIR / f"{fixture_id}.json"
    if path.exists():
        cached = json.loads(path.read_text(encoding="utf-8"))
        if datetime.now() - datetime.fromisoformat(cached["fetched_at"]) < timedelta(hours=max_age_hours):
            return cached["data"]
    from ingest.config import load_settings
    settings = load_settings()
    try:
        r = httpx.get(settings.base_url + f"football/odds/pre-match/fixtures/{fixture_id}",
                      params={"api_token": settings.api_token}, timeout=40)
        r.raise_for_status()
    except httpx.HTTPError as e:
        print(f"  [fixture {fixture_id}] no se pudieron traer cuotas extra: {type(e).__name__}")
        return json.loads(path.read_text(encoding="utf-8"))["data"] if path.exists() else None
    keep = set(OU_MARKETS) | set(TEAM_MARKETS) | set(AH_MARKETS) | set(THREE_WAY) | {2, 14}
    data = [
        {k: x.get(k) for k in ("bookmaker_id", "market_id", "label", "total", "handicap", "value", "stopped")}
        for x in r.json().get("data", []) if x.get("market_id") in keep
    ]
    path.write_text(json.dumps({"fetched_at": datetime.now().isoformat(), "data": data}), encoding="utf-8")
    return data


def _ah_conventions(rows: list[dict]) -> dict[tuple, str]:
    """Misma idea que backtest_asian_handicap.detect_conventions pero dentro
    de UN fixture: por (casa, mercado, estilo de etiqueta), que emparejamiento
    local/visitante da un overround sano (1.00-1.15)."""
    quotes: dict[tuple, dict[tuple[str, float], float]] = defaultdict(dict)
    for x in rows:
        if x["market_id"] not in AH_MARKETS:
            continue
        h = _num(x["handicap"])
        label = str(x["label"])
        if h is None or label not in ("Home", "Away", "1", "2"):
            continue
        style = "HA" if label in ("Home", "Away") else "12"
        quotes[(x["bookmaker_id"], x["market_id"], style)][(label, h)] = float(x["value"])
    conventions = {}
    for key, m in quotes.items():
        same = opposite = 0
        for (label, h), v in m.items():
            if label not in ("Home", "1") or h == 0:
                continue
            away = "Away" if label == "Home" else "2"
            if (away, h) in m and 1.0 <= 1 / v + 1 / m[(away, h)] <= 1.15:
                same += 1
            if (away, -h) in m and 1.0 <= 1 / v + 1 / m[(away, -h)] <= 1.15:
                opposite += 1
        if same != opposite:
            conventions[key] = "home" if same > opposite else "own"
    return conventions


def normalize_quotes(rows: list[dict]) -> dict[tuple, dict[int, float]]:
    """(mercado, seleccion, linea) -> {casa: cuota}. Lineas de handicap
    siempre expresadas como handicap DEL LOCAL."""
    conventions = _ah_conventions(rows)
    out: dict[tuple, dict[int, float]] = defaultdict(dict)
    for x in rows:
        if x.get("stopped") or x["value"] is None or float(x["value"]) <= 1.01:
            continue
        mid, label, book, v = x["market_id"], str(x["label"] or ""), x["bookmaker_id"], float(x["value"])
        low = label.strip().lower()
        key = None
        if mid in THREE_WAY:
            sel = {"home": "home", "1": "home", "draw": "draw", "x": "draw", "away": "away", "2": "away"}.get(low)
            key = (THREE_WAY[mid], sel, None) if sel else None
        elif mid == 2:
            sel = {"home/draw": "1X", "draw/away": "X2", "home/away": "12"}.get(low)
            key = ("dc", sel, None) if sel else None
        elif mid == 14:
            key = ("btts", low, None) if low in ("yes", "no") else None
        elif mid in OU_MARKETS:
            line, side = _num(x["total"]), _side(label)
            key = (OU_MARKETS[mid], side, line) if side and _is_half(line) else None
        elif mid in TEAM_MARKETS:
            line, side = _num(x["total"]), _side(x["total"])
            team = {"1": "home", "2": "away", "home": "home", "away": "away"}.get(low)
            key = (f"{TEAM_MARKETS[mid]}_{team}", side, line) if team and side and _is_half(line) else None
        elif mid in AH_MARKETS:
            h = _num(x["handicap"])
            style = "HA" if label in ("Home", "Away") else "12"
            conv = conventions.get((book, mid, style))
            if h is not None and conv and _is_half(h) and label in ("Home", "Away", "1", "2"):
                if label in ("Home", "1"):
                    key = (AH_MARKETS[mid], "home", h)
                else:
                    key = (AH_MARKETS[mid], "away", h if conv == "home" else -h)
        if key:
            out[key][book] = max(v, out[key].get(book, 0.0))
    return out


def aggregate(quotes: dict[int, float], min_books: int, max_dev: float = 0.10) -> dict | None:
    """Mediana entre casas; descarta cuotas >10% sobre la mediana (cuotas
    erroneas fabricaron edges falsos en el backtest de AH)."""
    if len(quotes) < min_books:
        return None
    med = statistics.median(quotes.values())
    clean = {b: v for b, v in quotes.items() if v <= med * (1 + max_dev)}
    if len(clean) < min_books:
        return None
    med = statistics.median(clean.values())
    best_book = max(clean, key=clean.get)
    ref_book = PREFERRED_BOOKMAKER_ID if PREFERRED_BOOKMAKER_ID in clean else None
    return {
        "mediana": med, "mejor": clean[best_book], "casa_mejor": best_book,
        "ref": clean[ref_book] if ref_book else med, "casa_ref": ref_book or "mediana",
        "n_casas": len(clean),
    }


COMPLEMENT = {"over": "under", "under": "over", "yes": "no", "no": "yes", "home": "away", "away": "home"}


def market_prob(key: tuple, agg: dict[tuple, dict]) -> tuple[float, bool]:
    """Probabilidad des-vigorizada del consenso. (p, exacta?)."""
    mk, sel, line = key
    if mk in ("1x2", "corners_1x2", "dc"):
        base = "1x2" if mk == "dc" else mk
        legs = {s: agg.get((base, s, None)) for s in ("home", "draw", "away")}
        if all(legs.values()):
            inv = {s: 1 / a["mediana"] for s, a in legs.items()}
            tot = sum(inv.values())
            p = {s: v / tot for s, v in inv.items()}
            if mk == "dc":
                return {"1X": p["home"] + p["draw"], "X2": p["draw"] + p["away"], "12": p["home"] + p["away"]}[sel], True
            return p[sel], True
    else:
        comp = agg.get((mk, COMPLEMENT.get(sel), line))
        if comp:
            a, b = 1 / agg[key]["mediana"], 1 / comp["mediana"]
            return a / (a + b), True
    return 1 / (agg[key]["mediana"] * 1.06), False


# ---------------------------------------------------------------- respaldo y etiquetas

def respaldo(league_id: int, mk: str, sel: str, line: float | None) -> str:
    ov = LEAGUE_SELECTION_OVERRIDES.get(league_id, {})
    excluded = ov.get("exclude_markets", set())
    if mk == "corners_total":
        if "Corners Over/Under" in excluded or sel in ov.get("exclude_corners_sides", set()):
            return "rechazada_liga"
        allowed = ov.get("corners_lines_allowed")
        return "validada" if allowed and line in allowed else "neutral"
    if mk == "cards_total":
        return "rechazada_liga" if "Cards Over/Under" in excluded else "neutral"
    if mk == "1x2":
        if "1X2 (goles)" in excluded or sel in ov.get("exclude_1x2_sides", set()):
            return "rechazada_liga"
        return "rechazada_global"
    if mk in ("goals_ah", "dc"):
        return "rechazada_global"
    return "sin_backtest"


def leg_text(mk: str, sel: str, line: float | None, home: str, away: str) -> str:
    team = {"home": home, "away": away}
    unit = {"goals": "goles", "corners": "corners", "cards": "tarjetas"}[MARKET_FAMILY[mk]]
    mas_menos = {"over": "Más", "under": "Menos"}
    if mk == "1x2":
        return {"home": f"Gana {home}", "draw": "Empate", "away": f"Gana {away}"}[sel]
    if mk == "dc":
        return {"1X": f"{home} o empate", "X2": f"{away} o empate", "12": f"{home} o {away} (sin empate)"}[sel]
    if mk == "btts":
        return f"Ambos marcan: {'Sí' if sel == 'yes' else 'No'}"
    if mk == "corners_1x2":
        return {"home": f"Más corners: {home}", "draw": "Mismos corners", "away": f"Más corners: {away}"}[sel]
    if mk.endswith("_total"):
        return f"{mas_menos[sel]} de {line:g} {unit}"
    if "_team_" in mk:
        side = mk.rsplit("_", 1)[1]
        return f"{team[side]}: {mas_menos[sel].lower()} de {line:g} {unit}"
    if mk.endswith("_ah"):
        own = line if sel == "home" else -line
        name = {"goals": "Hándicap asiático", "corners": "Hándicap corners", "cards": "Hándicap tarjetas"}[MARKET_FAMILY[mk]]
        return f"{name} {team[sel]} {own:+g}"
    return f"{mk} {sel} {line}"


# ---------------------------------------------------------------- contexto desde la base

def team_recent(conn, team_id: int, before: datetime, n: int = 6) -> dict:
    rows = conn.execute(
        f"""
        SELECT f.fixture_id, f.starting_at, f.home_team_id = ? AS is_home, f.home_goals, f.away_goals,
               th.name, ta.name,
               MAX(CASE WHEN s.type_id = {CORNERS_TYPE_ID} AND s.location = 'home' THEN s.value END),
               MAX(CASE WHEN s.type_id = {CORNERS_TYPE_ID} AND s.location = 'away' THEN s.value END),
               SUM(CASE WHEN s.type_id IN ({YELLOW_TYPE_ID}, {RED_TYPE_ID}) AND s.location = 'home' THEN s.value END),
               SUM(CASE WHEN s.type_id IN ({YELLOW_TYPE_ID}, {RED_TYPE_ID}) AND s.location = 'away' THEN s.value END)
        FROM fixtures f
        LEFT JOIN teams th ON th.team_id = f.home_team_id
        LEFT JOIN teams ta ON ta.team_id = f.away_team_id
        LEFT JOIN fixture_statistics s ON s.fixture_id = f.fixture_id AND s.type_id IN ({CORNERS_TYPE_ID}, {YELLOW_TYPE_ID}, {RED_TYPE_ID})
        WHERE (f.home_team_id = ? OR f.away_team_id = ?) AND f.starting_at < ? AND f.home_goals IS NOT NULL
        GROUP BY ALL ORDER BY f.starting_at DESC LIMIT ?
        """,
        [team_id, team_id, team_id, before, n],
    ).fetchall()
    games, form = [], ""
    for r in rows:
        is_home = r[2]
        gf, ga = (r[3], r[4]) if is_home else (r[4], r[3])
        cf, ca = (r[7], r[8]) if is_home else (r[8], r[7])
        kf, ka = (r[9], r[10]) if is_home else (r[10], r[9])
        form += "G" if gf > ga else ("E" if gf == ga else "P")
        games.append({"fecha": str(r[1])[:10], "rival": r[6] if is_home else r[5], "condicion": "L" if is_home else "V",
                      "marcador": f"{gf}-{ga}", "corners": f"{cf}-{ca}" if cf is not None else None,
                      "tarjetas": f"{kf}-{ka}" if kf is not None else None})

    def avg(vals):
        vals = [v for v in vals if v is not None]
        return round(sum(vals) / len(vals), 2) if vals else None

    def split(field, idx):
        return [int(g[field].split("-")[idx]) if g[field] else None for g in games]

    return {
        "forma": form, "partidos": games,
        "prom_goles_favor": avg(split("marcador", 0)), "prom_goles_contra": avg(split("marcador", 1)),
        "prom_corners_favor": avg(split("corners", 0)), "prom_corners_contra": avg(split("corners", 1)),
        "prom_tarjetas_propias": avg(split("tarjetas", 0)), "prom_tarjetas_rival": avg(split("tarjetas", 1)),
    }


def head_to_head(conn, home_id: int, away_id: int, before: datetime, n: int = 5) -> list[dict]:
    rows = conn.execute(
        f"""
        SELECT f.starting_at, th.name, ta.name, f.home_goals, f.away_goals,
               SUM(CASE WHEN s.type_id = {CORNERS_TYPE_ID} THEN s.value END),
               SUM(CASE WHEN s.type_id IN ({YELLOW_TYPE_ID}, {RED_TYPE_ID}) THEN s.value END)
        FROM fixtures f
        LEFT JOIN teams th ON th.team_id = f.home_team_id
        LEFT JOIN teams ta ON ta.team_id = f.away_team_id
        LEFT JOIN fixture_statistics s ON s.fixture_id = f.fixture_id AND s.type_id IN ({CORNERS_TYPE_ID}, {YELLOW_TYPE_ID}, {RED_TYPE_ID})
        WHERE ((f.home_team_id = ? AND f.away_team_id = ?) OR (f.home_team_id = ? AND f.away_team_id = ?))
          AND f.starting_at < ? AND f.home_goals IS NOT NULL
        GROUP BY ALL ORDER BY f.starting_at DESC LIMIT ?
        """,
        [home_id, away_id, away_id, home_id, before, n],
    ).fetchall()
    return [{"fecha": str(r[0])[:10], "partido": f"{r[1]} {r[3]}-{r[4]} {r[2]}", "corners": r[5], "tarjetas": r[6]} for r in rows]


def coaches(conn, fixture_id: int, home_id: int, away_id: int, before: datetime) -> dict:
    def current(team_id):
        r = conn.execute(
            """SELECT c.coach_id, c.coach_name FROM fixture_coaches c JOIN fixtures f USING (fixture_id)
               WHERE c.team_id = ? AND (f.fixture_id = ? OR f.starting_at < ?) ORDER BY f.fixture_id = ? DESC, f.starting_at DESC LIMIT 1""",
            [team_id, fixture_id, before, fixture_id],
        ).fetchall()
        return r[0] if r else (None, None)

    (hc, hn), (ac, an) = current(home_id), current(away_id)
    record = None
    if hc and ac:
        rows = conn.execute(
            """SELECT f.home_goals, f.away_goals, ch.team_id = f.home_team_id
               FROM fixtures f
               JOIN fixture_coaches ch ON ch.fixture_id = f.fixture_id AND ch.coach_id = ?
               JOIN fixture_coaches ca ON ca.fixture_id = f.fixture_id AND ca.coach_id = ? AND ca.team_id <> ch.team_id
               WHERE f.home_goals IS NOT NULL AND f.starting_at < ?""",
            [hc, ac, before],
        ).fetchall()
        w = d = l = 0
        for hg, ag, coach_home in rows:
            own, opp = (hg, ag) if coach_home else (ag, hg)
            w, d, l = w + (own > opp), d + (own == opp), l + (own < opp)
        record = {"partidos": len(rows), "gana_tecnico_local": w, "empates": d, "gana_tecnico_visitante": l}
    return {"local": hn, "visitante": an, "cara_a_cara": record}


def referee_info(conn, referee_id: int | None, before: datetime) -> dict | None:
    if referee_id is None:
        return None
    r = conn.execute(
        f"""
        WITH ref AS (SELECT COALESCE(canonical_referee_id, referee_id) AS cid, name FROM referees WHERE referee_id = ?),
        same AS (SELECT r.referee_id FROM referees r, ref WHERE COALESCE(r.canonical_referee_id, r.referee_id) = ref.cid),
        games AS (
            SELECT f.fixture_id, SUM(s.value) AS cards FROM fixtures f
            JOIN fixture_statistics s ON s.fixture_id = f.fixture_id AND s.type_id IN ({YELLOW_TYPE_ID}, {RED_TYPE_ID})
            WHERE f.referee_id IN (SELECT referee_id FROM same) AND f.starting_at < ?
            GROUP BY 1 ORDER BY MAX(f.starting_at) DESC LIMIT 20)
        SELECT (SELECT name FROM ref), COUNT(*), AVG(cards) FROM games
        """,
        [referee_id, before],
    ).fetchall()[0]
    return {"nombre": r[0], "partidos": r[1], "prom_tarjetas_ult20": round(r[2], 2) if r[2] is not None else None}


# ---------------------------------------------------------------- voletas

def build_league_voletas(legs: list[dict], min_total: float, max_total: float, n_voletas: int, max_legs: int) -> list[dict]:
    """Combina patas de partidos DISTINTOS (independientes) con cuota total en
    rango; ordena por puntaje medio de las patas (edge acotado + respaldo) y
    luego probabilidad, y no repite partido entre voletas."""
    combos = []
    for size in range(2, max_legs + 1):
        for combo in itertools.combinations(legs, size):
            if len({l["fixture_id"] for l in combo}) < size:
                continue
            total = math.prod(l["cuota_ref"] for l in combo)
            if not (min_total <= total <= max_total):
                continue
            p = math.prod(l["p_mezcla"] for l in combo)
            combos.append({
                "patas": [l["leg_id"] for l in combo], "cuota_total": round(total, 2),
                "p_estimada": round(p, 4), "p_modelo": round(math.prod(l["p_modelo"] for l in combo), 4),
                "ev_estimado": round(p * total - 1, 4),
                "score": round(sum(l["score"] for l in combo) / size, 4),
            })
    combos.sort(key=lambda c: (c["score"], c["p_estimada"]), reverse=True)
    leg_fixture = {l["leg_id"]: l["fixture_id"] for l in legs}
    chosen, used = [], set()
    for c in combos:
        fixtures = {leg_fixture[i] for i in c["patas"]}
        if fixtures & used:
            continue
        chosen.append(c)
        used |= fixtures
        if len(chosen) >= n_voletas:
            break
    return chosen


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", required=True)
    parser.add_argument("--days", type=int, default=1, help="cuantos dias desde --date (jornada de fin de semana: 3)")
    parser.add_argument("--league-ids", type=int, nargs="*")
    parser.add_argument("--fetch-odds", action="store_true", help="trae de la API los mercados extra (AH, por equipo, DC, BTTS...)")
    parser.add_argument("--odds-max-age-hours", type=float, default=6.0)
    parser.add_argument("--news", action="store_true", help="agrega titulares de diarios locales (Google News RSS, gratis)")
    parser.add_argument("--min-books", type=int, default=2)
    parser.add_argument("--leg-min-odds", type=float, default=1.30)
    parser.add_argument("--leg-max-odds", type=float, default=1.95)
    parser.add_argument("--min-p", type=float, default=0.50)
    parser.add_argument("--min-edge", type=float, default=-0.02, help="p_modelo - p_mercado minima: el modelo no debe contradecir al mercado")
    parser.add_argument("--legs-per-fixture", type=int, default=3)
    parser.add_argument("--total-min", type=float, default=1.80)
    parser.add_argument("--total-max", type=float, default=3.00)
    parser.add_argument("--max-legs", type=int, default=3)
    parser.add_argument("--voletas-per-league", type=int, default=2)
    parser.add_argument("--force", action="store_true", help="reemplaza el grupo de control ya guardado de esa fecha")
    args = parser.parse_args()

    # Es el grupo de control de la capa cualitativa: rehacerlo despues con otras cuotas invalidaria la comparacion.
    out_path = PICKS_LOG_DIR / f"voletas_candidatos_{args.date}.json"
    if out_path.exists() and not args.force:
        sys.exit(f"{out_path.name} ya existe y es el grupo de control de ese dia. Usa --force solo si esta mal.")

    start = datetime.fromisoformat(args.date)
    dates = [(start + timedelta(days=i)).date().isoformat() for i in range(args.days)]
    predictions = []
    for d in dates:
        path = PICKS_LOG_DIR / f"predictions_{d}.json"
        if not path.exists():
            print(f"Falta {path.name}: corre primero  python -m scripts.generate_full_predictions --date {d}")
            continue
        predictions += json.loads(path.read_text(encoding="utf-8"))
    if args.league_ids:
        predictions = [p for p in predictions if p["league_id"] in set(args.league_ids)]
    if not predictions:
        sys.exit("Sin predicciones para esa fecha/ligas.")

    conn = duckdb.connect(str(DB_PATH), read_only=True)
    leagues = {r[0]: {"nombre": r[1], "pais": r[2]} for r in conn.execute("SELECT league_id, name, country FROM leagues").fetchall()}
    params_cache: dict[int, dict] = {}

    partidos, legs_by_league = [], defaultdict(list)
    for fx in predictions:
        fid, lid = fx["fixture_id"], fx["league_id"]
        state = conn.execute("SELECT state_short_name, home_team_id, away_team_id, referee_id FROM fixtures WHERE fixture_id = ?", [fid]).fetchall()
        if not state or state[0][0] != "NS":
            continue
        _, home_id, away_id, referee_id = state[0]
        kickoff = datetime.fromisoformat(str(fx["starting_at"]))
        if lid not in params_cache:
            params_cache[lid] = model_params(lid)
        matrices = match_matrices(fx["pred"], params_cache[lid])

        rows = load_db_odds(conn, fid)
        if args.fetch_odds:
            extra = fetch_extra_odds(fid, args.odds_max_age_hours)
            if extra:
                rows = [r for r in rows if r["market_id"] not in {x["market_id"] for x in extra}] + extra
        else:
            cached = ODDS_CACHE_DIR / f"{fid}.json"
            if cached.exists():
                extra = json.loads(cached.read_text(encoding="utf-8"))["data"]
                rows = [r for r in rows if r["market_id"] not in {x["market_id"] for x in extra}] + extra

        agg = {k: a for k, q in normalize_quotes(rows).items()
               if (a := aggregate(q, 1 if k[0] in SINGLE_BOOK_MARKETS else args.min_books))}
        home, away = fx["home_name"], fx["away_name"]
        fixture_legs = []
        for key, a in agg.items():
            mk, sel, line = key
            tag = respaldo(lid, mk, sel, line)
            if tag == "rechazada_liga":
                continue
            p_model = model_prob(matrices, mk, sel, line)
            p_mkt, exact = market_prob(key, agg)
            leg = {
                "leg_id": f"{fid}:{mk}:{sel}:{line}", "fixture_id": fid, "league_id": lid,
                "partido": f"{home} vs {away}", "mercado": mk, "familia": FAMILY[MARKET_FAMILY[mk]],
                "seleccion": sel, "linea": line, "texto": leg_text(mk, sel, line, home, away),
                "p_modelo": round(p_model, 4), "p_mercado": round(p_mkt, 4), "p_mercado_exacta": exact,
                "p_mezcla": round((p_model + p_mkt) / 2, 4), "edge": round(p_model - p_mkt, 4),
                "cuota_ref": round(a["ref"], 2), "casa_ref": a["casa_ref"], "cuota_mejor": round(a["mejor"], 2),
                "casa_mejor": a["casa_mejor"], "cuota_mediana": round(a["mediana"], 2), "n_casas": a["n_casas"],
                "ev_ref": round(p_model * a["ref"] - 1, 4), "respaldo": tag,
            }
            leg["alerta_edge"] = leg["edge"] > EDGE_SUSPICIOUS
            leg["score"] = round(min(leg["edge"], EDGE_CAP) + RESPALDO_BONUS[tag] - (0 if exact else 0.02), 4)
            if (args.leg_min_odds <= leg["cuota_ref"] <= args.leg_max_odds and p_model >= args.min_p
                    and leg["edge"] >= args.min_edge):
                fixture_legs.append(leg)

        # una pata por "familia de mercado" por partido para no repetir la misma idea (ej. Over 2.5 y BTTS)
        fixture_legs.sort(key=lambda l: (l["score"], l["p_mezcla"]), reverse=True)
        picked, seen = [], set()
        for leg in fixture_legs:
            idea = (leg["familia"], leg["mercado"].split("_")[-1] if leg["mercado"].endswith(("_total", "_ah")) else leg["mercado"])
            if idea in seen:
                continue
            seen.add(idea)
            picked.append(leg)
            if len(picked) >= args.legs_per_fixture:
                break
        legs_by_league[lid] += picked

        g, c, k = fx["pred"]["goals"], fx["pred"]["corners"], fx["pred"]["cards"]
        partidos.append({
            "fixture_id": fid, "league_id": lid, "liga": leagues.get(lid, {}).get("nombre"), "pais": leagues.get(lid, {}).get("pais"),
            "inicio": str(fx["starting_at"]), "local": home, "visitante": away,
            "modelo": {
                "goles_esperados": [round(g["lambda_home"], 2), round(g["lambda_away"], 2)],
                "p_1x2": [round(g["p_home_win"], 3), round(g["p_draw"], 3), round(g["p_away_win"], 3)],
                "corners_esperados": [round(c["mu_home"], 2), round(c["mu_away"], 2)],
                "tarjetas_esperadas": [round(k["mu_home"], 2), round(k["mu_away"], 2)],
            },
            "contexto": {
                "local_reciente": team_recent(conn, home_id, kickoff),
                "visitante_reciente": team_recent(conn, away_id, kickoff),
                "cara_a_cara": head_to_head(conn, home_id, away_id, kickoff),
                "tecnicos": coaches(conn, fid, home_id, away_id, kickoff),
                "arbitro": referee_info(conn, referee_id, kickoff),
            },
            "mercados_con_cuota": len(agg),
            "patas_candidatas": [l["leg_id"] for l in picked],
        })
        print(f"[{lid}] {home} vs {away}: {len(agg)} selecciones con cuota, {len(picked)} patas candidatas", flush=True)

    all_legs = {l["leg_id"]: l for legs in legs_by_league.values() for l in legs}
    voletas = []
    for lid, legs in legs_by_league.items():
        for v in build_league_voletas(legs, args.total_min, args.total_max, args.voletas_per_league, args.max_legs):
            voletas.append({"tipo": "liga", "league_id": lid, "liga": leagues.get(lid, {}).get("nombre"), **v})
    covered = {v["league_id"] for v in voletas}
    leftovers = [l for lid, legs in legs_by_league.items() if lid not in covered for l in legs]
    for v in build_league_voletas(leftovers, args.total_min, args.total_max, 2, args.max_legs):
        voletas.append({"tipo": "mixta", "league_id": None, "liga": "Mixta (ligas sin voleta propia)", **v})

    out = {
        "generado": datetime.now().isoformat(timespec="seconds"), "fecha": args.date, "fechas": dates,
        "parametros": {k: v for k, v in vars(args).items() if k not in ("news",)},
        "advertencia": ("El mercado le gana al modelo en log-loss en las 29 ligas y la regla EV>0 tuvo ROI negativo en backtest. "
                        "Una combinada multiplica el margen de la casa. Solo las patas con respaldo 'validada' tienen evidencia "
                        "en 2-3 ventanas disjuntas; el resto es criterio a medir con scripts/settle_voletas.py."),
        "partidos": partidos, "patas": all_legs, "voletas_preliminares": voletas,
    }
    if args.news:
        from scripts.fetch_team_news import fetch_team_news
        noticias = {}
        with httpx.Client(headers={"User-Agent": "Mozilla/5.0"}, follow_redirects=True) as client:
            for p in partidos:
                if not p["patas_candidatas"]:
                    continue
                for team in (p["local"], p["visitante"]):
                    if team not in noticias:
                        noticias[team] = fetch_team_news(team, p["pais"] or "", client=client)
        out["noticias"] = noticias

    out_path.write_text(json.dumps(out, indent=2, ensure_ascii=False, default=str), encoding="utf-8")

    print(f"\n{len(partidos)} partidos, {len(all_legs)} patas candidatas, {len(voletas)} voletas preliminares")
    for v in voletas:
        print(f"\n== {v['liga']}  cuota {v['cuota_total']}  p_est {v['p_estimada']:.1%}  EV_est {v['ev_estimado']:+.1%}")
        for leg_id in v["patas"]:
            l = all_legs[leg_id]
            flag = "  [edge sospechoso]" if l["alerta_edge"] else ""
            print(f"   {l['partido']}: {l['texto']} @ {l['cuota_ref']} (modelo {l['p_modelo']:.0%}, mercado {l['p_mercado']:.0%}, {l['respaldo']}){flag}")
    print(f"\nGuardado en {out_path}")


if __name__ == "__main__":
    main()
