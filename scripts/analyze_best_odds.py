"""Analisis 2026-10-30: ¿cuanto cambia el ROI de las reglas de Corners en
produccion segun DONDE se apuesta?

Las 6 reglas de `LEAGUE_SELECTION_OVERRIDES` con `corners_lines_allowed`
(Corners Under en lineas especificas), sobre los backtests con re-entreno
anual (picks_log/annual_refit_<liga>/prod_<temporada>.json, todas las
combinaciones). Escenarios, siempre con la probabilidad del modelo:
  - promedio: cuota promedio entre casas (lo que asumen todos los backtests);
  - mejor: la cuota mas alta entre casas, descartando las que superan en mas
    de --max-dev a la mediana (cuotas viejas o mal cargadas inflan el
    maximo; ver la leccion de Handicap Asiatico);
  - casa fija: una sola casa (lo realista con una sola cuenta).
En cada escenario el pick se elige con EV>0 contra ESA cuota y se liquida a
esa cuota.

Ojo: las casas se capturan en momentos distintos (latest_bookmaker_update),
asi que "mejor" puede incluir diferencias de horario que en la practica no
estarian disponibles juntas. Es una cota optimista.

Uso:
    python -m scripts.analyze_best_odds
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from pathlib import Path
from statistics import median

import duckdb

import scripts.experiment_la_liga_annual_refit as refit
from scripts.backtest_double_chance import bootstrap_ci
from scripts.generate_picks_per_league import LEAGUE_SELECTION_OVERRIDES

DB_PATH = Path(__file__).resolve().parents[1] / "data" / "football.duckdb"
CORNERS_MARKET_ID = 67
MIN_BOOKMAKERS = 3


def rule_rows() -> list[dict]:
    """Una fila por (partido, linea permitida) con la prob. del modelo para Under y el resultado."""
    rows = []
    for league_id, ov in LEAGUE_SELECTION_OVERRIDES.items():
        lines = ov.get("corners_lines_allowed")
        if not lines:
            continue
        refit.set_league(league_id)
        for season, picks in refit.load("prod").items():
            for p in picks:
                if p["market"] == "Corners Over/Under" and p["seleccion"].startswith("Under") and p["linea"] in lines:
                    rows.append({"league_id": league_id, "season": season, "fixture_id": p["fixture_id"],
                                 "line": p["linea"], "p": p["p_modelo"], "gano": p["gano"], "avg_odds": p["cuota"]})
    return rows


def load_book_odds(conn, rows: list[dict]) -> dict[tuple[int, float], dict[int, float]]:
    conn.execute("CREATE OR REPLACE TEMP TABLE bo_fx AS SELECT unnest(?) AS fixture_id", [sorted({r["fixture_id"] for r in rows})])
    out: dict[tuple[int, float], dict[int, float]] = defaultdict(dict)
    for fid, total, book, value in conn.execute(
        "SELECT o.fixture_id, o.total, o.bookmaker_id, avg(o.value) FROM odds o JOIN bo_fx USING (fixture_id) "
        "WHERE o.market_id = ? AND o.label = 'Under' AND o.value > 1.0 GROUP BY ALL",
        [CORNERS_MARKET_ID],
    ).fetchall():
        try:
            out[(fid, float(total))][book] = value
        except (TypeError, ValueError):
            continue
    return out


def settle(row: dict, odds: float) -> float:
    if row["gano"] is None:  # devolucion
        return 0.0
    return (odds - 1.0) if row["gano"] else -1.0


def summarize(tag: str, picks: list[dict]) -> None:
    if not picks:
        print(f"{tag:<26} sin picks")
        return
    by = defaultdict(list)
    for p in picks:
        by[p["season"]].append(p["profit"])
    lo, hi = bootstrap_ci(picks, 3000)
    roi = sum(p["profit"] for p in picks) / len(picks)
    print(f"{tag:<26} n={len(picks):>5} roi={roi * 100:+6.2f}% CI[{lo * 100:+.1f},{hi * 100:+.1f}]  "
          + "  ".join(f"{s[2:]}:{sum(v) / len(v) * 100:+.1f}({len(v)})" for s, v in sorted(by.items())))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--max-dev", type=float, default=0.10)
    args = parser.parse_args()

    rows = rule_rows()
    conn = duckdb.connect(str(DB_PATH), read_only=True)
    books = load_book_odds(conn, rows)

    scenarios: dict[str, list[dict]] = defaultdict(list)
    book_counts: dict[int, int] = defaultdict(int)
    best_over_avg = []
    for r in rows:
        quotes = books.get((r["fixture_id"], r["line"]), {})
        if len(quotes) < MIN_BOOKMAKERS:
            continue
        med = median(quotes.values())
        clean = {b: v for b, v in quotes.items() if v / med - 1.0 <= args.max_dev}
        avg = sum(quotes.values()) / len(quotes)
        best_book, best = max(clean.items(), key=lambda kv: kv[1])
        best_over_avg.append(best / avg - 1)
        for name, odds in (("promedio", avg), ("mejor (filtrada)", best), ("mejor (sin filtro)", max(quotes.values()))):
            if r["p"] * odds - 1.0 > 0:
                scenarios[name].append({"fixture_id": r["fixture_id"], "season": r["season"], "profit": settle(r, odds)})
        for b, v in quotes.items():
            book_counts[b] += 1
            if r["p"] * v - 1.0 > 0:
                scenarios[f"casa {b}"].append({"fixture_id": r["fixture_id"], "season": r["season"], "profit": settle(r, v)})
        if r["p"] * best - 1.0 > 0:
            scenarios[f"_best_book {best_book}"].append({})

    print(f"Reglas de Corners en produccion: {len(rows)} (partido, linea) con prob. del modelo")
    print(f"Mejor cuota (filtrada) sobre el promedio: mediana +{median(best_over_avg) * 100:.1f}%\n")
    for name in ("promedio", "mejor (filtrada)", "mejor (sin filtro)"):
        summarize(name, scenarios[name])
    print("\nUna sola casa (las 8 con mas cotizaciones de estas lineas):")
    for b, _ in sorted(book_counts.items(), key=lambda kv: -kv[1])[:8]:
        summarize(f"casa {b} ({book_counts[b]} cotiz.)", scenarios[f"casa {b}"])
    print("\nCasa que da la mejor cuota en los picks (filtrada):")
    best_books = sorted(((k.split()[1], len(v)) for k, v in scenarios.items() if k.startswith("_best_book")), key=lambda kv: -kv[1])
    print("  " + "  ".join(f"casa {b}: {n}" for b, n in best_books[:8]))


if __name__ == "__main__":
    main()
