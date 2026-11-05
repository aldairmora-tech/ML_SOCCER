"""Resumen del dia liquidado en un solo HTML: picks (settlement_<date>.json),
voletas (voletas_liquidacion_<date>.json), el modelo contra los resultados de
todos los partidos y los acumulados. No liquida ni escribe en la base: correr
antes scripts/settle_picks.py y scripts/settle_voletas.py.

Uso:
    python -m scripts.build_resumen_dia --date 2026-11-04
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from html import escape
from pathlib import Path

import httpx

from ingest.config import load_settings
from scripts.analyze_settlement_history import load_all_settled_picks, summarize
from scripts.build_matchday_report import CSS, LEAGUE_NAMES, to_lima
from scripts.settle_picks import fetch_result
from scripts.settle_voletas import settle_leg

REPO_ROOT = Path(__file__).resolve().parents[1]
PICKS_LOG_DIR = REPO_ROOT / "picks_log"
UEFA_SECTIONS = {
    2: ("Champions League", "Champions, exploratoria y sin cuotas"),
    5: ("Europa League", "Europa League, modelo de goles no validado y sin cuotas"),
    2286: ("Conference League", "Conference League, modelo de goles no validado y sin cuotas"),
}

EXTRA_CSS = """
.ok { color:var(--ok); font-weight:600; } .bad { color:var(--away); font-weight:600; } .pend { color:var(--warn); font-weight:600; }
section { margin-top:26px; } section > h2 { font-size:22px; margin-bottom:10px; }
h3.sub { font-size:12px; margin:14px 0 6px; text-transform:uppercase; letter-spacing:.05em; color:var(--muted); font-weight:600; }
.lines td.left, .lines th.left { text-align:left; }
.voleta { background:var(--card); border:1px solid var(--line); border-radius:14px; padding:12px 16px; margin-bottom:10px; }
.voleta .head { display:flex; justify-content:space-between; gap:12px; flex-wrap:wrap; font-weight:600; margin-bottom:6px; }
.limit { color:var(--warn); font-size:11.5px; white-space:nowrap; }
"""


def _count(value: int, singular: str, plural: str) -> str:
    return f"{value} {singular if value == 1 else plural}"


def outcome(r: dict) -> str:
    if r["home_goals"] > r["away_goals"]:
        return "home"
    return "away" if r["home_goals"] < r["away_goals"] else "draw"


def match_row(match: dict, r: dict | None) -> dict:
    """Una fila partido contra modelo. Con r=None el partido queda sin resultado."""
    g, c, k = match["pred"]["goals"], match["pred"]["corners"], match["pred"]["cards"]
    probs = {"home": g["p_home_win"], "draw": g["p_draw"], "away": g["p_away_win"]}
    row = {"match": match, "result": r, "probs": probs, "favorite": max(probs, key=probs.get),
           "p_over25": (g.get("total_over") or {}).get("2.5"), "p_btts": g.get("p_btts"),
           "corners_exp": c["mu_home"] + c["mu_away"], "cards_exp": k["mu_home"] + k["mu_away"]}
    if r is not None:
        row["actual"] = outcome(r)
        row["goals_total"] = r["home_goals"] + r["away_goals"]
        row["corners_total"] = None if r["corners_home"] is None else r["corners_home"] + r["corners_away"]
        row["cards_total"] = None if r["cards_home"] is None else r["cards_home"] + r["cards_away"]
    return row


def _hits(rows: list[dict], prob_key: str, happened) -> dict | None:
    usable = [x for x in rows if x[prob_key] is not None]
    if not usable:
        return None
    return {"n": len(usable),
            "hits": sum((x[prob_key] >= 0.5) == happened(x) for x in usable),
            "expected": sum(max(x[prob_key], 1 - x[prob_key]) for x in usable)}


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def model_summary(rows: list[dict]) -> dict | None:
    """Solo partidos con resultado. Esperado = suma de la probabilidad del lado elegido."""
    done = [x for x in rows if x["result"] is not None]
    if not done:
        return None
    corners = [x for x in done if x["corners_total"] is not None]
    cards = [x for x in done if x["cards_total"] is not None]
    return {
        "n": len(done),
        "favorite": {"n": len(done), "hits": sum(x["favorite"] == x["actual"] for x in done),
                     "expected": sum(x["probs"][x["favorite"]] for x in done)},
        "over25": _hits(done, "p_over25", lambda x: x["goals_total"] > 2.5),
        "btts": _hits(done, "p_btts", lambda x: x["result"]["home_goals"] > 0 and x["result"]["away_goals"] > 0),
        "corners": {"real": _mean([x["corners_total"] for x in corners]), "expected": _mean([x["corners_exp"] for x in corners])},
        "cards": {"real": _mean([x["cards_total"] for x in cards]), "expected": _mean([x["cards_exp"] for x in cards])},
    }


def leg_detail(leg: dict, r: dict | None) -> dict:
    """Resultado de una pata: acierto, lo que paso y si quedo al limite de la linea."""
    if r is None:
        return {"won": None, "actual": "Sin resultado", "at_limit": False}
    mk, line = leg["mercado"], leg.get("linea")
    family = "goals" if mk in ("1x2", "dc", "btts") or mk.startswith("goals") else mk.split("_")[0]
    h, a = {"goals": (r["home_goals"], r["away_goals"]), "corners": (r["corners_home"], r["corners_away"]),
            "cards": (r["cards_home"], r["cards_away"])}[family]
    if h is None or a is None:
        return {"won": None, "actual": "Sin estadistica", "at_limit": False}
    if mk.endswith("_team_home"):
        value = h
    elif mk.endswith("_team_away"):
        value = a
    else:
        value = h + a
    singular, plural = {"goals": ("gol", "goles"), "corners": ("corner", "corners"), "cards": ("tarjeta", "tarjetas")}[family]
    actual = f"{h}-{a}" if mk in ("1x2", "dc", "btts") else _count(value, singular, plural)
    return {"won": settle_leg(leg, r), "actual": actual,
            "at_limit": line is not None and mk.endswith(("_total", "_team_home", "_team_away")) and abs(value - line) <= 0.5}


def voletas_stats(voletas: list[dict], discards: list[dict], results: dict) -> dict:
    """Patas contra lo esperado, con doble oportunidad y voletas cortas aparte."""
    played = [(p, won) for v in voletas for p, won in zip(v["patas"], v["resultado_patas"]) if won is not None]
    dc = [won for p, won in played if p["mercado"] == "dc"]
    short = [v for v in voletas if v.get("perfil") == "corta" and v["gano"] is not None]
    settled_discards = [leg_detail(d, results.get(d.get("fixture_id")))["won"] for d in discards]
    settled_discards = [w for w in settled_discards if w is not None]
    return {
        "legs": len(played), "legs_won": sum(won for _, won in played),
        "legs_expected": sum(p["p_ajustada"] for p, _ in played if p.get("p_ajustada") is not None),
        "dc": len(dc), "dc_won": sum(dc),
        "short": len(short), "short_won": sum(bool(v["gano"]) for v in short),
        "discards": len(settled_discards), "discards_won": sum(settled_discards),
    }


def _pick_label(pick: dict) -> tuple[str, str]:
    market = {"1X2 (goles)": "1X2", "Corners Over/Under": "Corners", "Cards Over/Under": "Tarjetas"}.get(pick["market"], pick["market"])
    seleccion = pick["seleccion"]
    seleccion = {"home": "Local", "draw": "Empate", "away": "Visita"}.get(seleccion, seleccion)
    return market, seleccion.replace("Over", "Mas de").replace("Under", "Menos de")


def _pick_actual(pick: dict) -> str:
    r = pick["resultado_real"]
    if pick["market"].startswith("Corners"):
        return _count(r["corners_home"] + r["corners_away"], "corner", "corners")
    if pick["market"].startswith("Cards"):
        return _count(r["cards_home"] + r["cards_away"], "tarjeta", "tarjetas")
    return f"{r['home_goals']}-{r['away_goals']}"


def _won_cell(won: bool | None) -> str:
    if won is None:
        return "<span class='pend'>Pendiente</span>"
    return "<span class='ok'>&#10003; Gano</span>" if won else "<span class='bad'>&#10007; Perdio</span>"


def _stat(label: str, value: str) -> str:
    return f"<div class='stat'><div class='label'>{escape(label)}</div><div class='value'>{escape(value)}</div></div>"


def _table(headers: list[str], rows: list[str], left_cols: int = 1) -> str:
    head = "".join(f"<th class='{'left' if i < left_cols else ''}'>{escape(h)}</th>" for i, h in enumerate(headers))
    return f"<div class='tablewrap'><table class='lines'><thead><tr>{head}</tr></thead><tbody>{''.join(rows)}</tbody></table></div>"


def _ratio(block: dict | None) -> str:
    return "-" if block is None else f"{block['hits']}/{block['n']} (esperado {block['expected']:.1f})"


def _fmt_mean(value: float | None) -> str:
    return "-" if value is None else f"{value:.1f}"


def picks_section(settlement: dict | None, names: dict[int, str]) -> str:
    if settlement is None:
        return "<section><h2>Picks</h2><p class='unavailable'>No hay liquidacion de picks para esta fecha.</p></section>"
    rows = []
    for p in sorted(settlement["settled_picks"], key=lambda x: -x["profit"]):
        market, seleccion = _pick_label(p)
        suspect = " <span class='limit'>sospechoso</span>" if p.get("sospechoso") else ""
        name = names.get(p["fixture_id"]) or f"Partido {p['fixture_id']}"
        rows.append(
            f"<tr><td class='left'>{escape(name)}{suspect}</td><td class='left'>{escape(market)}</td>"
            f"<td class='left'>{escape(seleccion)}</td><td>{p['p_modelo'] * 100:.0f}%</td><td>{p['cuota']:.2f}</td>"
            f"<td>{escape(_pick_actual(p))}</td><td>{_won_cell(p['gano'])}</td><td>{p['profit']:+.2f}u</td></tr>"
        )
    table = _table(["Partido", "Mercado", "Seleccion", "Modelo", "Cuota", "Resultado", "Estado", "Profit"], rows, 3) if rows else "<p class='unavailable'>No hubo picks liquidados.</p>"
    pending = settlement.get("pending_fixtures") or []
    note = f"<p class='unavailable'>Sin liquidar: {escape(', '.join(names.get(f, str(f)) for f in pending))}.</p>" if pending else ""
    return f"<section><h2>Picks</h2>{table}{note}</section>"


def voletas_section(liquidation: dict | None, discards: list[dict], results: dict) -> str:
    if liquidation is None:
        return "<section><h2>Voletas</h2><p class='unavailable'>No hay liquidacion de voletas para esta fecha.</p></section>"
    parts = ["<section><h2>Voletas</h2>"]
    final = liquidation.get("final")
    if final:
        voletas = final["voletas"]
        for v in voletas:
            profit = "" if v.get("profit") is None else f" &middot; {v['profit']:+.2f}u"
            cuota = "sin cuota real" if v.get("cuota_total") is None else f"cuota {v['cuota_total']:.2f}"
            rows = []
            for leg, won in zip(v["patas"], v["resultado_patas"]):
                detail = leg_detail(leg, results.get(leg["fixture_id"]))
                limit = " <span class='limit'>al limite</span>" if detail["at_limit"] else ""
                rows.append(f"<tr><td class='left'>{escape(leg['partido'])}</td><td class='left'>{escape(leg.get('texto') or leg['mercado'])}</td>"
                            f"<td>{escape(detail['actual'])}{limit}</td><td>{_won_cell(won)}</td></tr>")
            parts.append(f"<div class='voleta'><div class='head'><span>{escape(str(v['id']))} &middot; {escape(str(v.get('perfil') or 'normal'))} &middot; {cuota}</span>"
                         f"<span>{_won_cell(v['gano'])}{profit}</span></div>{_table(['Partido', 'Pata', 'Resultado', 'Estado'], rows, 2)}</div>")
        s = voletas_stats(voletas, discards, results)
        lines = [f"Patas acertadas: {s['legs_won']}/{s['legs']} (esperadas {s['legs_expected']:.1f})."]
        if s["dc"]:
            lines.append(f"Doble oportunidad, aparte: {s['dc_won']}/{s['dc']}.")
        if s["short"]:
            lines.append(f"Voletas cortas, aparte: {s['short_won']}/{s['short']}.")
        if s["discards"]:
            lines.append(f"Descartes, como si se hubieran jugado: {s['discards_won']}/{s['discards']}.")
        parts.append(f"<p>{escape(' '.join(lines))}</p>")
    prelim = liquidation.get("preliminar")
    if prelim:
        r = prelim["resumen"]
        parts.append(f"<p>Preliminar, solo modelo y mercado: {r['ganadas']}/{r['liquidadas']} ganadas, {r['profit']:+.2f}u.</p>")
    parts.append("</section>")
    return "".join(parts)


def _model_rows(rows: list[dict]) -> list[str]:
    side = {"home": "Local", "draw": "Empate", "away": "Visita"}
    out = []
    for x in sorted(rows, key=lambda y: y["match"]["starting_at"]):
        m, r = x["match"], x["result"]
        name = f"{m['home_name']} vs {m['away_name']}"
        league = LEAGUE_NAMES.get(m["league_id"]) or UEFA_SECTIONS.get(m["league_id"], (str(m["league_id"]),))[0]
        first = f"<td class='left'>{escape(to_lima(m['starting_at']))} {escape(name)}<br><span class='unavailable'>{escape(league)}</span></td>"
        p25 = "-" if x["p_over25"] is None else f"{x['p_over25'] * 100:.0f}%"
        if r is None:
            out.append(f"<tr>{first}<td colspan='5' class='left'><span class='pend'>Sin resultado final</span></td></tr>")
            continue
        fav_ok = "ok" if x["favorite"] == x["actual"] else "bad"
        corners = "-" if x["corners_total"] is None else f"{x['corners_total']} / {x['corners_exp']:.1f}"
        cards = "-" if x["cards_total"] is None else f"{x['cards_total']} / {x['cards_exp']:.1f}"
        out.append(f"<tr>{first}<td>{r['home_goals']}-{r['away_goals']}</td>"
                   f"<td><span class='{fav_ok}'>{side[x['favorite']]} {x['probs'][x['favorite']] * 100:.0f}%</span></td>"
                   f"<td>{x['goals_total']} / {p25}</td><td>{corners}</td><td>{cards}</td></tr>")
    return out


def model_section(title: str, rows: list[dict]) -> str:
    if not rows:
        return ""
    s = model_summary(rows)
    line = "" if s is None else (
        f"<p>Favorito 1X2 {_ratio(s['favorite'])}. Lado de 2.5 goles {_ratio(s['over25'])}. Ambos marcan {_ratio(s['btts'])}. "
        f"Corners, media real {_fmt_mean(s['corners']['real'])} contra {_fmt_mean(s['corners']['expected'])} esperados. "
        f"Tarjetas, media real {_fmt_mean(s['cards']['real'])} contra {_fmt_mean(s['cards']['expected'])} esperadas.</p>"
    )
    table = _table(["Partido", "Marcador", "Favorito", "Goles / P(+2.5)", "Corners real / esp.", "Tarjetas real / esp."], _model_rows(rows))
    return f"<h3 class='sub'>{escape(title)}</h3>{line}{table}"


def cumulative_section(all_picks: list[dict], history: dict | None) -> str:
    rows = []
    groups = {"Todos": all_picks, "Sin sospechosos": [p for p in all_picks if not p.get("sospechoso")]}
    for market in sorted({p["market"] for p in all_picks}):
        groups[market] = [p for p in all_picks if p["market"] == market]
    for name, picks in groups.items():
        if not picks:
            continue
        s = summarize(picks)
        rows.append(f"<tr><td class='left'>{escape(name)}</td><td>{s['n']}</td><td>{s['wins']}/{s['losses']}</td><td>{s['profit']:+.2f}u</td><td>{s['roi_pct']:+.1f}%</td></tr>")
    table = _table(["Picks", "n", "G/P", "Profit", "ROI"], rows) if rows else "<p class='unavailable'>Sin picks liquidados.</p>"
    voletas = ""
    final = (history or {}).get("acumulado_final")
    if final:
        roi = "sin ROI: faltan cuotas reales" if final["roi"] is None else f"ROI {final['roi'] * 100:+.1f}%, solo con las voletas que tienen cuota real (stake {final['stake']:.0f}u)"
        voletas = f"<p>Voletas: {final['ganadas']}/{final['voletas']} ganadas en {final['fechas']} fechas; {escape(roi)}.</p>"
    return f"<section><h2>Acumulado</h2>{table}{voletas}</section>"


def build_html(date: str, settlement: dict | None, liquidation: dict | None, discards: list[dict], league_matches: list[dict],
               uefa_matches: list[dict], results: dict, all_picks: list[dict], history: dict | None) -> str:
    league_rows = [match_row(m, results.get(m["fixture_id"])) for m in league_matches]
    uefa_rows = [match_row(m, results.get(m["fixture_id"])) for m in uefa_matches]
    names = {m["fixture_id"]: f"{m['home_name']} vs {m['away_name']}" for m in league_matches + uefa_matches}
    n_matches = len(league_rows) + len(uefa_rows)
    n_done = sum(x["result"] is not None for x in league_rows + uefa_rows)

    stats = [_stat("Partidos con resultado", f"{n_done}/{n_matches}")]
    if settlement:
        stats.append(_stat("Picks G/P", f"{settlement['n_wins']}/{settlement['n_settled'] - settlement['n_wins']}"))
        stats.append(_stat("Profit picks", f"{settlement['total_profit']:+.2f}u"))
    final = (liquidation or {}).get("final")
    if final:
        stats.append(_stat("Voletas ganadas", f"{final['resumen']['ganadas']}/{final['resumen']['liquidadas']}"))
        if final["resumen"]["stake"]:
            stats.append(_stat("Profit voletas", f"{final['resumen']['profit']:+.2f}u"))

    pending_voletas = final["resumen"]["pendientes"] if final else 0
    pending_picks = len(settlement.get("pending_fixtures") or []) if settlement else 0
    partial = ""
    if n_done < n_matches or pending_voletas or pending_picks:
        partial = (f"<div class='note warn'><b>Resumen parcial.</b> {n_matches - n_done} partidos sin resultado final, "
                   f"{pending_picks} partidos con picks pendientes y {pending_voletas} voletas pendientes. Vuelve a liquidar cuando terminen. "
                   "Un partido suspendido o postergado seguira aqui hasta que se juegue.</div>")

    # Cada competicion por separado: sus promedios no se mezclan.
    model = model_section("Ligas", league_rows) + "".join(
        model_section(title, [x for x in uefa_rows if x["match"]["league_id"] == league_id])
        for league_id, (_, title) in UEFA_SECTIONS.items()
    )
    return f"""<!DOCTYPE html>
<html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Resumen {escape(date)}</title><style>{CSS}{EXTRA_CSS}</style></head><body><main>
<header class="top"><h1>Resumen del {escape(date)}</h1><p>Generado {datetime.now().strftime('%Y-%m-%d %H:%M')} &middot; horas de Lima/Peru (UTC&minus;5) &middot; marcadores de 90 minutos</p></header>
{partial}
<div class="note">Un dia no prueba nada: la regla de oro del proyecto pide varias ventanas. Sirve para revisar, no para sacar conclusiones.</div>
<div class="summary">{''.join(stats)}</div>
{picks_section(settlement, names)}
{voletas_section(liquidation, discards, results)}
<section><h2>Modelo contra resultados</h2>{model or "<p class='unavailable'>No hay predicciones guardadas para esta fecha.</p>"}</section>
{cumulative_section(all_picks, history)}
</main></body></html>
"""


def _load(path: Path):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", required=True, help="Dia de Lima (AAAA-MM-DD)")
    args = parser.parse_args()

    settlement = _load(PICKS_LOG_DIR / f"settlement_{args.date}.json")
    liquidation = _load(PICKS_LOG_DIR / f"voletas_liquidacion_{args.date}.json")
    voletas_file = _load(PICKS_LOG_DIR / f"voletas_{args.date}.json") or {}
    discards = voletas_file.get("descartadas") or []
    league_matches = _load(PICKS_LOG_DIR / f"predictions_{args.date}.json") or []
    uefa_matches = [m for league_id in UEFA_SECTIONS for m in _load(PICKS_LOG_DIR / f"predictions_uefa_{league_id}_{args.date}.json") or []]
    history = _load(PICKS_LOG_DIR / "voletas_rendimiento.json")

    fixture_ids = {m["fixture_id"] for m in league_matches + uefa_matches}
    fixture_ids |= {d["fixture_id"] for d in discards if d.get("fixture_id")}
    for v in ((liquidation or {}).get("final") or {}).get("voletas", []):
        fixture_ids |= {p["fixture_id"] for p in v["patas"]}

    settings = load_settings()
    results = {}
    for fixture_id in sorted(fixture_ids):
        try:
            results[fixture_id] = fetch_result(settings, fixture_id)
        except httpx.HTTPError as e:
            # Solo el tipo: el mensaje de httpx trae la URL con el token.
            print(f"[fixture {fixture_id}] no se pudo consultar: {type(e).__name__}")
            results[fixture_id] = None

    html = build_html(args.date, settlement, liquidation, discards, league_matches, uefa_matches, results, load_all_settled_picks(), history)
    out_path = PICKS_LOG_DIR / f"RESUMEN_{args.date}.html"
    out_path.write_text(html, encoding="utf-8")
    print(f"Resumen guardado en {out_path}")


if __name__ == "__main__":
    main()
