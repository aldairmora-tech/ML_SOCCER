"""Entregable del dia en formato 'tarjeta por partido' (index arriba +
una ficha por fixture con 1X2, corners, tarjetas y los picks EV>0 bien
filtrados de ese partido). Combina predictions_<date>.json (todas las
lineas) con picks_<date>.json (candidatos EV>0).

Uso:
    python scripts/build_matchday_report.py --date 2026-10-24
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timedelta
from pathlib import Path

from ingest.config import load_settings
from scripts.fixture_status import ESTADO_CSS, fetch_status, leagues_using_xi, status_chips, status_note

REPO_ROOT = Path(__file__).resolve().parents[1]
PICKS_LOG_DIR = REPO_ROOT / "picks_log"

LIMA_OFFSET = timedelta(hours=-5)  # America/Lima, UTC-5 todo el anio (sin horario de verano)


def to_lima(starting_at_utc: str) -> str:
    dt = datetime.strptime(starting_at_utc[:19], "%Y-%m-%d %H:%M:%S") + LIMA_OFFSET
    return dt.strftime("%H:%M")

LEAGUE_NAMES = {
    564: "La Liga", 82: "Bundesliga", 8: "Premier League", 384: "Serie A",
    636: "Liga Profesional de Futbol", 648: "Serie A (Brasil)", 72: "Eredivisie",
    301: "Ligue 1", 462: "Liga Portugal", 968: "J1 League", 743: "Liga MX",
    9: "Championship", 779: "Major League Soccer", 567: "La Liga 2", 600: "Super Lig",
    672: "Liga BetPlay", 989: "Super League (China)", 208: "Pro League",
    770: "Primera Division (Uruguay)", 444: "Eliteserien", 1034: "K League 1",
    271: "Superliga (Dinamarca)", 944: "Pro League (Arabia Saudita)",
    292: "Veikkausliiga", 663: "Primera Division (Chile)", 651: "Serie B",
    764: "Primera Division (Peru)", 573: "Allsvenskan", 345: "Besta deild karla",
}

CSS = """
:root {
  --bg:#f6f5f2; --card:#ffffff; --ink:#1d1d1b; --muted:#6b6a66; --line:#e3e1dc;
  --home:#2f6db5; --draw:#a9a69e; --away:#c4572e; --mkt:#f1f0ec;
  --ok:#2e7d4f; --ok-bg:#e3f2e8; --warn:#8a6d1f; --warn-bg:#f7efd9;
  --display:"Barlow Semi Condensed","Arial Narrow",system-ui,sans-serif;
}
@media (prefers-color-scheme: dark) {
  :root:not([data-theme="light"]) {
    --bg:#151513; --card:#1f1f1c; --ink:#ecebe7; --muted:#a3a19b; --line:#33322e;
    --home:#5b93d6; --draw:#77746d; --away:#e07a52; --mkt:#262622;
    --ok:#7fcf9c; --ok-bg:#1e3326; --warn:#e2c06a; --warn-bg:#3a3220; color-scheme:dark;
  }
}
* { box-sizing:border-box; }
body { margin:0; background:var(--bg); color:var(--ink); font:15px/1.45 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif; }
main { max-width:880px; margin:0 auto; padding-inline:16px; padding-block:28px 48px; }
h1, h2 { font-family:var(--display); text-wrap:balance; margin:0; }
.top h1 { font-size:28px; }
.top p { margin:4px 0 0; color:var(--muted); }
.note { margin:16px 0 18px; padding:12px 14px; border:1px solid var(--line); border-radius:10px; background:var(--card); color:var(--muted); font-size:13.5px; }
.note.warn { border-color:var(--warn); background:var(--warn-bg); color:var(--ink); }
.summary { display:flex; gap:12px; margin-bottom:16px; flex-wrap:wrap; }
.summary .stat { background:var(--card); border:1px solid var(--line); border-radius:10px; padding:8px 14px; min-width:110px; }
.summary .stat .label { color:var(--muted); font-size:11px; text-transform:uppercase; letter-spacing:.04em; }
.summary .stat .value { font-family:var(--display); font-size:22px; font-weight:700; }
.index { margin:0 0 18px; }
.index summary { cursor:pointer; font-weight:600; font-size:14.5px; }
.index a { color:var(--ink); text-decoration:underline; text-decoration-color:var(--line); text-underline-offset:3px; }
.index a:hover { text-decoration-color:var(--home); }
.tablewrap { overflow-x:auto; }
table.lines { width:100%; border-collapse:collapse; font-size:12.5px; font-variant-numeric:tabular-nums; }
.lines th, .lines td { padding:4px 6px; border-bottom:1px solid var(--line); text-align:right; }
.lines th:first-child, .lines td:first-child { text-align:left; }
.lines thead th { color:var(--muted); font-weight:500; }
.lines td.mk { color:var(--muted); }
.card { background:var(--card); border:1px solid var(--line); border-radius:14px; padding:16px 18px 14px; margin-bottom:14px; }
.meta { display:flex; justify-content:space-between; color:var(--muted); font-size:12px; text-transform:uppercase; letter-spacing:.05em; }
.card h2 { font-size:21px; margin:2px 0 10px; }
.vs { color:var(--muted); font-weight:400; font-size:14px; margin:0 4px; }
table.probs { width:100%; border-collapse:collapse; font-variant-numeric:tabular-nums; margin-bottom:10px; }
.probs th, .probs td { padding:5px 6px; border-bottom:1px solid var(--line); text-align:right; font-size:13.5px; }
.probs th:first-child, .probs td:first-child { text-align:left; font-weight:500; }
.probs thead th { color:var(--muted); font-weight:500; font-size:12px; }
.barcell { width:40%; }
.bar { display:flex; height:10px; border-radius:5px; overflow:hidden; background:var(--line); }
.bar .h { background:var(--home); } .bar .d { background:var(--draw); } .bar .a { background:var(--away); }
.linegrid { display:grid; grid-template-columns:1fr 1fr 1fr; gap:14px; margin-top:4px; }
.linegrid > div { min-width:0; overflow-x:auto; }
.linegrid h3 { font-size:12px; margin:0 0 4px; text-transform:uppercase; letter-spacing:.05em; color:var(--muted); font-weight:600; }
.picks { margin-top:12px; border-top:1px solid var(--line); padding-top:10px; }
.picks h3 { font-size:12px; margin:0 0 6px; text-transform:uppercase; letter-spacing:.05em; color:var(--muted); font-weight:600; }
.chips { display:flex; flex-wrap:wrap; gap:6px; }
.chip { border:1px solid var(--ok); color:var(--ok); background:var(--ok-bg); border-radius:999px; padding:3px 10px; font-size:12.5px; font-variant-numeric:tabular-nums; }
.chip.susp { border-color:var(--warn); color:var(--warn); background:var(--warn-bg); }
.picks .none { margin:0; color:var(--muted); font-size:13px; }
footer { color:var(--muted); font-size:12.5px; margin-top:18px; max-width:70ch; }
.dup-warn { display:inline-block; margin-top:8px; padding:4px 10px; border-radius:8px; background:var(--warn-bg); color:var(--warn); font-size:12px; }
.unavailable { color:var(--muted); font-size:12.5px; font-style:italic; }
@media (max-width:760px) { .linegrid { grid-template-columns:1fr; } }
@media (max-width:620px) { .barcell { display:none; } }
"""


def fmt_pct(x: float) -> str:
    return f"{x * 100:.0f}%"


def lines_table(total_over: dict[str, float] | None, unit: str) -> str:
    if not total_over:
        return "<p class='unavailable'>No disponible para este partido.</p>"
    rows = []
    for line_str, p_over in total_over.items():
        rows.append(
            f"<tr><td>{float(line_str):g} {unit}</td><td>{fmt_pct(p_over)}</td><td>{fmt_pct(1 - p_over)}</td></tr>"
        )
    return (
        "<table class='lines'><thead><tr><th>Linea</th><th>Mas de</th><th>Menos de</th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table>"
    )


def find_duplicate_1x2_groups(predictions: list[dict]) -> set[int]:
    """Detecta fixtures cuya probabilidad 1X2 es IDENTICA (6 decimales) a la
    de otro(s) partido(s) de la MISMA liga y fecha -- senal de que el modelo
    de goles (team_poisson, ver manifest de esa liga) no esta diferenciando
    por equipo para esos partidos (confirmado en predictions_<date>.json,
    no es un error de renderizado). Devuelve el set de fixture_id afectados."""
    by_key: dict[tuple, list[int]] = {}
    for p in predictions:
        g = p["pred"]["goals"]
        key = (p["league_id"], round(g["p_home_win"], 6), round(g["p_draw"], 6), round(g["p_away_win"], 6))
        by_key.setdefault(key, []).append(p["fixture_id"])
    flagged: set[int] = set()
    for fixture_ids in by_key.values():
        if len(fixture_ids) > 1:
            flagged.update(fixture_ids)
    return flagged


def build_index(predictions: list[dict]) -> str:
    rows = []
    for m in predictions:
        g = m["pred"]["goals"]
        league_name = LEAGUE_NAMES.get(m["league_id"], str(m["league_id"]))
        hora = to_lima(m["starting_at"])
        fixture_id = m["fixture_id"]
        rows.append(
            f"<tr><th>{hora}</th><td class='mk'>{league_name}</td>"
            f"<td style='text-align:left'><a href='#f{fixture_id}'>{m['home_name']} vs {m['away_name']}</a></td>"
            f"<td>{fmt_pct(g['p_home_win'])}</td><td>{fmt_pct(g['p_draw'])}</td><td>{fmt_pct(g['p_away_win'])}</td></tr>"
        )
    return (
        f"<details class='index' open><summary>Partidos del dia ({len(predictions)})</summary>"
        "<div class='tablewrap'><table class='lines'><thead><tr><th>Hora</th><th>Liga</th>"
        "<th style='text-align:left'>Partido</th><th>1</th><th>X</th><th>2</th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table></div></details>"
    )


def build_card(match: dict, picks_for_fixture: list[dict], is_duplicated: bool, estado_html: str = "") -> str:
    g = match["pred"]["goals"]
    c = match["pred"]["corners"]["total_over"]
    k = match["pred"]["cards"]["total_over"]
    gou = g.get("total_over")
    league_name = LEAGUE_NAMES.get(match["league_id"], str(match["league_id"]))
    hora = to_lima(match["starting_at"])

    bar = (
        "<div class='bar'>"
        f"<div class='h' style='flex:{g['p_home_win']:.4f}'></div>"
        f"<div class='d' style='flex:{g['p_draw']:.4f}'></div>"
        f"<div class='a' style='flex:{g['p_away_win']:.4f}'></div>"
        "</div>"
    )
    btts_cell = f"BTTS {fmt_pct(g['p_btts'])}" if "p_btts" in g else ""
    probs_table = (
        "<table class='probs'><thead><tr><th></th><th>Local</th><th>Empate</th><th>Visita</th><th class='barcell'></th></tr></thead>"
        f"<tbody><tr><td>1X2</td><td>{fmt_pct(g['p_home_win'])}</td><td>{fmt_pct(g['p_draw'])}</td>"
        f"<td>{fmt_pct(g['p_away_win'])}</td><td class='barcell'>{bar}</td></tr></tbody></table>"
    )
    if btts_cell:
        probs_table += f"<p class='unavailable' style='font-style:normal'>{btts_cell}</p>"

    dup_warning = ""
    if is_duplicated:
        dup_warning = (
            "<div class='dup-warn'>Atencion: la probabilidad 1X2 de este partido es IDENTICA a la de "
            "otro(s) partido(s) de la misma liga/fecha en predictions_" + match["starting_at"][:10] +
            ".json -- el modelo de goles de esta liga (team_poisson) no esta diferenciando por equipo "
            "aqui. No usar el 1X2 de este partido sin investigar la causa.</div>"
        )

    picks_html = "<p class='none'>Sin picks EV&gt;0 en este partido.</p>"
    if picks_for_fixture:
        chips = []
        for p in sorted(picks_for_fixture, key=lambda p: -p["ev"]):
            linea = "" if p["linea"] is None else f" {p['linea']:g}"
            cls = "chip susp" if p.get("sospechoso") else "chip"
            chips.append(
                f"<span class='{cls}'>{p['market']}{linea} {p['seleccion']} -- "
                f"EV {p['ev']*100:+.1f}% (cuota {p['cuota']:.2f})</span>"
            )
        picks_html = f"<div class='chips'>{''.join(chips)}</div>"

    return f"""<div class="card" id="f{match['fixture_id']}">
  <div class="meta"><span>{league_name}</span><span>{hora}</span></div>
  <h2>{match['home_name']}<span class="vs">vs</span>{match['away_name']}</h2>
  {estado_html}
  {probs_table}
  {dup_warning}
  <div class="linegrid">
    <div><h3>Goles (mas de / menos de)</h3>{lines_table(gou, 'goles')}</div>
    <div><h3>Corners (mas de / menos de)</h3>{lines_table(c, 'corners')}</div>
    <div><h3>Tarjetas (mas de / menos de)</h3>{lines_table(k, 'tarjetas')}</div>
  </div>
  <div class="picks">
    <h3>Picks EV&gt;0 (verde = bien filtrado, amarillo = sospechoso)</h3>
    {picks_html}
  </div>
</div>"""


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", required=True)
    args = parser.parse_args()

    predictions = json.loads((PICKS_LOG_DIR / f"predictions_{args.date}.json").read_text(encoding="utf-8"))
    picks_data = json.loads((PICKS_LOG_DIR / f"picks_{args.date}.json").read_text(encoding="utf-8"))
    predictions.sort(key=lambda m: m["starting_at"])

    picks_by_fixture: dict[int, list[dict]] = {}
    for p in picks_data["picks"]:
        picks_by_fixture.setdefault(p["fixture_id"], []).append(p)

    n_picks = len(picks_data["picks"])
    n_sospechosos = sum(1 for p in picks_data["picks"] if p.get("sospechoso"))
    n_filtrados = n_picks - n_sospechosos

    duplicated_fixtures = find_duplicate_1x2_groups(predictions)
    leagues_with_dups = sorted({
        LEAGUE_NAMES.get(m["league_id"], str(m["league_id"]))
        for m in predictions if m["fixture_id"] in duplicated_fixtures
    })

    league_ids = {m["league_id"] for m in predictions}
    statuses = fetch_status(load_settings(), args.date, league_ids) if predictions else {}
    uses_xi = leagues_using_xi(league_ids)
    estado_note = status_note(predictions, statuses, "Comandos en el skill predicciones-dia.")

    index_html = build_index(predictions)
    cards_html = "\n".join(
        build_card(m, picks_by_fixture.get(m["fixture_id"], []), m["fixture_id"] in duplicated_fixtures,
                   status_chips(m, None if statuses is None else statuses.get(m["fixture_id"]), m["league_id"] in uses_xi))
        for m in predictions
    )

    dup_note_html = ""
    if duplicated_fixtures:
        dup_note_html = (
            "<div class='note warn'><b>Hallazgo de integridad de datos:</b> "
            f"{len(duplicated_fixtures)} de {len(predictions)} partidos tienen probabilidad 1X2 "
            "IDENTICA a la de otro partido de la misma liga y fecha, confirmado directamente en "
            f"predictions_{args.date}.json (no es un error de este reporte). Afecta a: "
            f"{', '.join(leagues_with_dups)}. Esas ligas usan el modelo 'team_poisson' (ver manifest), "
            "que en estos partidos no esta diferenciando por equipo -- cada ficha afectada tiene su "
            "propio aviso abajo. No usar el 1X2 de esos partidos sin investigar la causa raiz.</div>"
        )

    html = f"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Jornada {args.date}</title>
<style>{CSS}{ESTADO_CSS}</style>
</head>
<body>
<main>
  <section class="top">
    <h1>Jornada del {args.date}</h1>
    <p>{len(predictions)} partidos &middot; {len({m['league_id'] for m in predictions})} ligas &middot; generado {picks_data.get('generated_at', '?')} &middot; horas en hora de Lima/Peru (UTC&minus;5)</p>
  </section>

  <div class="note warn">
    <b>Advertencia:</b> la regla EV&gt;0 sobre cuota cruda tuvo ROI NEGATIVO en el backtest del
    pipeline original (goles -12.61%, corners -4.91%, tarjetas -2.99%/-2.49%). El ultimo dia
    liquidado de este sistema (29 modelos por liga) mostro corners en verde (+48.3% ROI, n=36) y
    1X2 en rojo (-59.6% ROI, n=30) -- muestra todavia chica para concluir nada en firme.
  </div>

  {estado_note}

  {dup_note_html}

  <div class="summary">
    <div class="stat"><div class="label">Picks EV&gt;0</div><div class="value">{n_picks}</div></div>
    <div class="stat"><div class="label">Bien filtrados</div><div class="value">{n_filtrados}</div></div>
    <div class="stat"><div class="label">Sospechosos</div><div class="value">{n_sospechosos}</div></div>
  </div>

  {index_html}

  {cards_html}

  <footer>picks_log/predictions_{args.date}.json &middot; picks_log/picks_{args.date}.json &middot; Sistema de 28 ligas / 87 modelos.</footer>
</main>
</body>
</html>
"""

    out_path = PICKS_LOG_DIR / f"ENTREGABLE_{args.date}.html"
    out_path.write_text(html, encoding="utf-8")
    print(f"Entregable guardado en {out_path}")


if __name__ == "__main__":
    main()
