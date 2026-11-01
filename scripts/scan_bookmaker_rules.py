"""Escaneo 2026-10-30: reglas (mercado + lado [+ linea]) rentables a la cuota
de UNA casa concreta, sobre los backtests con re-entreno anual
(picks_log/annual_refit_<liga>/ o laliga_refit/, config "prod").

Para cada regla: pick = EV>0 del modelo contra la cuota de --bookmaker, se
liquida a esa cuota, y la linea tiene que estar cotizada por >=3 casas (la
misma exigencia de liquidez que produccion). Candidato = positivo en TODAS
las temporadas con n>=--min-n (al menos 4 temporadas) e IC95% bootstrap > 0.
Cada candidato se re-mide a la cuota de --check-bookmakers (ej. Pinnacle y
el promedio) para no depender de una sola casa.

Uso:
    python -m scripts.scan_bookmaker_rules --league-ids 8,82,301,384,564
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from pathlib import Path

import duckdb

import scripts.experiment_la_liga_annual_refit as refit
from scripts.backtest_double_chance import bootstrap_ci

DB_PATH = Path(__file__).resolve().parents[1] / "data" / "football.duckdb"
MARKET_IDS = {"1X2 (goles)": 1, "Corners Over/Under": 67, "Cards Over/Under": 255}
X12_LABELS = {"Home": "home", "1": "home", "Draw": "draw", "X": "draw", "Away": "away", "2": "away"}
MIN_BOOKMAKERS = 3


def load_rows(league_ids: list[int]) -> list[dict]:
    rows = []
    for lg in league_ids:
        refit.set_league(lg)
        for season, picks in refit.load("prod").items():
            for p in picks:
                if p["market"] in MARKET_IDS:
                    rows.append({**p, "league_id": lg, "season": season})
    return rows


def load_quotes(conn, fixture_ids: list[int]) -> dict[tuple, dict[int, float]]:
    """(fixture_id, market, seleccion) -> {casa: cuota}. `seleccion` con el mismo formato que los picks."""
    conn.execute("CREATE OR REPLACE TEMP TABLE sb_fx AS SELECT unnest(?) AS fixture_id", [fixture_ids])
    out: dict[tuple, dict[int, float]] = defaultdict(dict)
    rows = conn.execute(
        "SELECT o.fixture_id, o.market_id, o.label, o.total, o.bookmaker_id, avg(o.value) FROM odds o JOIN sb_fx USING (fixture_id) "
        "JOIN fixtures f USING (fixture_id) WHERE o.market_id IN (1, 67, 255) AND o.value > 1.0 "
        # Marathonbet 1X2 corrupta 2021-08 .. 2022-04 (ver backtest_historical_roi_v1.X12_FILTER_SQL)
        "AND NOT (o.market_id = 1 AND o.bookmaker_id = 16 AND f.starting_at >= '2021-08-01' AND f.starting_at < '2022-05-01') "
        "GROUP BY ALL"
    ).fetchall()
    by_id = {v: k for k, v in MARKET_IDS.items()}
    for fid, mid, label, total, book, value in rows:
        market = by_id[mid]
        if mid == 1:
            sel = X12_LABELS.get(label)
        elif label in ("Over", "Under") and total is not None:
            try:
                sel = f"{label} {float(total):g}"
            except ValueError:
                sel = None
        else:
            sel = None
        if sel is not None:
            out[(fid, market, sel)][book] = value
    return out


def price(quotes: dict[int, float], bookmaker: str) -> float | None:
    if len(quotes) < MIN_BOOKMAKERS:
        return None
    if bookmaker == "avg":
        return sum(quotes.values()) / len(quotes)
    return quotes.get(int(bookmaker))


def rule_picks(rows: list[dict], quotes: dict, bookmaker: str) -> dict[tuple, list[dict]]:
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for r in rows:
        q = quotes.get((r["fixture_id"], r["market"], r["seleccion"] if r["market"] == "1X2 (goles)" else f"{r['seleccion'].split()[0]} {r['linea']:g}"))
        odds = price(q or {}, bookmaker)
        if odds is None or r["p_modelo"] * odds - 1.0 <= 0:
            continue
        pick = {"fixture_id": r["fixture_id"], "season": r["season"],
                "profit": (odds - 1.0) if r["gano"] else -1.0}
        side = r["seleccion"] if r["market"] == "1X2 (goles)" else r["seleccion"].split()[0]
        groups[(r["league_id"], r["market"], side, None)].append(pick)
        if r["market"] != "1X2 (goles)":
            groups[(r["league_id"], r["market"], side, r["linea"])].append(pick)
    return groups


def stats(picks: list[dict], min_n: int) -> dict:
    by = defaultdict(list)
    for p in picks:
        by[p["season"]].append(p["profit"])
    usable = {s: v for s, v in by.items() if len(v) >= min_n}
    return {
        "n": len(picks), "roi": sum(p["profit"] for p in picks) / len(picks) if picks else 0.0,
        "by": {s: (sum(v) / len(v), len(v)) for s, v in sorted(by.items())},
        "usable": len(usable), "neg": sum(sum(v) <= 0 for v in usable.values()),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--league-ids", required=True)
    parser.add_argument("--bookmaker", default="35", help="id SportMonks (35=1xbet, 20=Pinnacle) o 'avg'.")
    parser.add_argument("--check-bookmakers", default="20,avg")
    parser.add_argument("--min-n", type=int, default=20)
    parser.add_argument("--show-near", action="store_true", help="Mostrar tambien las reglas que fallan una sola temporada.")
    args = parser.parse_args()

    rows = load_rows([int(x) for x in args.league_ids.split(",")])
    conn = duckdb.connect(str(DB_PATH), read_only=True)
    quotes = load_quotes(conn, sorted({r["fixture_id"] for r in rows}))
    main_groups = rule_picks(rows, quotes, args.bookmaker)
    checks = {b: rule_picks(rows, quotes, b) for b in args.check_bookmakers.split(",") if b}

    tested = 0
    print(f"Cuota principal: casa {args.bookmaker}. Control: {args.check_bookmakers}\n")
    for key in sorted(main_groups, key=lambda k: (k[0], k[1], k[2], k[3] or 0)):
        s = stats(main_groups[key], args.min_n)
        if s["usable"] < 4:
            continue
        tested += 1
        if s["neg"] > (1 if args.show_near else 0):
            continue
        lo, hi = bootstrap_ci(main_groups[key], 3000)
        tag = "CANDIDATO" if s["neg"] == 0 and lo > 0 else ("todas+" if s["neg"] == 0 else "casi")
        lg, market, side, line = key
        per = "  ".join(f"{k[2:]}:{v * 100:+.1f}({n})" for k, (v, n) in s["by"].items())
        ctl = "  ".join(
            f"[{b}: {stats(c.get(key, []), args.min_n)['roi'] * 100:+.1f}% n={len(c.get(key, []))}]" for b, c in checks.items()
        )
        print(f"{lg:>5} {market[:7]} {side:<5} {'' if line is None else line:>4}  n={s['n']:>4} roi={s['roi'] * 100:+6.2f}% "
              f"CI[{lo * 100:+.1f},{hi * 100:+.1f}]  {per}  {tag}  {ctl}")
    print(f"\nreglas evaluables: {tested}")


if __name__ == "__main__":
    main()
