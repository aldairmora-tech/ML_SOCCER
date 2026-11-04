"""Entregable 'linea por linea': una tabla plana con una fila por cada
combinacion (partido, mercado) del dia -- Hora / Liga / Partido / Mercado /
Linea observada / Decision -- igual que un pick real pero mostrando TODOS
los mercados, incluidos los que no cruzan EV>0 (que es la inmensa mayoria,
ver advertencia de scripts/generate_picks_per_league.py). Para cada mercado
se muestra solo la MEJOR linea/lado segun el modelo (mayor EV, aunque sea
negativo) -- no es una lista de candidatos, es "si tuvieramos que mirar una
sola linea de este mercado, cual seria y que dice el modelo sobre ella".

Requiere picks_log/predictions_<date>.json (scripts/generate_full_predictions.py)
para las probabilidades del modelo; las cuotas se leen en vivo de
data/football.duckdb (misma tabla `odds` que usa generate_picks_per_league.py).

Uso:
    python scripts/build_linea_por_linea.py --date 2026-11-02
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone, timedelta
from pathlib import Path

import duckdb

REPO_ROOT = Path(__file__).resolve().parents[1]
DB_PATH = REPO_ROOT / "data" / "football.duckdb"
PICKS_LOG_DIR = REPO_ROOT / "picks_log"

LIMA_OFFSET = timedelta(hours=-5)
CORNERS_TOTAL_LINES = [6.5, 7.5, 8.5, 9.5, 10.5, 11.5, 12.5, 13.5]
CARDS_TOTAL_LINES = [1.5, 2.5, 3.5, 4.5, 5.5, 6.5]
PREFERRED_BOOKMAKER_ID = 35  # 1xbet, misma casa que generate_picks_per_league.py
BOOKMAKER_LABEL = "1xbet"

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


def to_lima(starting_at: str) -> str:
    dt = datetime.strptime(starting_at[:19], "%Y-%m-%d %H:%M:%S") + LIMA_OFFSET
    return dt.strftime("%H:%M")


def load_odds_1x2(conn, fixture_id: int) -> dict:
    rows = conn.execute(
        "SELECT label, avg(value) FILTER (WHERE bookmaker_id = ?) AS pref, avg(value) AS avg_all, "
        "count(DISTINCT bookmaker_id) FROM odds WHERE fixture_id = ? AND market_id = 1 "
        "AND label IN ('Home','Draw','Away') GROUP BY 1",
        [PREFERRED_BOOKMAKER_ID, fixture_id],
    ).fetchall()
    out = {}
    for label, pref, avg_all, n_books in rows:
        price, src = (pref, BOOKMAKER_LABEL) if pref is not None else (avg_all, "promedio")
        if price is not None:
            out[label.lower()] = {"odds": float(price), "source": src, "n_bookmakers": int(n_books)}
    return out


def load_odds_ou(conn, fixture_id: int, market_id: int, lines: list[float]) -> dict:
    line_strs = {f"{line:g}": line for line in lines}
    rows = conn.execute(
        "SELECT total, label, avg(value) FILTER (WHERE bookmaker_id = ?) AS pref, avg(value) AS avg_all, "
        "count(DISTINCT bookmaker_id) FROM odds WHERE fixture_id = ? AND market_id = ? "
        "AND label IN ('Over','Under') GROUP BY 1, 2",
        [PREFERRED_BOOKMAKER_ID, fixture_id, market_id],
    ).fetchall()
    out: dict[float, dict] = {}
    for total_str, label, pref, avg_all, n_books in rows:
        line = line_strs.get(total_str)
        price, src = (pref, BOOKMAKER_LABEL) if pref is not None else (avg_all, "promedio")
        if line is None or price is None:
            continue
        out.setdefault(line, {})[label.lower()] = {"odds": float(price), "source": src, "n_bookmakers": int(n_books)}
    return out


def best_1x2(pred_goals: dict, odds_1x2: dict) -> dict | None:
    probs = {"home": pred_goals["p_home_win"], "draw": pred_goals["p_draw"], "away": pred_goals["p_away_win"]}
    label_es = {"home": "Local", "draw": "Empate", "away": "Visita"}
    best = None
    for side, o in odds_1x2.items():
        ev = probs[side] * o["odds"] - 1.0
        if best is None or ev > best["ev"]:
            best = {"label": label_es[side], "odds": o["odds"], "source": o["source"], "ev": ev, "n_bookmakers": o["n_bookmakers"]}
    return best


def best_ou(pred_block: dict, odds_lines: dict, sides: tuple[str, ...] = ("over", "under")) -> dict | None:
    total_over = pred_block["total_over"]
    best = None
    for line, sides_odds in odds_lines.items():
        p_over = total_over.get(line)
        if p_over is None:
            continue
        for side in sides:
            o = sides_odds.get(side)
            if o is None:
                continue
            p = p_over if side == "over" else (1.0 - p_over)
            ev = p * o["odds"] - 1.0
            if best is None or ev > best["ev"]:
                label = f"{'Mas' if side == 'over' else 'Menos'} de {line:g}"
                best = {"label": label, "odds": o["odds"], "source": o["source"], "ev": ev, "n_bookmakers": o["n_bookmakers"]}
    return best


def decision_cell(best: dict | None) -> tuple[str, str]:
    """Devuelve (linea_observada_html, decision_html)."""
    if best is None:
        return "&mdash;", "<b>EVITAR &middot; stake 0</b><br>Sin cuota utilizable en la captura."
    linea_html = f"{best['label']} &middot; {best['odds']:.2f} ({best['source']}) &middot; EV modelo {best['ev']*100:.1f}%"
    if best["ev"] > 0:
        motivo = "EV positivo solo según el modelo; falta ROI y CLV prospectivos positivos."
    else:
        motivo = "Ninguna línea supera su precio según el modelo."
    return linea_html, f"<b>EVITAR &middot; stake 0</b><br>{motivo}"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", required=True)
    args = parser.parse_args()

    predictions_path = PICKS_LOG_DIR / f"predictions_{args.date}.json"
    predictions = json.loads(predictions_path.read_text(encoding="utf-8"))
    predictions.sort(key=lambda m: m["starting_at"])

    conn = duckdb.connect(str(DB_PATH), read_only=True)

    rows_html = []
    for m in predictions:
        fx_id = m["fixture_id"]
        hora = to_lima(m["starting_at"])
        league_name = LEAGUE_NAMES.get(m["league_id"], str(m["league_id"]))
        partido = f'{m["home_name"]} vs {m["away_name"]}'
        pred = m["pred"]

        odds_1x2 = load_odds_1x2(conn, fx_id)
        odds_corners = load_odds_ou(conn, fx_id, 67, CORNERS_TOTAL_LINES)
        odds_cards = load_odds_ou(conn, fx_id, 255, CARDS_TOTAL_LINES)

        for mercado, best in (
            ("Ganador 1X2", best_1x2(pred["goals"], odds_1x2)),
            ("Corners", best_ou(pred["corners"], odds_corners)),
            ("Tarjetas", best_ou(pred["cards"], odds_cards, sides=("under",))),
        ):
            linea_html, decision_html = decision_cell(best)
            rows_html.append(
                "<tr>"
                f'<td data-l="Hora">{hora}</td>'
                f'<td data-l="Liga">{league_name}</td>'
                f'<td data-l="Partido">{partido}</td>'
                f'<td data-l="Mercado">{mercado}</td>'
                f'<td data-l="Línea observada">{linea_html}</td>'
                f'<td data-l="Decisión">{decision_html}</td>'
                "</tr>"
            )

    MESES_ES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio",
                "agosto", "septiembre", "octubre", "noviembre", "diciembre"]
    _d = datetime.strptime(args.date, "%Y-%m-%d")
    date_fmt = f"{_d.day:02d} de {MESES_ES[_d.month - 1]} de {_d.year}"
    now_lima = (datetime.now(timezone.utc) + LIMA_OFFSET).strftime("%H:%M")
    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    html = f"""<!doctype html><html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Predicciones {args.date}</title>
<style>
:root{{--bg:#f6f7f9;--card:#fff;--ink:#16202e;--mut:#5b6677;--line:#e2e6ec;--acc:#1f6f5c;--warn:#a0521b;--na:#8a93a2}}
@media (prefers-color-scheme:dark){{:root{{--bg:#0f1520;--card:#18212f;--ink:#e6ebf3;--mut:#9aa6b8;--line:#2a3547;--acc:#5fd1b3;--warn:#f0a868;--na:#7d8799}}}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 system-ui,-apple-system,Segoe UI,Roboto,sans-serif}}
main{{max-width:1180px;margin:auto;padding:28px 16px}}h1{{font-size:28px;margin:4px 0}}h2{{margin-top:36px}}
.sub{{color:var(--mut)}}.notice{{border-left:4px solid var(--warn);background:var(--card);padding:14px 16px;margin:16px 0;border-radius:6px}}
.meta{{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:8px;font-size:13px;color:var(--mut)}}
.meta code{{word-break:break-all;color:var(--ink)}}
.tw{{overflow-x:auto}}table{{border-collapse:collapse;width:100%;font-size:13px}}th,td{{text-align:left;padding:6px 8px;border-bottom:1px solid var(--line);vertical-align:top}}
th{{color:var(--mut);font-weight:600}}
footer{{color:var(--mut);font-size:12px;margin-top:30px}}
@media (max-width:640px){{th{{display:none}}td{{display:block;border:0;padding:2px 4px}}td::before{{content:attr(data-l) ": ";color:var(--mut)}}tr{{display:block;border-bottom:1px solid var(--line);padding:6px 0}}}}
</style></head><body><main>
<h1>Predicciones linea por linea &mdash; {date_fmt}</h1>
<p class="sub">EXPERIMENTO_ALDAIR &middot; sistema de 28 ligas / modelos independientes por liga. Todos los mercados son exploratorios. Stake 0.</p>
<div class="notice"><b>Stake 0 en todo.</b> Esto no es una recomendacion de apuesta. Por cada partido y mercado se muestra la UNICA
linea con mejor EV segun el modelo (aunque sea negativo) contra la cuota de <b>{BOOKMAKER_LABEL}</b> (o el promedio entre casas si esa
casa no cotiza esa linea). Hoy, de todos los partidos y mercados evaluados, <b>ningun candidato cruzo EV&gt;0 que ademas pasara los
filtros de produccion</b> (ver picks_log/picks_{args.date}.json) &mdash; la tabla de abajo documenta por que cada mercado queda fuera.</div>
<div class="meta">
<div>Fecha local: America/Lima (UTC&minus;5). Horas en hora de Lima.</div>
<div>Generado: <b>{now_lima} Lima</b> ({now_utc})</div>
<div>Casa de referencia para la cuota: <code>{BOOKMAKER_LABEL}</code> (id SportMonks 35)</div>
<div>Partidos del dia (NS, 28 ligas entrenadas): {len(predictions)}</div>
</div>
<h2>Donde evitar apuestas &middot; decision por mercado</h2>
<p class="sub">No hay lineas habilitadas para apostar hoy. El EV de una linea es una observacion del modelo; elegir el maximo entre
muchas lineas puede exagerarlo. Cada fila muestra el motivo de abstencion.</p>
<div class="tw"><table><thead><tr><th>Hora</th><th>Liga</th><th>Partido</th><th>Mercado</th><th>Linea observada</th><th>Decision</th></tr></thead>
<tbody>
{''.join(rows_html)}
</tbody></table></div>
<footer>picks_log/predictions_{args.date}.json &middot; picks_log/picks_{args.date}.json &middot; data/football.duckdb (tabla <code>odds</code>, en vivo)</footer>
</main></body></html>
"""

    out_path = PICKS_LOG_DIR / f"LINEA_POR_LINEA_{args.date}.html"
    out_path.write_text(html, encoding="utf-8")
    print(f"Entregable linea por linea guardado en {out_path} ({len(predictions)} partidos, {len(rows_html)} filas).")


if __name__ == "__main__":
    main()
