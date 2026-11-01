"""Entregable del dia: combina predictions_<date>.json (TODAS las lineas --
gol/ganador 1X2, corners O/U, tarjetas O/U, por partido) con picks_<date>.json
(candidatos EV>0) en un solo HTML. Dos secciones: (1) lineas completas de
cada partido agrupadas por liga, (2) picks "bien filtrados" (EV>0, no
marcados [SOSPECHOSO]) ordenados por EV.

Uso:
    python scripts/build_full_entregable.py --date 2026-10-24
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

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
}

HTML_HEAD = """<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8">
<title>Entregable {date}</title>
<style>
  :root {{ color-scheme: dark; }}
  body {{ font-family: -apple-system, Segoe UI, Arial, sans-serif; background: #0f1115; color: #e6e6e6; margin: 0; padding: 20px 24px 60px; }}
  h1 {{ font-size: 22px; margin: 0 0 4px; }}
  h2 {{ font-size: 17px; margin: 30px 0 10px; color: #e6e6e6; border-bottom: 1px solid #262a33; padding-bottom: 6px; }}
  h3.league {{ font-size: 14px; margin: 22px 0 8px; color: #8ab4f8; text-transform: uppercase; letter-spacing: 0.03em; }}
  .sub {{ color: #9aa0a6; margin-bottom: 16px; font-size: 13px; }}
  .warning {{ background: #2a1f0f; border: 1px solid #8a6d1f; border-radius: 8px; padding: 12px 16px; margin-bottom: 18px; font-size: 13px; line-height: 1.5; }}
  .warning b {{ color: #e8b84b; }}
  .note {{ background: #10202a; border: 1px solid #1f5a7a; border-radius: 8px; padding: 12px 16px; margin-bottom: 18px; font-size: 13px; line-height: 1.5; }}
  .note b {{ color: #5bb8e8; }}
  .summary {{ display: flex; gap: 14px; margin-bottom: 20px; flex-wrap: wrap; }}
  .card {{ background: #1a1d24; border-radius: 10px; padding: 12px 18px; min-width: 120px; }}
  .card .label {{ color: #9aa0a6; font-size: 11px; text-transform: uppercase; letter-spacing: 0.04em; }}
  .card .value {{ font-size: 22px; font-weight: 600; margin-top: 2px; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 12.5px; margin-bottom: 8px; }}
  th, td {{ padding: 6px 8px; text-align: left; border-bottom: 1px solid #262a33; white-space: nowrap; }}
  th {{ color: #9aa0a6; font-weight: 500; text-transform: uppercase; font-size: 10.5px; letter-spacing: 0.02em; }}
  tr:hover {{ background: #1a1d24; }}
  .fixture-cell {{ font-weight: 600; color: #e6e6e6; }}
  .ev-pos {{ color: #4caf50; font-weight: 600; }}
  .badge.susp {{ background: #3a2a0f; color: #e8b84b; padding: 1px 6px; border-radius: 10px; font-size: 10px; margin-left: 6px; }}
  .fav {{ color: #4caf50; font-weight: 600; }}
  footer {{ margin-top: 30px; color: #6b7280; font-size: 11px; }}
  .toggle-note {{ color: #6b7280; font-size: 12px; margin: 4px 0 14px; }}
</style>
</head>
<body>
  <h1>Entregable -- {date}</h1>
  <div class="sub">Sistema de 28 ligas / 87 modelos (scripts/predict_per_league.py). Generado: {generated_at}</div>

  <div class="warning">
    <b>Advertencia:</b> el pipeline ORIGINAL (modelo compartido de 32 ligas, arquitectura
    distinta a este) backtesteo la regla EV&gt;0 sobre cuota cruda y midio ROI negativo en los
    3 mercados (goles -12.61%, corners -4.91%, tarjetas -2.99%/-2.49%). El dia liquidado mas
    reciente de ESTE sistema (29 modelos por liga, ver picks_log/performance_summary.json)
    mostro corners en verde (+48.3% ROI, n=36) y 1X2 en rojo (-59.6% ROI, n=30) -- con muestra
    todavia chica para concluir nada en firme. Usar con criterio.
  </div>

  <div class="summary">
    <div class="card"><div class="label">Fixtures con prediccion</div><div class="value">{n_fixtures}</div></div>
    <div class="card"><div class="label">Picks EV&gt;0 totales</div><div class="value">{n_picks}</div></div>
    <div class="card"><div class="label">Picks bien filtrados</div><div class="value">{n_filtered}</div></div>
    <div class="card"><div class="label">Sospechosos (excluidos abajo)</div><div class="value">{n_sospechosos}</div></div>
  </div>
"""

HTML_TAIL = """
  <footer>picks_log/predictions_{date}.json &middot; picks_log/picks_{date}.json</footer>
</body>
</html>
"""


def fmt_pct(x: float) -> str:
    return f"{x * 100:.0f}%"


def pick_display_line(total_over: dict[str, float]) -> tuple[str, float]:
    """Elige la linea de O/U mas cercana a 50% (la mas informativa para mostrar
    una sola linea por partido en la tabla de 'todas las lineas')."""
    best_line, best_p = None, None
    for line_str, p_over in total_over.items():
        if best_p is None or abs(p_over - 0.5) < abs(best_p - 0.5):
            best_line, best_p = line_str, p_over
    return best_line, best_p


def build_lines_section(predictions: list[dict]) -> str:
    by_league: dict[int, list[dict]] = {}
    for p in predictions:
        by_league.setdefault(p["league_id"], []).append(p)

    out = ['<h2>1. Lineas disponibles por partido (gol/ganador, corners, tarjetas)</h2>',
           '<div class="toggle-note">Por espacio, corners y tarjetas muestran la linea O/U mas cercana a 50% de probabilidad -- el detalle completo (todas las lineas) esta en picks_log/predictions_{}.json</div>'.format(predictions[0]["starting_at"][:10] if predictions else "")]

    for league_id in sorted(by_league, key=lambda lid: LEAGUE_NAMES.get(lid, str(lid))):
        matches = sorted(by_league[league_id], key=lambda m: m["starting_at"])
        league_name = LEAGUE_NAMES.get(league_id, f"Liga {league_id}")
        out.append(f'<h3 class="league">{league_name} ({len(matches)})</h3>')
        out.append("<table><thead><tr>"
                    "<th>Hora</th><th>Partido</th><th>1X2 (L/E/V)</th><th>Favorito</th>"
                    "<th>Corners linea</th><th>Tarjetas linea</th></tr></thead><tbody>")
        for m in matches:
            g = m["pred"]["goals"]
            c = m["pred"]["corners"]["total_over"]
            k = m["pred"]["cards"]["total_over"]
            hora = m["starting_at"][11:16]
            fixture_label = f'{m["home_name"]} vs {m["away_name"]}'
            probs = {"Local": g["p_home_win"], "Empate": g["p_draw"], "Visita": g["p_away_win"]}
            fav_label, fav_p = max(probs.items(), key=lambda kv: kv[1])
            corners_line, corners_p = pick_display_line(c)
            cards_line, cards_p = pick_display_line(k)
            out.append(
                f"<tr><td>{hora}</td><td class='fixture-cell'>{fixture_label}</td>"
                f"<td>{fmt_pct(g['p_home_win'])} / {fmt_pct(g['p_draw'])} / {fmt_pct(g['p_away_win'])}</td>"
                f"<td class='fav'>{fav_label} ({fmt_pct(fav_p)})</td>"
                f"<td>O {corners_line}: {fmt_pct(corners_p)}</td>"
                f"<td>O {cards_line}: {fmt_pct(cards_p)}</td></tr>"
            )
        out.append("</tbody></table>")
    return "\n".join(out)


def build_picks_section(picks: list[dict], fixture_info: dict[int, dict]) -> tuple[str, int, int]:
    filtered = [p for p in picks if not p.get("sospechoso")]
    sospechosos = [p for p in picks if p.get("sospechoso")]
    filtered.sort(key=lambda p: -p["ev"])

    out = ['<h2>2. Picks bien filtrados (EV&gt;0, sin marca [SOSPECHOSO])</h2>',
           '<table><thead><tr>'
           '<th>Hora</th><th>Partido</th><th>Liga</th><th>Mercado</th><th>Linea</th><th>Lado</th>'
           '<th>P.modelo</th><th>Cuota</th><th>EV</th><th>#Casas</th></tr></thead><tbody>']
    for p in filtered:
        fx = fixture_info.get(p["fixture_id"], {})
        linea = "-" if p["linea"] is None else f"{p['linea']:g}"
        league_name = LEAGUE_NAMES.get(fx.get("league_id"), str(fx.get("league_id", "?")))
        hora = fx.get("starting_at", "")[11:16]
        label = f'{fx.get("home_name", "?")} vs {fx.get("away_name", "?")}'
        out.append(
            f"<tr><td>{hora}</td><td class='fixture-cell'>{label}</td><td>{league_name}</td>"
            f"<td>{p['market']}</td><td>{linea}</td><td>{p['seleccion']}</td>"
            f"<td>{fmt_pct(p['p_modelo'])}</td><td>{p['cuota']:.2f}</td>"
            f"<td class='ev-pos'>{p['ev']*100:+.1f}%</td><td>{p['n_bookmakers']}</td></tr>"
        )
    out.append("</tbody></table>")
    return "\n".join(out), len(filtered), len(sospechosos)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", required=True)
    args = parser.parse_args()

    predictions = json.loads((PICKS_LOG_DIR / f"predictions_{args.date}.json").read_text(encoding="utf-8"))
    picks_data = json.loads((PICKS_LOG_DIR / f"picks_{args.date}.json").read_text(encoding="utf-8"))

    fixture_info = {p["fixture_id"]: p for p in predictions}
    lines_html = build_lines_section(predictions)
    picks_html, n_filtered, n_sospechosos = build_picks_section(picks_data["picks"], fixture_info)

    html = HTML_HEAD.format(
        date=args.date, generated_at=picks_data.get("generated_at", "?"),
        n_fixtures=len(predictions), n_picks=len(picks_data["picks"]),
        n_filtered=n_filtered, n_sospechosos=n_sospechosos,
    ) + lines_html + picks_html + HTML_TAIL.format(date=args.date)

    out_path = PICKS_LOG_DIR / f"ENTREGABLE_{args.date}.html"
    out_path.write_text(html, encoding="utf-8")
    print(f"Entregable guardado en {out_path}")


if __name__ == "__main__":
    main()
