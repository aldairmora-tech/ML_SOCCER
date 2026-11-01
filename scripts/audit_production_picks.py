"""Auditoria 2026-10-30: ¿que gana y que pierde de lo que produccion apuesta HOY?

Reproduce la seleccion de produccion llamando a
generate_picks_per_league.build_candidates (mismos LEAGUE_SELECTION_OVERRIDES,
DISABLE_1X2, Cards solo Under, corners_lines_allowed...) partido por partido,
con las probabilidades sin leakage de los backtests con re-entreno anual
(picks_log/annual_refit_<liga>/ o laliga_refit/, config "prod") y las cuotas
de --bookmaker (default 35 = 1xbet, lo que produccion usa desde 2026-10-30).
`n_bookmakers` cuenta todas las casas, igual que produccion (--min-bookmakers 3).

Agrupa los picks por "unidad de regla" = liga + mercado + lado (+ linea si la
liga restringe lineas) y clasifica cada una:
  VALIDADA  positiva en todas las temporadas con n>=20 (>=4) e IC95% > 0;
  POSITIVA  ROI pooled > 0;
  NEGATIVA  ROI pooled < 0;
  PIERDE    IC95% entero bajo cero, o negativa en todas las temporadas con n>=20.

Uso:
    python -m scripts.audit_production_picks
    python -m scripts.audit_production_picks --bookmaker avg
"""

from __future__ import annotations

import argparse
from collections import defaultdict

import duckdb

import scripts.experiment_la_liga_annual_refit as refit
import scripts.generate_picks_per_league as gp
from scripts.backtest_double_chance import bootstrap_ci
from scripts.predict_per_league import LEAGUE_REGISTRY
from scripts.scan_bookmaker_rules import DB_PATH, load_quotes, price

MIN_N = 20


def fixture_inputs(rows: list[dict]) -> dict[int, dict]:
    """fixture_id -> {league_id, season, pred (formato build_candidates), resultado por seleccion}."""
    out: dict[int, dict] = {}
    for r in rows:
        fx = out.setdefault(r["fixture_id"], {
            "league_id": r["league_id"], "season": r["season"],
            "pred": {"goals": {}, "corners": {"total_over": {}}, "cards": {"total_over": {}}},
            "won": {},
        })
        m, sel = r["market"], r["seleccion"]
        if m == "1X2 (goles)":
            fx["pred"]["goals"][{"home": "p_home_win", "draw": "p_draw", "away": "p_away_win"}[sel]] = r["p_modelo"]
            fx["won"][(m, sel)] = r["gano"]
        else:
            block = "corners" if m.startswith("Corners") else "cards"
            if sel.startswith("Over"):
                fx["pred"][block]["total_over"][r["linea"]] = r["p_modelo"]
            fx["won"][(m, f"{sel.split()[0]} {r['linea']}")] = r["gano"]
    return out


def odds_dict(quotes: dict, fid: int, market: str, bookmaker: str) -> dict:
    """Cuotas en el formato que build_candidates espera, a precio de `bookmaker`."""
    if market == "1X2 (goles)":
        out = {}
        for side in ("home", "draw", "away"):
            q = quotes.get((fid, market, side), {})
            p = price(q, bookmaker)
            if p is not None:
                out[side] = {"odds": p, "n_bookmakers": len(q)}
        return out
    lines = gp.CORNERS_TOTAL_LINES if market.startswith("Corners") else gp.CARDS_TOTAL_LINES
    out: dict[float, dict] = {}
    for line in lines:
        for side in ("Over", "Under"):
            q = quotes.get((fid, market, f"{side} {line:g}"), {})
            p = price(q, bookmaker)
            if p is not None:
                out.setdefault(line, {})[side.lower()] = {"odds": p, "n_bookmakers": len(q)}
    return out


def unit_of(c: dict, league_id: int) -> tuple:
    ov = gp.LEAGUE_SELECTION_OVERRIDES.get(league_id, {})
    side = c["seleccion"].split()[0]
    restricts = (c["market"].startswith("Corners") and ov.get("corners_lines_allowed")) or \
                (c["market"].startswith("Cards") and ov.get("cards_lines_allowed"))
    return (league_id, c["market"], side, c["linea"] if restricts else None)


def classify(picks: list[dict]) -> tuple[str, dict]:
    by = defaultdict(list)
    for p in picks:
        by[p["season"]].append(p["profit"])
    usable = {s: v for s, v in by.items() if len(v) >= MIN_N}
    roi = sum(p["profit"] for p in picks) / len(picks)
    lo, hi = bootstrap_ci(picks, 2000)
    pos = sum(sum(v) > 0 for v in usable.values())
    if len(usable) >= 4 and pos == len(usable) and lo > 0:
        tag = "VALIDADA"
    elif hi < 0 or (len(usable) >= 2 and pos == 0):
        tag = "PIERDE"
    elif roi > 0:
        tag = "POSITIVA"
    else:
        tag = "NEGATIVA"
    return tag, {"n": len(picks), "roi": roi, "ci": (lo, hi), "pos": pos, "usable": len(usable),
                 "by": {s: (sum(v) / len(v), len(v)) for s, v in sorted(by.items())}}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--bookmaker", default="35")
    parser.add_argument("--min-bookmakers", type=int, default=3)
    args = parser.parse_args()

    rows = []
    missing = []
    for lg in sorted(LEAGUE_REGISTRY):
        refit.set_league(lg)
        data = refit.load("prod")
        if not data:
            missing.append(lg)
            continue
        for season, picks in data.items():
            if season < "2021-22":
                continue
            rows += [{**p, "league_id": lg, "season": season} for p in picks]
    conn = duckdb.connect(str(DB_PATH), read_only=True)
    quotes = load_quotes(conn, sorted({r["fixture_id"] for r in rows}))

    units: dict[tuple, list[dict]] = defaultdict(list)
    for fid, fx in fixture_inputs(rows).items():
        pred = fx["pred"]
        if len(pred["goals"]) < 3:
            pred["goals"] = {"p_home_win": 0.0, "p_draw": 0.0, "p_away_win": 0.0}
        # el volcado solo tiene probabilidad para las lineas que el backtest vio con cuota
        odds_corners = {l: o for l, o in odds_dict(quotes, fid, "Corners Over/Under", args.bookmaker).items() if l in pred["corners"]["total_over"]}
        odds_cards = {l: o for l, o in odds_dict(quotes, fid, "Cards Over/Under", args.bookmaker).items() if l in pred["cards"]["total_over"]}
        cands = gp.build_candidates(
            fid, fx["league_id"], pred,
            odds_dict(quotes, fid, "1X2 (goles)", args.bookmaker),
            odds_corners, odds_cards, args.min_bookmakers,
        )
        for c in cands:
            key = (c["market"], c["seleccion"] if c["market"] == "1X2 (goles)" else f"{c['seleccion'].split()[0]} {c['linea']}")
            won = fx["won"].get(key)
            if won is None:
                continue
            units[unit_of(c, fx["league_id"])].append({
                "fixture_id": fid, "season": fx["season"], "profit": (c["cuota"] - 1.0) if won else -1.0,
            })

    if missing:
        print(f"Ligas sin corridas de re-entreno anual (no auditadas): {missing}\n")
    totals = defaultdict(list)
    print(f"Cuota: casa {args.bookmaker}. Temporadas 2021-22 .. 2025-26.\n")
    print(f"{'liga':>5} {'mercado':<8} {'lado':<6} {'linea':>5} {'veredicto':<9} {'n':>5} {'ROI':>7}  IC95%            temporadas")
    for key in sorted(units, key=lambda k: (k[0], k[1], k[2], k[3] or 0)):
        tag, s = classify(units[key])
        totals[tag] += units[key]
        totals["TOTAL"] += units[key]
        lg, market, side, line = key
        per = "  ".join(f"{k[2:]}:{v * 100:+.1f}({n})" for k, (v, n) in s["by"].items())
        print(f"{lg:>5} {market[:8]:<8} {side:<6} {'' if line is None else line:>5} {tag:<9} {s['n']:>5} {s['roi'] * 100:+6.2f}%  "
              f"[{s['ci'][0] * 100:+.1f},{s['ci'][1] * 100:+.1f}]  {per}")
    print()
    for tag in ("VALIDADA", "POSITIVA", "NEGATIVA", "PIERDE", "TOTAL"):
        ps = totals.get(tag, [])
        if ps:
            lo, hi = bootstrap_ci(ps, 2000)
            print(f"{tag:<9} n={len(ps):>6} roi={sum(p['profit'] for p in ps) / len(ps) * 100:+6.2f}% CI[{lo * 100:+.1f},{hi * 100:+.1f}]")
    keep = totals.get("VALIDADA", []) + totals.get("POSITIVA", [])
    if keep:
        lo, hi = bootstrap_ci(keep, 2000)
        print(f"{'sin NEG/PIERDE':<9} n={len(keep):>6} roi={sum(p['profit'] for p in keep) / len(keep) * 100:+6.2f}% CI[{lo * 100:+.1f},{hi * 100:+.1f}]  (ojo: seleccionado mirando estos mismos datos)")


if __name__ == "__main__":
    main()
