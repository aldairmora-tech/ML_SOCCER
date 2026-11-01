"""Backtest de Handicap Asiatico (market_id=6) en las 29 ligas, con el
modelo de goles de PRODUCCION de cada liga.

Dos pasos:
  1. --dump: para cada liga y bloque (W1 2021-10-24 -> 2023-10-24, W2
     2023-10-24 -> 2025-10-24, W3 2025-10-24 -> hoy) re-entrena SOLO con
     datos hasta el corte (backtest_historical_roi_v1.predict_goals_test,
     sin leakage, incluyendo los partidos jugados de temporadas en curso) y
     guarda la distribucion de diferencia de goles P(local - visitante = d)
     de cada partido de test en picks_log/goal_diff_dist_<liga>_<bloque>.json.
  2. (default) evalua el mercado con esas distribuciones y las cuotas.

Cuotas (`odds`, market_id=6): dos convenciones segun la casa, verificadas
por el overround de los pares (mediana 1.05 en la convencion correcta):
  - etiquetas "Home"/"Away": `handicap` es SIEMPRE el handicap del LOCAL,
    para ambos lados ("Away -0.5" = visitante +0.5);
  - etiquetas "1"/"2": cada lado trae su propio handicap.
Lineas partidas ("-0/0.5", "0, 0.5", "+0,-0.5") = cuarto de linea: la
apuesta se divide en dos mitades (ej. -0.25 = mitad a 0 y mitad a -0.5).

Regla de decision: la misma de scripts/backtest_double_chance.py (positivo
en todas las ventanas anuales con n>=--min-n, al menos 3, e IC95%
bootstrap por partido > 0).

Uso:
    python -m scripts.backtest_asian_handicap --dump            # ~lento, una vez
    python -m scripts.backtest_asian_handicap
    python -m scripts.backtest_asian_handicap --main-line-only --min-ev 0.03
"""

from __future__ import annotations

import argparse
import json
import re
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import duckdb

from models.score_lines import build_score_matrix, tau
from scripts.backtest_double_chance import evaluate, window_of
from scripts.backtest_historical_roi_v1 import predict_goals_test
from scripts.clean_league_data import load_clean_fixtures
from scripts.predict_per_league import LEAGUE_REGISTRY, load_manifest
from scripts.train_goals_single_league import to_target_rows

REPO_ROOT = Path(__file__).resolve().parents[1]
DB_PATH = REPO_ROOT / "data" / "football.duckdb"
PICKS_LOG_DIR = REPO_ROOT / "picks_log"
ASIAN_HANDICAP_MARKET_ID = 6
BLOCKS = [
    ("W1", datetime(2021, 10, 24), datetime(2023, 10, 24)),
    ("W2", datetime(2023, 10, 24), datetime(2025, 10, 24)),
    ("W3", datetime(2025, 10, 24), None),
]
MAX_DIFF = 10


def dist_path(league_id: int, block: str) -> Path:
    return PICKS_LOG_DIR / f"goal_diff_dist_{league_id}_{block}.json"


def goal_diff_distribution(lambda_home: float, lambda_away: float, rho: float = 0.0, max_goals: int = 10, tau_applications: int | None = None) -> dict[int, float]:
    """P(goles local - goles visitante = d), normalizada.

    `tau_applications` = cuantas veces se multiplica la correccion tau de
    Dixon-Coles en las celdas 0-0/1-0/0-1/1-1. Default (None) = como
    produccion: los modelos DC entregan la matriz YA corregida y ademas
    `rho`, y models.score_lines.derive_lines_from_matrix la vuelve a
    aplicar, asi que las probabilidades 1X2 de produccion usan tau DOS
    veces (0 veces si rho == 0, team_poisson). Con 1 = Dixon-Coles "de libro"."""
    if tau_applications is None:
        tau_applications = 2 if rho != 0.0 else 0
    matrix = build_score_matrix(lambda_home, lambda_away, max_goals)
    for i in range(min(2, max_goals + 1)):
        for j in range(min(2, max_goals + 1)):
            matrix[i][j] *= tau(i, j, lambda_home, lambda_away, rho) ** tau_applications
    dist: dict[int, float] = defaultdict(float)
    for i, row in enumerate(matrix):
        for j, p in enumerate(row):
            dist[max(-MAX_DIFF, min(MAX_DIFF, i - j))] += p
    total = sum(dist.values())
    return {d: p / total for d, p in dist.items()}


def dump_league(conn, league_id: int, as_of: datetime) -> None:
    manifest = load_manifest(league_id)
    dw = manifest["data_window"]
    df = load_clean_fixtures(conn, league_id=league_id, min_season=dw["min_season"], exclude_seasons=dw["excluded_seasons"], as_of=as_of)
    target_rows = sorted(to_target_rows(df), key=lambda r: (r.starting_at, r.fixture_id))
    for block, cutoff, test_end in BLOCKS:
        train_rows = [r for r in target_rows if r.starting_at <= cutoff]
        test_rows = [r for r in target_rows if r.starting_at > cutoff and (test_end is None or r.starting_at <= test_end)]
        if len(test_rows) < 10 or len(train_rows) < 50:
            print(f"  {league_id} {block}: sin datos suficientes (train={len(train_rows)}, test={len(test_rows)})")
            continue
        preds = predict_goals_test(conn, league_id, manifest, cutoff, target_rows, train_rows, test_rows)
        out = {
            str(fid): {"lambda_home": pred.lambda_home, "lambda_away": pred.lambda_away, "rho": pred.rho,
                       "max_goals": len(pred.score_matrix) - 1 if pred.score_matrix is not None else 10}
            for fid, pred in preds.items()
        }
        dist_path(league_id, block).write_text(json.dumps({"model": manifest["markets"]["goals"]["model"], "fixtures": out}), encoding="utf-8")
        print(f"  {league_id} {block}: train={len(train_rows)} test={len(test_rows)} -> {len(out)} distribuciones")


def parse_handicap(raw: str | None) -> float | None:
    """'-0.25' -> -0.25; '-0/0.5' -> -0.25; '0, 0.5' -> 0.25; '+0,-0.5' -> -0.25;
    '-1.5/2' -> -1.75. Una parte sin signo hereda el signo de la primera."""
    if raw is None:
        return None
    parts = [p for p in re.split(r"[/,]", raw.replace(" ", "").replace("+-", "-")) if p]
    if not parts:
        return None
    sign = -1.0 if parts[0].startswith("-") else 1.0
    try:
        values = [float(p) if p[0] in "+-" else sign * float(p) for p in parts]
    except ValueError:
        return None
    return sum(values) / len(values)


HOME_LABELS = {"Home": "Home/Away", "1": "1/2"}
AWAY_LABELS = {"Away": "Home/Away", "2": "1/2"}


def normalize_quote(label: str, handicap: float, convention: str) -> tuple[str, float] | None:
    """(lado, handicap DEL LOCAL) para una cotizacion, o None si la etiqueta
    no es de este mercado. `convention`: "home" = `handicap` es siempre el
    del local (tambien en la fila del visitante); "own" = cada lado trae el
    suyo. El lado local es igual en ambas; solo cambia el visitante."""
    if label in HOME_LABELS:
        return "home", handicap
    if label in AWAY_LABELS:
        return "away", handicap if convention == "home" else -handicap
    return None


def detect_conventions(quotes_by_book: dict[tuple, dict[tuple[str, float], float]], min_pairs: int = 50, min_share: float = 0.85) -> dict[tuple, str]:
    """La convencion de signo NO es fija por etiqueta: varia por casa (ej.
    casas 38/58/64 usan "Home/Away" con handicap propio, la 35 con el del
    local). Para cada (casa, estilo de etiqueta, anio) se cuenta que
    emparejamiento de la fila local con la del visitante da un overround
    sano (1.00-1.15): mismo handicap -> "home", handicap opuesto -> "own".
    Si ninguno domina con `min_share`, esa (casa, estilo, anio) se descarta.
    `quotes_by_book`: (fixture_id, casa, anio) -> (etiqueta, handicap) -> cuota."""
    counts: dict[tuple, list[int]] = defaultdict(lambda: [0, 0])
    for (_, book, year), m in quotes_by_book.items():
        for (label, h), v in m.items():
            if label not in HOME_LABELS or h == 0:
                continue
            away_label = "Away" if label == "Home" else "2"
            c = counts[(book, HOME_LABELS[label], year)]
            if (away_label, h) in m and 1.0 <= 1 / v + 1 / m[(away_label, h)] <= 1.15:
                c[0] += 1
            if (away_label, -h) in m and 1.0 <= 1 / v + 1 / m[(away_label, -h)] <= 1.15:
                c[1] += 1
    conventions = {}
    for key, (same, opposite) in counts.items():
        total = same + opposite
        if total >= min_pairs and max(same, opposite) / total >= min_share:
            conventions[key] = "home" if same > opposite else "own"
    return conventions


def settle(goal_diff: int, home_handicap: float, side: str, odds: float) -> float:
    """Profit por unidad apostada. Cuarto de linea = 2 mitades; 0 = devolucion."""
    if abs(home_handicap * 4) % 2 == 1:
        halves = (home_handicap - 0.25, home_handicap + 0.25)
    else:
        halves = (home_handicap,)
    profit = 0.0
    for h in halves:
        margin = goal_diff + h if side == "home" else -goal_diff - h
        profit += (odds - 1.0) if margin > 0 else (0.0 if margin == 0 else -1.0)
    return profit / len(halves)


def expected_profit(dist: dict[int, float], home_handicap: float, side: str, odds: float) -> float:
    return sum(p * settle(d, home_handicap, side, odds) for d, p in dist.items())


def load_ah_odds(conn, fixture_ids: list[int], max_dev: float = 0.10) -> dict[int, dict[tuple[float, str], dict]]:
    """fixture_id -> (handicap del local, lado) -> {odds promedio entre casas, n_bookmakers}."""
    conn.execute("CREATE OR REPLACE TEMP TABLE ah_fx AS SELECT unnest(?) AS fixture_id", [fixture_ids])
    rows = conn.execute(
        "SELECT o.fixture_id, o.label, o.handicap, o.bookmaker_id, year(f.starting_at), avg(o.value) "
        "FROM odds o JOIN ah_fx USING (fixture_id) JOIN fixtures f USING (fixture_id) "
        "WHERE o.market_id = ? AND o.value > 1.0 AND o.handicap IS NOT NULL GROUP BY ALL",
        [ASIAN_HANDICAP_MARKET_ID],
    ).fetchall()
    quotes_by_book: dict[tuple, dict[tuple[str, float], float]] = defaultdict(dict)
    parsed_cache: dict[str, float | None] = {}
    for fid, label, raw, book, year, value in rows:
        if label not in HOME_LABELS and label not in AWAY_LABELS:
            continue
        if raw not in parsed_cache:
            parsed_cache[raw] = parse_handicap(raw)
        if parsed_cache[raw] is not None:
            quotes_by_book[(fid, book, year)][(label, parsed_cache[raw] + 0.0)] = value
    conventions = detect_conventions(quotes_by_book)

    per_book: dict[tuple[int, float, str], dict[int, float]] = defaultdict(dict)
    for (fid, book, year), m in quotes_by_book.items():
        normalized: dict[tuple[float, str], float] = {}
        for (label, h), value in m.items():
            style = HOME_LABELS.get(label) or AWAY_LABELS[label]
            convention = conventions.get((book, style, year))
            if convention is None:
                continue
            side, home_h = normalize_quote(label, h, convention)
            normalized[(home_h + 0.0, side)] = value
        # Cada cuota cuenta solo si la MISMA casa cotiza el otro lado de la
        # misma linea con un overround sano: el filtro EV>0 elige justamente
        # las cuotas infladas, asi que un error de carga se convierte en
        # "ventaja" falsa si no se descarta aca.
        for (home_h, side), value in normalized.items():
            other = normalized.get((home_h, "away" if side == "home" else "home"))
            if other is not None and 1.0 <= 1 / value + 1 / other <= 1.15:
                per_book[(fid, home_h, side)][book] = value
    # Consenso: fuera las cuotas a mas de `max_dev` de la mediana entre casas
    # (ej. casa 38 cotiza pares sanos entre si pero absurdos, Cremonese-
    # Udinese 2022-10-30 "visitante +0.5" a 8.75 con X2 a 1.27).
    out: dict[int, dict[tuple[float, str], dict]] = defaultdict(dict)
    for (fid, home_h, side), books in per_book.items():
        values = sorted(books.values())
        mid = len(values) // 2
        med = values[mid] if len(values) % 2 else (values[mid - 1] + values[mid]) / 2
        kept = [v for v in values if abs(v / med - 1.0) <= max_dev]
        if kept:
            out[fid][(home_h, side)] = {"odds": sum(kept) / len(kept), "n_bookmakers": len(kept)}
    return out


def main_line(quotes: dict[tuple[float, str], dict]) -> float | None:
    """Linea principal: la de cuotas mas parejas entre ambos lados."""
    best, best_gap = None, None
    for (h, side), q in quotes.items():
        other = quotes.get((h, "away"))
        if side != "home" or other is None:
            continue
        gap = abs(q["odds"] - other["odds"])
        if best_gap is None or gap < best_gap:
            best, best_gap = h, gap
    return best


def build_picks(conn, league_ids: list[int], min_bookmakers: int, min_ev: float, main_line_only: bool, tau_applications: int | None = None) -> list[dict]:
    dists: dict[int, tuple[int, dict[int, float]]] = {}
    for league_id in league_ids:
        for block, _, _ in BLOCKS:
            path = dist_path(league_id, block)
            if not path.exists():
                continue
            for fid, v in json.loads(path.read_text(encoding="utf-8"))["fixtures"].items():
                dists[int(fid)] = (league_id, goal_diff_distribution(v["lambda_home"], v["lambda_away"], v["rho"], v["max_goals"], tau_applications))
    if not dists:
        return []
    odds = load_ah_odds(conn, list(dists))
    results = {
        fid: (start, hg, ag)
        for fid, start, hg, ag in conn.execute(
            "SELECT fixture_id, starting_at, home_goals, away_goals FROM fixtures "
            "WHERE fixture_id IN (SELECT fixture_id FROM ah_fx) AND home_goals IS NOT NULL AND away_goals IS NOT NULL"
        ).fetchall()
    }
    picks = []
    for fid, (league_id, dist) in dists.items():
        if fid not in results or fid not in odds:
            continue
        start, hg, ag = results[fid]
        window = window_of(start)
        if window is None:
            continue
        quotes = odds[fid]
        allowed = {main_line(quotes)} if main_line_only else None
        for (home_h, side), q in quotes.items():
            if q["n_bookmakers"] < min_bookmakers or (allowed is not None and home_h not in allowed):
                continue
            ev = expected_profit(dist, home_h, side, q["odds"])
            if ev <= min_ev:
                continue
            own_h = home_h if side == "home" else -home_h
            picks.append({
                "fixture_id": fid, "league_id": league_id, "window": window, "lado": side, "handicap": own_h,
                "rol": "favorito" if own_h < 0 else ("underdog" if own_h > 0 else "pk"),
                "cuota": q["odds"], "ev": ev, "n_bookmakers": q["n_bookmakers"],
                "profit": settle(hg - ag, home_h, side, q["odds"]),
            })
    return picks


def _fmt_windows(windows: dict) -> str:
    return "  ".join(f"{w}:{v['roi'] * 100:+6.1f}%({v['n']})" for w, v in windows.items())


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dump", action="store_true", help="Generar las distribuciones de diferencia de goles (paso 1).")
    parser.add_argument("--league-ids", default=None, help="Lista separada por comas (default: las 29).")
    parser.add_argument("--min-bookmakers", type=int, default=3)
    parser.add_argument("--min-ev", type=float, default=0.0)
    parser.add_argument("--min-n", type=int, default=20)
    parser.add_argument("--main-line-only", action="store_true", help="Solo la linea principal de cada partido.")
    parser.add_argument("--single-tau", action="store_true", help="Dixon-Coles con tau aplicada 1 vez (produccion la aplica 2).")
    parser.add_argument("--out", default=None, help="Guardar picks en picks_log/<out>.json")
    args = parser.parse_args()

    league_ids = [int(x) for x in args.league_ids.split(",")] if args.league_ids else sorted(LEAGUE_REGISTRY)
    conn = duckdb.connect(str(DB_PATH), read_only=True)

    if args.dump:
        as_of = datetime.now()
        for league_id in league_ids:
            print(f"== Liga {league_id}")
            dump_league(conn, league_id, as_of)
        return

    picks = build_picks(conn, league_ids, args.min_bookmakers, args.min_ev, args.main_line_only, 1 if args.single_tau else None)
    print(f"Handicap Asiatico: {len(picks)} picks EV>{args.min_ev}{' (solo linea principal)' if args.main_line_only else ''}\n")

    groups: dict[tuple, list[dict]] = defaultdict(list)
    for p in picks:
        for key in ((p["league_id"], "TOTAL"), (p["league_id"], p["lado"]), (p["league_id"], f"{p['lado']}-{p['rol']}"),
                    ("ALL", "TOTAL"), ("ALL", p["lado"]), ("ALL", f"{p['lado']}-{p['rol']}")):
            groups[key].append(p)

    candidates = []
    for key in sorted(groups, key=lambda k: (str(k[0]), k[1])):
        res = evaluate(groups[key], args.min_n)
        flag = ""
        if res["passes_windows"]:
            lo, hi = res["ci95"]
            flag = f"  <-- todas+ ; IC95% [{lo * 100:+.1f}%, {hi * 100:+.1f}%]" + ("  CANDIDATO" if res["candidate"] else "")
            if res["candidate"]:
                candidates.append(key)
        print(f"{str(key[0]):>5} {key[1]:<15} n={res['n']:>6} roi={res['roi'] * 100:+6.2f}%  {_fmt_windows(res['windows'])}{flag}")

    print(f"\nCandidatos que pasan la regla de oro: {candidates or 'ninguno'}")
    if args.out:
        out_path = PICKS_LOG_DIR / f"{args.out}.json"
        out_path.write_text(json.dumps({"args": vars(args), "picks": picks}, default=str), encoding="utf-8")
        print(f"Picks guardados en {out_path}")


if __name__ == "__main__":
    main()
