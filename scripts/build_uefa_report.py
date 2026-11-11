"""Entregable 'tarjeta por partido' para una competicion UEFA en fase de
evaluacion de calidad (Champions/Europa/Conference) -- mismo estilo que
scripts/build_matchday_report.py, pero SIN seccion de picks (esta liga no
tiene cuotas en este plan de API, confirmado en vivo: 0 filas en `odds`
para market_id 1/67/255). Solo probabilidades.

Uso:
    python scripts/build_uefa_report.py --league-id 2 --date 2026-11-03
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timedelta
from pathlib import Path

from ingest.config import load_settings
from scripts.build_matchday_report import CSS, find_duplicate_1x2_groups, fmt_pct, lines_table
from scripts.fixture_status import ESTADO_CSS, fetch_status, status_chips, status_note

REPO_ROOT = Path(__file__).resolve().parents[1]
PICKS_LOG_DIR = REPO_ROOT / "picks_log"
LIMA_OFFSET = timedelta(hours=-5)

LEAGUE_NAMES = {2: "Champions League", 5: "Europa League", 2286: "Conference League"}

GOALS_NOTE_DEFAULT = (
    "El modelo de goles (team_poisson) usa <code>half_life_days=540, min_matches=8</code>. Este ajuste es EXPLORATORIO, "
    "no validado en ventanas disjuntas (ver picks_log/DIAGNOSTICO_CHAMPIONS_2.md)."
)
GOALS_NOTES = {
    5: ("<b>Modelo de goles NO VALIDADO, aplicado como excepcion (2026-11-05):</b> los equipos con poca historia en la "
        "competicion se encogen hacia su promedio en vez de usarlo directo. Mejora el log-loss 1X2 en las 3 ventanas de "
        "prueba, pero incumplio el criterio fijado (ver picks_log/DIAGNOSTICO_EUROPA_LEAGUE_5.md). El local sigue "
        "subestimado."),
    2286: ("<b>Modelo de goles NO VALIDADO, aplicado como excepcion (2026-11-05):</b> los equipos con poca historia en la "
           "competicion se encogen hacia una estimacion con un Elo de todas las competiciones. Mejora el log-loss 1X2 en "
           "las 3 ventanas de prueba, pero empeoro la calibracion en 2023-24 (ver picks_log/DIAGNOSTICO_CONFERENCE_2286.md). "
           "Puede dar probabilidades demasiado marcadas. El local sigue subestimado."),
}


def to_lima(starting_at_utc: str) -> str:
    dt = datetime.strptime(starting_at_utc[:19], "%Y-%m-%d %H:%M:%S") + LIMA_OFFSET
    return dt.strftime("%H:%M")


def build_card(match: dict, is_duplicated: bool, estado_html: str = "") -> str:
    g = match["pred"]["goals"]
    c = match["pred"]["corners"]["total_over"]
    k = match["pred"]["cards"]["total_over"]
    gou = g.get("total_over")
    hora = to_lima(match["starting_at"])

    bar = (
        "<div class='bar'>"
        f"<div class='h' style='flex:{g['p_home_win']:.4f}'></div>"
        f"<div class='d' style='flex:{g['p_draw']:.4f}'></div>"
        f"<div class='a' style='flex:{g['p_away_win']:.4f}'></div>"
        "</div>"
    )
    probs_table = (
        "<table class='probs'><thead><tr><th></th><th>Local</th><th>Empate</th><th>Visita</th><th class='barcell'></th></tr></thead>"
        f"<tbody><tr><td>1X2</td><td>{fmt_pct(g['p_home_win'])}</td><td>{fmt_pct(g['p_draw'])}</td>"
        f"<td>{fmt_pct(g['p_away_win'])}</td><td class='barcell'>{bar}</td></tr></tbody></table>"
    )

    dup_warning = ""
    if is_duplicated:
        dup_warning = (
            "<div class='dup-warn'>1X2 cerca del promedio de la competicion: ninguno de los 2 equipos tiene "
            "muestra reciente suficiente en esta competicion (ver nota de cabecera).</div>"
        )

    return f"""<div class="card" id="f{match['fixture_id']}">
  <div class="meta"><span>{hora} Lima</span></div>
  <h2>{match['home_name']}<span class="vs">vs</span>{match['away_name']}</h2>
  {estado_html}
  {probs_table}
  {dup_warning}
  <div class="linegrid">
    <div><h3>Goles (mas de / menos de)</h3>{lines_table(gou, 'goles')}</div>
    <div><h3>Corners (mas de / menos de)</h3>{lines_table(c, 'corners')}</div>
    <div><h3>Tarjetas (mas de / menos de)</h3>{lines_table(k, 'tarjetas')}</div>
  </div>
</div>"""


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--league-id", type=int, required=True)
    parser.add_argument("--date", required=True)
    args = parser.parse_args()

    predictions = json.loads((PICKS_LOG_DIR / f"predictions_uefa_{args.league_id}_{args.date}.json").read_text(encoding="utf-8"))
    predictions.sort(key=lambda m: m["starting_at"])
    duplicated = find_duplicate_1x2_groups(predictions)
    league_name = LEAGUE_NAMES.get(args.league_id, str(args.league_id))
    goals_note = GOALS_NOTES.get(args.league_id, GOALS_NOTE_DEFAULT)

    statuses = fetch_status(load_settings(), args.date, [args.league_id]) if predictions else {}
    estado_note = status_note(predictions, statuses, "Comandos en el skill predicciones-dia.")
    cards_html = "\n".join(
        build_card(m, m["fixture_id"] in duplicated, status_chips(m, None if statuses is None else statuses.get(m["fixture_id"])))
        for m in predictions
    )

    html = f"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{league_name} {args.date}</title>
<style>{CSS}{ESTADO_CSS}</style>
</head>
<body>
<main>
  <section class="top">
    <h1>{league_name} &mdash; {args.date}</h1>
    <p>{len(predictions)} partidos &middot; horas en hora de Lima/Peru (UTC&minus;5)</p>
  </section>

  <div class="note warn">
    <b>Solo calidad predictiva -- sin cuotas, sin EV, sin picks.</b> Esta competicion no tiene filas en la
    tabla <code>odds</code> en este plan de API, asi que no se puede calcular ventaja real contra el mercado.
    {goals_note} Corners y tarjetas usan los builders genericos sin <code>own_league_position</code> (la posicion en fase de grupos
    no representa la tabla domestica).
  </div>

  {estado_note}

  {cards_html}

  <footer>picks_log/predictions_uefa_{args.league_id}_{args.date}.json &middot; scripts/predict_european_competition.py</footer>
</main>
</body>
</html>
"""

    out_path = PICKS_LOG_DIR / f"ENTREGABLE_UEFA_{args.league_id}_{args.date}.html"
    out_path.write_text(html, encoding="utf-8")
    print(f"Entregable guardado en {out_path}")


if __name__ == "__main__":
    main()
