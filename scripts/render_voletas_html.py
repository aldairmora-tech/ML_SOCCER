"""Pagina HTML (artifact) de las voletas finales de una fecha:
picks_log/voletas_<fecha>.json (+ candidatos para la comparacion con la
version solo-modelo, + rendimiento acumulado si existe).

Uso:
    python -m scripts.render_voletas_html --date 2026-11-02
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timedelta
from html import escape
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
PICKS_LOG_DIR = REPO_ROOT / "picks_log"
LIMA_OFFSET = timedelta(hours=-5)
DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"]
RESPALDO = {
    "validada": ("Validada", "ok", "Regla de producción probada en 2-3 ventanas disjuntas"),
    "neutral": ("Neutral", "neutral", "Mercado de producción, sin regla específica de liga"),
    "sin_backtest": ("Sin backtest", "warn", "Mercado derivado del modelo, nunca backtesteado"),
    "rechazada_global": ("Rechazada en backtest", "bad", "AH/DC/1X2: el backtest no encontró ventaja"),
}

CSS = """
/* Layout: columna unica de boletos (ticket) apilados; resumen arriba, descartes y metodologia al final. */
:root {
  --bg:#f6f5f2; --card:#ffffff; --ink:#1d1d1b; --muted:#6b6a66; --line:#e3e1dc; --mkt:#f1f0ec;
  --home:#2f6db5; --away:#c4572e;
  --ok:#2e7d4f; --ok-bg:#e3f2e8; --warn:#8a6d1f; --warn-bg:#f7efd9; --bad:#a3382c; --bad-bg:#f8e4e0;
  --display:"Barlow Semi Condensed","Arial Narrow",system-ui,sans-serif;
  --body:"Barlow",system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;
}
@media (prefers-color-scheme: dark) {
  :root:not([data-theme="light"]) {
    --bg:#151513; --card:#1f1f1c; --ink:#ecebe7; --muted:#a3a19b; --line:#33322e; --mkt:#262622;
    --home:#5b93d6; --away:#e07a52;
    --ok:#7fcf9c; --ok-bg:#1e3326; --warn:#e2c06a; --warn-bg:#3a3220; --bad:#ef8f80; --bad-bg:#3d2320; color-scheme:dark;
  }
}
:root[data-theme="dark"] {
  --bg:#151513; --card:#1f1f1c; --ink:#ecebe7; --muted:#a3a19b; --line:#33322e; --mkt:#262622;
  --home:#5b93d6; --away:#e07a52;
  --ok:#7fcf9c; --ok-bg:#1e3326; --warn:#e2c06a; --warn-bg:#3a3220; --bad:#ef8f80; --bad-bg:#3d2320; color-scheme:dark;
}
* { box-sizing:border-box; }
body { margin:0; background:var(--bg); color:var(--ink); font:15px/1.5 var(--body); }
main { max-width:860px; margin:0 auto; padding-left:max(16px, env(safe-area-inset-left, 0px)); padding-right:max(16px, env(safe-area-inset-right, 0px)); padding-block:28px 56px; display:grid; gap:18px; }
h1, h2, h3 { font-family:var(--display); text-wrap:balance; margin:0; line-height:1.15; }
h1 { font-size:32px; font-weight:700; }
h2 { font-size:22px; font-weight:700; }
a { color:var(--home); text-underline-offset:3px; }
a:focus-visible { outline:2px solid var(--home); outline-offset:2px; border-radius:2px; }
.eyebrow { font-size:12px; text-transform:uppercase; letter-spacing:.08em; color:var(--muted); font-weight:600; }
.top { display:grid; gap:6px; }
.top p { margin:0; color:var(--muted); }
.summary { display:flex; gap:10px; flex-wrap:wrap; }
.stat { background:var(--card); border:1px solid var(--line); border-radius:10px; padding:8px 14px; min-width:120px; }
.stat .label { color:var(--muted); font-size:11px; text-transform:uppercase; letter-spacing:.05em; }
.stat .value { font-family:var(--display); font-size:24px; font-weight:700; font-variant-numeric:tabular-nums; }
.note { padding:12px 14px; border:1px solid var(--warn); background:var(--warn-bg); border-radius:10px; font-size:13.5px; }
.ticket { background:var(--card); border:1px solid var(--line); border-radius:14px; overflow:hidden; }
.ticket-head { display:flex; justify-content:space-between; align-items:baseline; gap:12px; flex-wrap:wrap; padding:14px 18px 10px; }
.ticket-head .id { font-size:12px; color:var(--muted); font-variant-numeric:tabular-nums; }
.legs { display:grid; }
.leg { padding:12px 18px; border-top:1px solid var(--line); display:grid; gap:8px; }
.leg-main { display:grid; grid-template-columns:1fr auto; gap:4px 14px; align-items:baseline; }
.leg-main > div { min-width:0; }
.match { font-size:13px; color:var(--muted); }
.match .time { font-variant-numeric:tabular-nums; font-weight:600; color:var(--ink); margin-right:6px; }
.pick { font-family:var(--display); font-size:19px; font-weight:600; }
.odds { font-family:var(--display); font-size:22px; font-weight:700; font-variant-numeric:tabular-nums; text-align:right; }
.odds small { display:block; font-family:var(--body); font-size:11px; font-weight:400; color:var(--muted); }
.probs { display:flex; gap:14px; flex-wrap:wrap; font-size:12.5px; color:var(--muted); font-variant-numeric:tabular-nums; align-items:center; }
.meter { position:relative; width:120px; height:8px; border-radius:4px; background:var(--mkt); border:1px solid var(--line); }
.meter .m { position:absolute; inset:0 auto 0 0; background:var(--home); border-radius:4px 0 0 4px; opacity:.85; }
.meter .k { position:absolute; top:-3px; bottom:-3px; width:2px; background:var(--away); }
.chips { display:flex; gap:6px; flex-wrap:wrap; }
.chip { font-size:11.5px; padding:2px 8px; border-radius:999px; border:1px solid var(--line); background:var(--mkt); }
.chip.ok { color:var(--ok); background:var(--ok-bg); border-color:transparent; }
.chip.warn { color:var(--warn); background:var(--warn-bg); border-color:transparent; }
.chip.bad { color:var(--bad); background:var(--bad-bg); border-color:transparent; }
ul.factors { list-style:none; margin:0; padding:0; display:grid; gap:4px; font-size:13.5px; }
ul.factors li { display:grid; grid-template-columns:34px 1fr; gap:8px; }
ul.factors li > span:last-child { min-width:0; }
.imp { font-variant-numeric:tabular-nums; font-weight:700; text-align:center; border-radius:6px; font-size:12px; padding:1px 0; align-self:start; }
.imp.pos { color:var(--ok); background:var(--ok-bg); } .imp.neg { color:var(--bad); background:var(--bad-bg); } .imp.zero { color:var(--muted); background:var(--mkt); }
.factor-name { font-weight:600; }
.src { color:var(--muted); font-size:12px; }
.ticket-foot { display:flex; justify-content:space-between; gap:12px; flex-wrap:wrap; padding:12px 18px 14px; border-top:2px dashed var(--line); background:var(--mkt); font-variant-numeric:tabular-nums; }
.ticket-foot .total { font-family:var(--display); font-size:28px; font-weight:700; }
.ticket-foot .meta { font-size:13px; color:var(--muted); display:flex; gap:16px; flex-wrap:wrap; align-items:center; }
.ev-pos { color:var(--ok); font-weight:600; } .ev-neg { color:var(--bad); font-weight:600; }
section.block { display:grid; gap:10px; }
.tablewrap { overflow-x:auto; background:var(--card); border:1px solid var(--line); border-radius:12px; }
table { width:100%; border-collapse:collapse; font-size:13px; font-variant-numeric:tabular-nums; }
th, td { padding:8px 10px; border-bottom:1px solid var(--line); text-align:left; vertical-align:top; }
th { color:var(--muted); font-weight:500; font-size:12px; }
tr:last-child td { border-bottom:none; }
.method { font-size:13.5px; color:var(--muted); display:grid; gap:6px; }
.method p { margin:0; max-width:68ch; }
@media (max-width: 520px) { .pick { font-size:17px; } .ticket-foot .total { font-size:24px; } }
"""


def lima(ts: str) -> datetime:
    return datetime.fromisoformat(ts) + LIMA_OFFSET


def link(url: str | None, label: str) -> str:
    if url and url.startswith(("http://", "https://")):
        return f'<a href="{escape(url)}" target="_blank" rel="noopener">{escape(label)}</a>'
    return escape(url or label)


def source_label(url: str) -> str:
    if not url.startswith("http"):
        return url
    host = url.split("/")[2].removeprefix("www.")
    return host


def leg_html(p: dict, kickoff: dict[int, str]) -> str:
    t = lima(kickoff[p["fixture_id"]]).strftime("%H:%M") if p["fixture_id"] in kickoff else ""
    label, cls, tip = RESPALDO.get(p["respaldo"], (p["respaldo"], "neutral", ""))
    chips = [f'<span class="chip {cls}" title="{escape(tip)}">{escape(label)}</span>']
    if p.get("alerta_edge"):
        chips.append('<span class="chip warn" title="El modelo discrepa del mercado en más de 12 puntos: suele ser error del modelo">Edge sospechoso</span>')
    factors = []
    for f in p.get("factores", []):
        imp = f["impacto"]
        icls = "pos" if imp > 0 else ("neg" if imp < 0 else "zero")
        src = f.get("fuente") or ""
        src_html = f' <span class="src">· {link(src, source_label(src))}</span>' if src else ""
        factors.append(f'<li><span class="imp {icls}">{imp:+d}</span><span><span class="factor-name">{escape(f["factor"])}.</span> '
                       f'{escape(f["evidencia"])}{src_html}</span></li>')
    pm, pk = p["p_modelo"], p["p_mercado"]
    return f"""
<div class="leg">
  <div class="leg-main">
    <div><div class="match"><span class="time">{t}</span>{escape(p["partido"])}</div><div class="pick">{escape(p["texto"])}</div></div>
    <div class="odds">{p["cuota"]:.2f}<small>{"1xbet" if p.get("casa_ref") == 35 else "mediana casas"}</small></div>
  </div>
  <div class="probs">
    <span class="meter" title="Barra: modelo. Marca: mercado"><span class="m" style="width:{pm * 100:.0f}%"></span><span class="k" style="left:{pk * 100:.0f}%"></span></span>
    <span>Modelo {pm:.0%}</span><span>Mercado {pk:.0%}</span><span>Ajustada {p["p_ajustada"]:.0%}</span>
  </div>
  <div class="chips">{"".join(chips)}</div>
  <ul class="factors">{"".join(factors)}</ul>
</div>"""


def ticket_html(v: dict, kickoff: dict[int, str]) -> str:
    ev = v["ev_estimado"]
    legs = "".join(leg_html(p, kickoff) for p in v["patas"])
    return f"""
<article class="ticket" id="{escape(v["id"])}">
  <div class="ticket-head"><h2>{escape(v["liga"])}</h2><span class="id">{len(v["patas"])} partidos · {escape(v["id"])}</span></div>
  <div class="legs">{legs}</div>
  <div class="ticket-foot">
    <div><div class="eyebrow">Cuota total</div><div class="total">{v["cuota_total"]:.2f}</div></div>
    <div class="meta"><span>Prob. estimada <strong>{v["p_estimada"]:.0%}</strong></span>
      <span>EV <span class="{"ev-pos" if ev >= 0 else "ev-neg"}">{ev:+.1%}</span></span></div>
  </div>
</article>"""


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", required=True)
    args = parser.parse_args()

    final = json.loads((PICKS_LOG_DIR / f"voletas_{args.date}.json").read_text(encoding="utf-8"))
    cand_path = PICKS_LOG_DIR / f"voletas_candidatos_{args.date}.json"
    cand = json.loads(cand_path.read_text(encoding="utf-8")) if cand_path.exists() else None
    perf_path = PICKS_LOG_DIR / "voletas_rendimiento.json"
    perf = json.loads(perf_path.read_text(encoding="utf-8")) if perf_path.exists() else None

    kickoff = {p["fixture_id"]: p["inicio"] for p in cand["partidos"]} if cand else {}
    voletas = sorted(final["voletas"], key=lambda v: min(kickoff.get(p["fixture_id"], "9") for p in v["patas"]))
    d = datetime.fromisoformat(args.date)
    fecha = f"{DIAS[d.weekday()]} {d.day} de {MESES[d.month - 1]} de {d.year}"
    n_legs = sum(len(v["patas"]) for v in voletas)
    validadas = sum(1 for v in voletas for p in v["patas"] if p["respaldo"] == "validada")
    avg_odds = sum(v["cuota_total"] for v in voletas) / len(voletas)

    descart_rows = "".join(
        f'<tr><td>{escape(x["partido"])}</td><td>{escape(x["pata"])}</td><td>{escape(x["motivo"])} '
        f'<span class="src">· {link(x.get("fuente"), source_label(x.get("fuente") or ""))}</span></td></tr>'
        for x in final.get("descartadas", []))

    prelim = ""
    if cand:
        rows = []
        for v in cand["voletas_preliminares"]:
            patas = " + ".join(f'{escape(cand["patas"][i]["partido"])}: {escape(cand["patas"][i]["texto"])} @{cand["patas"][i]["cuota_ref"]:.2f}' for i in v["patas"])
            rows.append(f'<tr><td>{escape(v["liga"] or "")}</td><td>{patas}</td><td>{v["cuota_total"]:.2f}</td></tr>')
        prelim = f"""
<section class="block"><h2>Versión solo modelo</h2>
<p class="method">Lo que habría armado el script sin la capa cualitativa. Se liquida igual que las finales para medir si la investigación aporta.</p>
<div class="tablewrap"><table><thead><tr><th>Liga</th><th>Patas</th><th>Cuota</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div></section>"""

    perf_html = ""
    if perf and (perf.get("acumulado_final") or perf.get("acumulado_preliminar")):
        def row(name, a):
            if not a:
                return ""
            roi = f'{a["roi"]:+.1%}' if a.get("roi") is not None else "—"
            return f'<tr><td>{name}</td><td>{a["fechas"]}</td><td>{a["ganadas"]}/{a["voletas"]}</td><td>{a["profit"]:+.2f} u</td><td>{roi}</td></tr>'
        perf_html = f"""
<section class="block"><h2>Rendimiento acumulado</h2>
<div class="tablewrap"><table><thead><tr><th>Versión</th><th>Fechas</th><th>Ganadas</th><th>Profit</th><th>ROI</th></tr></thead>
<tbody>{row("Final (con capa cualitativa)", perf.get("acumulado_final"))}{row("Solo modelo", perf.get("acumulado_preliminar"))}</tbody></table></div></section>"""

    page = f"""<title>Voletas {d.day} {MESES[d.month - 1][:3]} {d.year}</title>
<meta name="claude:viewport-fit-sides" content="cover">
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Barlow:wght@400;500;600&family=Barlow+Semi+Condensed:wght@600;700&display=swap">
<style>{CSS}</style>
<main>
  <header class="top">
    <div class="eyebrow">Voletas · modelo + investigación</div>
    <h1>{escape(fecha.capitalize())}</h1>
    <p>Combinadas de 2-3 partidos con cuota total entre 1.80 y 3.00. Horas en Lima (UTC-5).</p>
  </header>
  <div class="summary">
    <div class="stat"><div class="label">Voletas</div><div class="value">{len(voletas)}</div></div>
    <div class="stat"><div class="label">Patas</div><div class="value">{n_legs}</div></div>
    <div class="stat"><div class="label">Cuota media</div><div class="value">{avg_odds:.2f}</div></div>
    <div class="stat"><div class="label">Descartadas</div><div class="value">{len(final.get("descartadas", []))}</div></div>
    <div class="stat"><div class="label">Patas validadas</div><div class="value">{validadas}</div></div>
  </div>
  <div class="note"><strong>Antes de apostar.</strong> {escape(final.get("advertencia", ""))}</div>
  {"".join(ticket_html(v, kickoff) for v in voletas)}
  <section class="block"><h2>Descartadas por la investigación</h2>
  <div class="tablewrap"><table><thead><tr><th>Partido</th><th>Pata</th><th>Motivo</th></tr></thead><tbody>{descart_rows}</tbody></table></div></section>
  {prelim}
  {perf_html}
  <section class="block method"><h2>Cómo se arma</h2>
    <p>El modelo de cada liga da goles esperados (Dixon-Coles) y corners y tarjetas esperados por equipo (binomial negativa). De ahí salen todos los mercados: hándicaps, totales por equipo, ambos marcan. Solo se usan líneas .5, sin devolución.</p>
    <p>Cada pata compara la probabilidad del modelo con la del mercado sin margen. La barra azul es el modelo y la marca naranja el mercado. La probabilidad ajustada parte del promedio de ambos y se mueve como máximo 5 puntos según la investigación.</p>
    <p>La investigación usa diarios locales de cada país, la forma reciente, los corners y tarjetas de los últimos 6 partidos y el árbitro designado. Cada factor puntúa de −2 a +2 contra la pata.</p>
  </section>
</main>
"""
    out = PICKS_LOG_DIR / f"voletas_{args.date}.html"
    out.write_text(page, encoding="utf-8")
    print(out)


if __name__ == "__main__":
    main()
