"""Compara TODAS las predicciones del dia (ligas de produccion +
competiciones UEFA en evaluacion) contra el resultado real -- 1X2, corners
y tarjetas (totales reales vs la media mu_home+mu_away del modelo). Solo
calidad, no ROI (las UEFA no tienen cuotas; las de produccion ya se
liquidan aparte con scripts/settle_picks.py).

Uso:
    python scripts/compare_all_today.py --date 2026-11-03 --uefa-league-ids 2
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

from ingest.config import load_settings
from scripts.settle_picks import fetch_result

REPO_ROOT = Path(__file__).resolve().parents[1]
PICKS_LOG_DIR = REPO_ROOT / "picks_log"

LEAGUE_NAMES = {
    564: "La Liga", 82: "Bundesliga", 8: "Premier League", 384: "Serie A",
    636: "Liga Profesional (Argentina)", 648: "Brasileirao Serie A", 72: "Eredivisie",
    301: "Ligue 1", 462: "Liga Portugal", 968: "J1 League", 743: "Liga MX",
    9: "Championship", 779: "MLS", 567: "La Liga 2", 600: "Super Lig",
    672: "Liga BetPlay", 989: "Chinese Super League", 208: "Pro League (Belgica)",
    770: "Primera Division (Uruguay)", 444: "Eliteserien", 1034: "K League 1",
    271: "Superliga (Dinamarca)", 944: "Pro League (Arabia Saudita)",
    292: "Veikkausliiga", 663: "Primera Division (Chile)", 651: "Serie B (Brasil)",
    764: "Liga 1 (Peru)", 573: "Allsvenskan", 345: "Besta deild karla",
    2: "Champions League", 5: "Europa League", 2286: "Conference League",
}


def row_for_match(settings, m: dict, league_label: str) -> dict | None:
    r = fetch_result(settings, m["fixture_id"])
    if r is None:
        return None
    g, c, k = m["pred"]["goals"], m["pred"]["corners"], m["pred"]["cards"]
    hg, ag = r["home_goals"], r["away_goals"]
    probs = {"home": g["p_home_win"], "draw": g["p_draw"], "away": g["p_away_win"]}
    actual_1x2 = "home" if hg > ag else ("away" if ag > hg else "draw")
    pred_fav = max(probs, key=probs.get)
    row = {
        "league": league_label, "home": m["home_name"], "away": m["away_name"],
        "score": f"{hg}-{ag}", "actual_1x2": actual_1x2, "pred_fav": pred_fav,
        "p_actual": probs[actual_1x2], "logloss": -math.log(max(probs[actual_1x2], 1e-9)),
        "acierto": pred_fav == actual_1x2,
        "actual_corners": None, "pred_corners": c["mu_home"] + c["mu_away"],
        "actual_cards": None, "pred_cards": k["mu_home"] + k["mu_away"],
    }
    if r["corners_home"] is not None:
        row["actual_corners"] = r["corners_home"] + r["corners_away"]
    if r["cards_home"] is not None:
        row["actual_cards"] = r["cards_home"] + r["cards_away"]
    return row


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", required=True)
    parser.add_argument("--uefa-league-ids", type=int, nargs="*", default=[])
    args = parser.parse_args()

    settings = load_settings()
    rows = []

    domestic_path = PICKS_LOG_DIR / f"predictions_{args.date}.json"
    if domestic_path.exists():
        domestic = json.loads(domestic_path.read_text(encoding="utf-8"))
        for m in domestic:
            row = row_for_match(settings, m, LEAGUE_NAMES.get(m["league_id"], str(m["league_id"])))
            if row:
                rows.append(row)

    for lid in args.uefa_league_ids:
        uefa_path = PICKS_LOG_DIR / f"predictions_uefa_{lid}_{args.date}.json"
        if not uefa_path.exists():
            continue
        uefa = json.loads(uefa_path.read_text(encoding="utf-8"))
        for m in uefa:
            row = row_for_match(settings, m, LEAGUE_NAMES.get(lid, str(lid)))
            if row:
                rows.append(row)

    rows.sort(key=lambda r: r["league"])
    hdr = f"{'Liga':24} {'Partido':38} {'Marc.':7} {'Fav.':6} {'p(real)':8} {'LL':6} {'OK':4} {'Corners R/P':13} {'Tarjetas R/P':13}"
    print(hdr)
    print("-" * len(hdr))
    for x in rows:
        label = f"{x['home'][:17]} v {x['away'][:17]}"
        cr = f"{x['actual_corners']}/{x['pred_corners']:.2f}" if x["actual_corners"] is not None else f"-/{x['pred_corners']:.2f}"
        ck = f"{x['actual_cards']}/{x['pred_cards']:.2f}" if x["actual_cards"] is not None else f"-/{x['pred_cards']:.2f}"
        print(
            f"{x['league'][:24]:24} {label:38} {x['score']:7} {x['pred_fav']:6} "
            f"{x['p_actual']*100:6.1f}% {x['logloss']:5.2f} {'SI' if x['acierto'] else 'no':4} {cr:13} {ck:13}"
        )

    n = len(rows)
    if n == 0:
        print("\nSin partidos con resultado final todavia.")
        return
    hits = sum(x["acierto"] for x in rows)
    avg_ll = sum(x["logloss"] for x in rows) / n
    with_corners = [x for x in rows if x["actual_corners"] is not None]
    with_cards = [x for x in rows if x["actual_cards"] is not None]
    print()
    print(f"Total partidos: {n}")
    print(f"Acierto de favorito 1X2: {hits}/{n} ({hits/n:.0%})")
    print(f"Log-loss promedio 1X2: {avg_ll:.3f}")
    if with_corners:
        mae_c = sum(abs(x["actual_corners"] - x["pred_corners"]) for x in with_corners) / len(with_corners)
        print(f"Error absoluto medio corners: {mae_c:.2f} (n={len(with_corners)})")
    if with_cards:
        mae_k = sum(abs(x["actual_cards"] - x["pred_cards"]) for x in with_cards) / len(with_cards)
        print(f"Error absoluto medio tarjetas: {mae_k:.2f} (n={len(with_cards)})")


if __name__ == "__main__":
    main()
