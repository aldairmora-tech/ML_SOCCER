"""Compara las predicciones de predict_european_competition.py contra el
resultado real del dia (API en vivo, mismo criterio que settle_picks.py).
Solo calidad (log-loss, acierto de favorito, error de corners/tarjetas) --
no hay ROI porque esta liga no tiene cuotas.

Uso:
    python scripts/compare_uefa_today.py --league-id 2 --date 2026-11-03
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


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--league-id", type=int, required=True)
    parser.add_argument("--date", required=True)
    args = parser.parse_args()

    settings = load_settings()
    preds = json.loads((PICKS_LOG_DIR / f"predictions_uefa_{args.league_id}_{args.date}.json").read_text(encoding="utf-8"))

    rows = []
    for m in preds:
        r = fetch_result(settings, m["fixture_id"])
        if r is None:
            print(f"{m['home_name']} vs {m['away_name']}: sin resultado final todavia, se omite.")
            continue
        g, c, k = m["pred"]["goals"], m["pred"]["corners"], m["pred"]["cards"]
        hg, ag = r["home_goals"], r["away_goals"]
        probs = {"home": g["p_home_win"], "draw": g["p_draw"], "away": g["p_away_win"]}
        actual_1x2 = "home" if hg > ag else ("away" if ag > hg else "draw")
        pred_fav = max(probs, key=probs.get)
        p_actual = probs[actual_1x2]
        rows.append({
            "home": m["home_name"], "away": m["away_name"],
            "score": f"{hg}-{ag}", "actual_1x2": actual_1x2, "pred_fav": pred_fav,
            "p_actual": p_actual, "logloss": -math.log(max(p_actual, 1e-9)),
            "acierto": pred_fav == actual_1x2,
            "actual_corners": r["corners_home"] + r["corners_away"], "pred_corners": c["mu_home"] + c["mu_away"],
            "actual_cards": r["cards_home"] + r["cards_away"], "pred_cards": k["mu_home"] + k["mu_away"],
        })

    hdr = f"{'Partido':38} {'Marcador':9} {'Real':6} {'Favorito':9} {'p(real)':8} {'LogLoss':8} {'Acierto':8} {'Corners R/P':13} {'Tarjetas R/P':13}"
    print(hdr)
    print("-" * len(hdr))
    for x in rows:
        label = f"{x['home'][:17]} v {x['away'][:17]}"
        print(
            f"{label:38} {x['score']:9} {x['actual_1x2']:6} {x['pred_fav']:9} "
            f"{x['p_actual']*100:6.1f}% {x['logloss']:7.3f} {'SI' if x['acierto'] else 'no':8} "
            f"{x['actual_corners']:3d}/{x['pred_corners']:5.2f}   {x['actual_cards']:3d}/{x['pred_cards']:5.2f}"
        )

    n = len(rows)
    if n == 0:
        return
    hits = sum(x["acierto"] for x in rows)
    avg_ll = sum(x["logloss"] for x in rows) / n
    mae_corners = sum(abs(x["actual_corners"] - x["pred_corners"]) for x in rows) / n
    mae_cards = sum(abs(x["actual_cards"] - x["pred_cards"]) for x in rows) / n
    print()
    print(f"Partidos comparados: {n}")
    print(f"Acierto de favorito 1X2: {hits}/{n} ({hits/n:.0%})")
    print(f"Log-loss promedio 1X2: {avg_ll:.3f} (referencia: un modelo 'siempre 50/25/25' da ~1.04-1.20 segun resultado)")
    print(f"Error absoluto medio corners: {mae_corners:.2f} goles de linea")
    print(f"Error absoluto medio tarjetas: {mae_cards:.2f}")


if __name__ == "__main__":
    main()
