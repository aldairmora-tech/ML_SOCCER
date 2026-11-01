"""Backtest de Doble Oportunidad (1X / 12 / X2, market_id=2) en las 29
ligas, con el modelo de goles de PRODUCCION de cada liga (team_poisson,
dixon_coles, dixon_coles_residual).

No re-entrena: reusa las probabilidades 1X2 ya volcadas sin leakage por
scripts/backtest_historical_roi_v1.py --min-ev -1.0 (todas las
combinaciones, no solo EV>0), ver picks_log/ANALISIS_CALIBRACION_2026-10-26.md:
    W1 cutoff 2021-10-24 -> 2023-10-24, W2 2023-10-24 -> 2025-10-24,
    W3 2025-10-24 -> 2026-10-25.
P(1X) = p_home + p_draw, P(12) = p_home + p_away, P(X2) = p_draw + p_away.
Los picks se reparten en 5 ventanas ANUALES disjuntas (2021-22 .. 2025-26).

Diferencia con scripts/experiment_goals_doublechance.py (2026-10-28): ese
solo soportaba team_poisson y solo reconocia "Home/Draw"-style y nombres de
equipo por subcadena; las etiquetas mas comunes de este mercado ("1X",
"X2", "12", "1/X", ...) quedaban sin clasificar, y nombres cortos
("QPR or Draw") o en orden invertido ("Draw or Millwall") se perdian.

Regla de decision (regla de oro): un (liga, clase) es candidato solo si es
positivo en TODAS las ventanas anuales con n >= --min-n, hay al menos 3 de
esas ventanas, y el IC95% bootstrap por partido del pooled queda > 0.

Uso:
    python -m scripts.backtest_double_chance
    python -m scripts.backtest_double_chance --league-ids 82,72 --min-ev 0.05
"""

from __future__ import annotations

import argparse
import json
import re
from collections import defaultdict
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path

import duckdb
import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[1]
DB_PATH = REPO_ROOT / "data" / "football.duckdb"
PICKS_LOG_DIR = REPO_ROOT / "picks_log"
CALIB_DUMPS = [
    "backtest_historico_calib_all_w1_2021-10-24.json",
    "backtest_historico_calib_all_w2_2023-10-24.json",
    "backtest_historico_calib_all_w3_2025-10-24.json",
]
DOUBLE_CHANCE_MARKET_ID = 2
CLASSES = ("1X", "12", "X2")
ANNUAL_WINDOWS = [
    ("2021-22", datetime(2021, 10, 24), datetime(2022, 10, 24)),
    ("2022-23", datetime(2022, 10, 24), datetime(2023, 10, 24)),
    ("2023-24", datetime(2023, 10, 24), datetime(2024, 10, 24)),
    ("2024-25", datetime(2024, 10, 24), datetime(2025, 10, 24)),
    ("2025-26", datetime(2025, 10, 24), datetime(2026, 10, 25)),
]

_GENERIC_LABELS = {
    "1x": "1X", "1/x": "1X", "home/draw": "1X", "draw/home": "1X",
    "x2": "X2", "x/2": "X2", "draw/away": "X2", "away/draw": "X2",
    "12": "12", "1/2": "12", "home/away": "12", "away/home": "12",
}
_NAME_NOISE = re.compile(r"\b(fc|cf|sc|ac|afc|cd|ca|club|de|the|sv|fk|if|bk)\b")


def _norm(name: str) -> str:
    return re.sub(r"\s+", " ", _NAME_NOISE.sub(" ", name.lower().replace(".", " "))).strip()


def _similarity(a: str, b: str) -> float:
    a, b = _norm(a), _norm(b)
    if not a or not b:
        return 0.0
    if a in b or b in a:
        return 1.0
    return SequenceMatcher(None, a, b).ratio()


def classify_label(label: str, home_name: str, away_name: str, margin: float = 0.15) -> str | None:
    """Clase 1X/12/X2 de una etiqueta de Doble Oportunidad, o None si es
    ambigua. Soporta genericas ("1X", "Home/Draw", "X/2") y con nombre de
    equipo en cualquier orden ("Millwall or Draw", "Draw or QPR",
    "Junior or Millonarios"); el equipo se asigna a local/visitante por
    similitud de nombre, y si la diferencia es menor a `margin` se descarta."""
    low = label.strip().lower()
    if low in _GENERIC_LABELS:
        return _GENERIC_LABELS[low]
    parts = [p.strip() for p in re.split(r"\s+or\s+", label.strip(), flags=re.IGNORECASE)]
    if len(parts) != 2:
        return None
    teams = [p for p in parts if p.lower() != "draw"]
    if len(teams) == 1:
        sh, sa = _similarity(teams[0], home_name), _similarity(teams[0], away_name)
        if abs(sh - sa) < margin:
            return None
        return "1X" if sh > sa else "X2"
    if len(teams) == 2:
        # "A or B": ambos equipos -> 12, solo si cada uno matchea a un lado distinto
        straight = _similarity(teams[0], home_name) + _similarity(teams[1], away_name)
        crossed = _similarity(teams[0], away_name) + _similarity(teams[1], home_name)
        return "12" if max(straight, crossed) >= 1.0 else None
    return None


def outcome_wins(cls: str, home_goals: int, away_goals: int) -> bool:
    if cls == "1X":
        return home_goals >= away_goals
    if cls == "X2":
        return away_goals >= home_goals
    return home_goals != away_goals


def window_of(when: datetime) -> str | None:
    for name, start, end in ANNUAL_WINDOWS:
        if start < when <= end:
            return name
    return None


def load_model_probs(league_ids: set[int] | None, extra_dumps: list[str] = ()) -> dict[int, dict]:
    """fixture_id -> {league_id, home, draw, away} desde los volcados calib_all.
    `extra_dumps` (mismo formato, ej. con --include-in-progress) se leen
    despues y pisan las probabilidades de los partidos que repiten."""
    probs: dict[int, dict] = {}
    for fname in [*CALIB_DUMPS, *extra_dumps]:
        data = json.loads((PICKS_LOG_DIR / fname).read_text(encoding="utf-8"))
        for p in data["picks"]:
            if p["market"] != "1X2 (goles)":
                continue
            if league_ids and p["league_id"] not in league_ids:
                continue
            probs.setdefault(p["fixture_id"], {"league_id": p["league_id"]})[p["seleccion"]] = p["p_modelo"]
    return {fid: v for fid, v in probs.items() if all(s in v for s in ("home", "draw", "away"))}


def load_double_chance_odds(conn, fixture_ids: list[int]) -> dict[int, dict[str, dict]]:
    """fixture_id -> clase -> {odds (promedio entre casas), n_bookmakers}.
    Cada casa cuenta una sola vez por clase aunque publique varias etiquetas."""
    conn.execute("CREATE TEMP TABLE dc_fx AS SELECT unnest(?) AS fixture_id", [fixture_ids])
    rows = conn.execute(
        """
        SELECT o.fixture_id, o.label, o.bookmaker_id, avg(o.value), th.name, ta.name
        FROM odds o
        JOIN dc_fx USING (fixture_id)
        JOIN fixtures f USING (fixture_id)
        LEFT JOIN teams th ON th.team_id = f.home_team_id
        LEFT JOIN teams ta ON ta.team_id = f.away_team_id
        WHERE o.market_id = ? AND o.value > 1.0
        GROUP BY ALL
        """,
        [DOUBLE_CHANCE_MARKET_ID],
    ).fetchall()
    per_book: dict[tuple[int, str], dict[int, list[float]]] = defaultdict(lambda: defaultdict(list))
    label_cache: dict[tuple[str, str, str], str | None] = {}
    for fid, label, book, value, home_name, away_name in rows:
        key = (label, home_name or "", away_name or "")
        if key not in label_cache:
            label_cache[key] = classify_label(*key)
        cls = label_cache[key]
        if cls is not None:
            per_book[(fid, cls)][book].append(value)
    out: dict[int, dict[str, dict]] = defaultdict(dict)
    for (fid, cls), books in per_book.items():
        book_odds = [sum(v) / len(v) for v in books.values()]
        out[fid][cls] = {"odds": sum(book_odds) / len(book_odds), "n_bookmakers": len(book_odds)}
    return out


def build_picks(conn, probs: dict[int, dict], min_bookmakers: int, min_ev: float) -> list[dict]:
    fixture_ids = list(probs)
    odds = load_double_chance_odds(conn, fixture_ids)
    results = {
        fid: (start, hg, ag)
        for fid, start, hg, ag in conn.execute(
            "SELECT fixture_id, starting_at, home_goals, away_goals FROM fixtures "
            "WHERE fixture_id IN (SELECT fixture_id FROM dc_fx) AND home_goals IS NOT NULL AND away_goals IS NOT NULL"
        ).fetchall()
    }
    picks = []
    for fid, p in probs.items():
        if fid not in results or fid not in odds:
            continue
        start, hg, ag = results[fid]
        window = window_of(start)
        if window is None:
            continue
        p_cls = {"1X": p["home"] + p["draw"], "12": p["home"] + p["away"], "X2": p["draw"] + p["away"]}
        for cls in CLASSES:
            o = odds[fid].get(cls)
            if o is None or o["n_bookmakers"] < min_bookmakers:
                continue
            ev = p_cls[cls] * o["odds"] - 1.0
            if ev <= min_ev:
                continue
            won = outcome_wins(cls, hg, ag)
            picks.append({
                "fixture_id": fid, "league_id": p["league_id"], "window": window, "clase": cls,
                "p_modelo": p_cls[cls], "cuota": o["odds"], "ev": ev, "n_bookmakers": o["n_bookmakers"],
                "gano": won, "profit": (o["odds"] - 1.0) if won else -1.0,
            })
    return picks


def bootstrap_ci(picks: list[dict], n_boot: int = 5000, seed: int = 0) -> tuple[float, float]:
    """IC95% del ROI pooled remuestreando por partido (no por pick)."""
    by_fixture: dict[int, list[float]] = defaultdict(list)
    for p in picks:
        by_fixture[p["fixture_id"]].append(p["profit"])
    sums = np.array([sum(v) for v in by_fixture.values()])
    counts = np.array([len(v) for v in by_fixture.values()])
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(sums), size=(n_boot, len(sums)))
    rois = sums[idx].sum(axis=1) / counts[idx].sum(axis=1)
    lo, hi = np.percentile(rois, [2.5, 97.5])
    return float(lo), float(hi)


def evaluate(picks: list[dict], min_n: int, min_windows: int = 3) -> dict:
    """Resumen por ventana + decision de la regla de oro para un grupo de picks."""
    by_window: dict[str, list[dict]] = defaultdict(list)
    for p in picks:
        by_window[p["window"]].append(p)
    windows = {
        w: {"n": len(ps), "roi": sum(p["profit"] for p in ps) / len(ps)}
        for w, ps in sorted(by_window.items())
    }
    usable = [w for w in windows.values() if w["n"] >= min_n]
    n = len(picks)
    roi = sum(p["profit"] for p in picks) / n if n else 0.0
    passes_windows = len(usable) >= min_windows and all(w["roi"] > 0 for w in usable)
    ci = bootstrap_ci(picks) if passes_windows else None
    return {
        "n": n, "roi": roi, "windows": windows, "usable_windows": len(usable),
        "passes_windows": passes_windows, "ci95": ci, "candidate": bool(ci and ci[0] > 0),
    }


def _fmt_windows(windows: dict) -> str:
    return "  ".join(f"{w}:{v['roi'] * 100:+6.1f}%({v['n']})" for w, v in windows.items())


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--league-ids", default=None, help="Lista separada por comas (default: las 29).")
    parser.add_argument("--min-bookmakers", type=int, default=3)
    parser.add_argument("--min-ev", type=float, default=0.0, help="Umbral de EV (default 0 = regla de produccion EV>0).")
    parser.add_argument("--min-n", type=int, default=20, help="n minimo para que una ventana anual cuente en la regla.")
    parser.add_argument("--extra-dumps", nargs="*", default=[], help="Volcados --min-ev -1 adicionales en picks_log/ (pisan a los default).")
    parser.add_argument("--out", default=None, help="Guardar picks en picks_log/<out>.json")
    args = parser.parse_args()

    league_ids = {int(x) for x in args.league_ids.split(",")} if args.league_ids else None
    probs = load_model_probs(league_ids, args.extra_dumps)
    conn = duckdb.connect(str(DB_PATH), read_only=True)
    picks = build_picks(conn, probs, args.min_bookmakers, args.min_ev)
    print(f"Doble Oportunidad: {len(probs)} partidos con prob. de modelo, {len(picks)} picks EV>{args.min_ev}\n")

    groups: dict[tuple, list[dict]] = defaultdict(list)
    for p in picks:
        groups[(p["league_id"], "TOTAL")].append(p)
        groups[(p["league_id"], p["clase"])].append(p)
        groups[("ALL", p["clase"])].append(p)
        groups[("ALL", "TOTAL")].append(p)

    candidates = []
    for key in sorted(groups, key=lambda k: (str(k[0]), k[1])):
        res = evaluate(groups[key], args.min_n)
        flag = ""
        if res["passes_windows"]:
            lo, hi = res["ci95"]
            flag = f"  <-- todas+ ; IC95% [{lo * 100:+.1f}%, {hi * 100:+.1f}%]" + ("  CANDIDATO" if res["candidate"] else "")
            if res["candidate"]:
                candidates.append(key)
        print(f"{str(key[0]):>5} {key[1]:<5} n={res['n']:>5} roi={res['roi'] * 100:+6.2f}%  {_fmt_windows(res['windows'])}{flag}")

    print(f"\nCandidatos que pasan la regla de oro: {candidates or 'ninguno'}")
    if args.out:
        out_path = PICKS_LOG_DIR / f"{args.out}.json"
        out_path.write_text(json.dumps({"args": vars(args), "picks": picks}, default=str), encoding="utf-8")
        print(f"Picks guardados en {out_path}")


if __name__ == "__main__":
    main()
