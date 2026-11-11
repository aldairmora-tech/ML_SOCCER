"""Simulador de banco para las voletas finales: arranca con 100 soles el 2026-11-09 y apuesta 5 soles fijos por voleta.

Pedido del usuario el 2026-11-09. La apuesta fija la eligio Claude por encargo del usuario: con ROI esperado negativo
(las combinadas 2023-26 perdieron entre 5% y 8%), una apuesta chica deja aguantar rachas malas.

Regla de cada voleta, en este orden:
  1. Con cuota real registrada (registrar_voleta: cuota_total o cuota_jugada en todas las patas): se juega a esa cuota.
  2. Sin cuota real: se juega a cuota de cierre solo si cada pata cerro igual o por encima de su cuota minima, la misma
     regla que sigue el usuario en su casa. Si una pata cerro bajo la minima, la voleta queda "no jugada" (0 soles).
  3. Sin cierre en alguna pata (la API no cotiza esa linea): "sin cierre", no se juega.
Una voleta sin liquidar queda "pendiente".

Lee picks_log/voletas_liquidacion_<fecha>.json desde la fecha de inicio y escribe picks_log/simulador_voletas.json y
picks_log/simulador_voletas.html. Correr despues de cada `settle_voletas`:
    python -m scripts.simulador_voletas
"""

from __future__ import annotations

import argparse
import html
import json
import math
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
PICKS_LOG_DIR = REPO_ROOT / "picks_log"
INICIO = "2026-11-09"
BANCO_INICIAL = 100.0
APUESTA = 5.0


def evaluar_voleta(v: dict, original: dict | None = None) -> dict:
    """Decide si la voleta se jugo, a que cuota y con que resultado. `original` es la voleta de voletas_<fecha>.json,
    que guarda la cuota real si se registro."""
    patas = v["patas"]
    src = original or v
    if v.get("gano") is None:
        return {"estado": "pendiente", "cuota": None, "base": None}
    reales = [p.get("cuota_jugada") for p in src["patas"]]
    if src.get("cuota_total"):
        cuota, base = float(src["cuota_total"]), "real"
    elif reales and all(reales):
        cuota, base = math.prod(reales), "real"
    else:
        cierres = [p.get("cierre") for p in patas]
        if not all(cierres):
            return {"estado": "sin cierre", "cuota": None, "base": None}
        bajo = [p for p in patas if p["cierre"] < p["cuota_minima"]]
        if bajo:
            return {"estado": "no jugada", "cuota": round(math.prod(cierres), 3), "base": "cierre",
                    "motivo": "; ".join(f"{p['texto']} cerro {p['cierre']:.2f} bajo la minima {p['cuota_minima']:.2f}" for p in bajo)}
        cuota, base = math.prod(cierres), "cierre"
    return {"estado": "ganada" if v["gano"] else "perdida", "cuota": round(cuota, 3), "base": base}


def simular(fechas: list[tuple[str, dict, dict | None]], banco: float = BANCO_INICIAL, apuesta: float = APUESTA) -> dict:
    filas = []
    saldo = banco
    for fecha, liq, final in fechas:
        originales = {v["id"]: v for v in (final or {}).get("voletas", [])}
        for v in liq.get("final", {}).get("voletas", []):
            r = evaluar_voleta(v, originales.get(v["id"]))
            juega = r["estado"] in ("ganada", "perdida")
            stake = apuesta if juega and saldo >= apuesta else 0.0
            ganancia = 0.0
            if stake:
                ganancia = stake * (r["cuota"] - 1) if r["estado"] == "ganada" else -stake
            elif juega:
                r["estado"], r["motivo"] = "sin saldo", f"Saldo {saldo:.2f} menor que la apuesta"
            saldo += ganancia
            filas.append({"fecha": fecha, "id": v["id"], "liga": v.get("liga"), "patas": [p["texto"] + " · " + p["partido"] for p in v["patas"]],
                          "cuota_minima": v.get("cuota_minima_total"), **r, "apuesta": stake, "ganancia": round(ganancia, 2), "saldo": round(saldo, 2)})
    jugadas = [f for f in filas if f["apuesta"]]
    apostado = sum(f["apuesta"] for f in jugadas)
    ganancia = saldo - banco
    return {"inicio": INICIO, "banco_inicial": banco, "apuesta": apuesta, "saldo": round(saldo, 2), "ganancia": round(ganancia, 2),
            "apostado": apostado, "roi": round(ganancia / apostado, 4) if apostado else None,
            "jugadas": len(jugadas), "ganadas": sum(f["estado"] == "ganada" for f in jugadas),
            "no_jugadas": sum(f["estado"] in ("no jugada", "sin cierre") for f in filas),
            "pendientes": sum(f["estado"] == "pendiente" for f in filas), "filas": filas}


def cargar(inicio: str) -> list[tuple[str, dict, dict | None]]:
    out = []
    fechas = sorted({p.stem.split("_")[-1] for p in PICKS_LOG_DIR.glob("voletas_2026-*.json") if p.stem.count("_") == 1}
                    | {p.stem.split("_")[-1] for p in PICKS_LOG_DIR.glob("voletas_liquidacion_*.json")})
    for f in fechas:
        if f < inicio:
            continue
        liq_p, fin_p = PICKS_LOG_DIR / f"voletas_liquidacion_{f}.json", PICKS_LOG_DIR / f"voletas_{f}.json"
        final = json.loads(fin_p.read_text(encoding="utf-8")) if fin_p.exists() else None
        if liq_p.exists():
            liq = json.loads(liq_p.read_text(encoding="utf-8"))
        elif final:  # sin liquidar todavia: todas pendientes
            liq = {"final": {"voletas": [{**v, "gano": None} for v in final["voletas"]]}}
        else:
            continue
        out.append((f, liq, final))
    return out


ESTADO_CHIP = {"ganada": "ok", "perdida": "bad", "pendiente": "", "no jugada": "warn", "sin cierre": "warn", "sin saldo": "bad"}


def render(sim: dict) -> str:
    e = lambda s: html.escape(str(s if s is not None else ""))
    sol = lambda x: f"S/ {x:,.2f}".replace("-", "−")
    filas = ""
    for f in sim["filas"]:
        cuota = "—" if f["cuota"] is None else f"{f['cuota']:.2f} <span class='src'>{f['base'] or ''}</span>"
        gan = "—" if not f["apuesta"] else sol(f["ganancia"])
        nota = f"<div class='src'>{e(f.get('motivo'))}</div>" if f.get("motivo") else ""
        filas += (f"<tr><td>{f['fecha'][8:]}/{f['fecha'][5:7]}</td><td><strong>{e(f['liga'])}</strong>"
                  f"<div class='src'>{'<br>'.join(e(p) for p in f['patas'])}</div>{nota}</td>"
                  f"<td class='num'>{f['cuota_minima']:.2f}</td><td class='num'>{cuota}</td>"
                  f"<td><span class='chip {ESTADO_CHIP.get(f['estado'], '')}'>{e(f['estado'])}</span></td>"
                  f"<td class='num'>{sol(f['apuesta']) if f['apuesta'] else '—'}</td><td class='num'>{gan}</td><td class='num'>{sol(f['saldo'])}</td></tr>")
    roi = "—" if sim["roi"] is None else f"{sim['roi'] * 100:+.1f}%".replace("-", "−")
    tono = "ok" if sim["ganancia"] > 0 else "bad" if sim["ganancia"] < 0 else ""
    return f"""<title>Simulador de voletas</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Barlow:wght@400;500;600&family=Barlow+Semi+Condensed:wght@600;700&display=swap">
<style>
:root {{ --bg:#f6f5f2; --card:#fff; --ink:#1d1d1b; --muted:#6b6a66; --line:#e3e1dc; --mkt:#f1f0ec;
  --ok:#2e7d4f; --ok-bg:#e3f2e8; --warn:#8a6d1f; --warn-bg:#f7efd9; --bad:#a3382c; --bad-bg:#f8e4e0;
  --display:"Barlow Semi Condensed","Arial Narrow",system-ui,sans-serif; --body:"Barlow",system-ui,-apple-system,"Segoe UI",Roboto,sans-serif; }}
@media (prefers-color-scheme: dark) {{ :root:not([data-theme="light"]) {{ --bg:#151513; --card:#1f1f1c; --ink:#ecebe7; --muted:#a3a19b; --line:#33322e; --mkt:#262622;
  --ok:#7fcf9c; --ok-bg:#1e3326; --warn:#e2c06a; --warn-bg:#3a3220; --bad:#ef8f80; --bad-bg:#3d2320; color-scheme:dark; }} }}
:root[data-theme="dark"] {{ --bg:#151513; --card:#1f1f1c; --ink:#ecebe7; --muted:#a3a19b; --line:#33322e; --mkt:#262622;
  --ok:#7fcf9c; --ok-bg:#1e3326; --warn:#e2c06a; --warn-bg:#3a3220; --bad:#ef8f80; --bad-bg:#3d2320; color-scheme:dark; }}
* {{ box-sizing:border-box; }}
body {{ margin:0; background:var(--bg); color:var(--ink); font:15px/1.5 var(--body); }}
main {{ max-width:900px; margin:0 auto; padding:28px 16px 56px; display:grid; gap:18px; }}
h1, h2 {{ font-family:var(--display); margin:0; line-height:1.15; text-wrap:balance; }}
h1 {{ font-size:32px; }} h2 {{ font-size:22px; }}
.eyebrow {{ font-size:12px; text-transform:uppercase; letter-spacing:.08em; color:var(--muted); font-weight:600; }}
.top p {{ margin:4px 0 0; color:var(--muted); }}
.summary {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(140px,1fr)); gap:10px; }}
.stat {{ background:var(--card); border:1px solid var(--line); border-radius:10px; padding:10px 14px; }}
.stat .label {{ color:var(--muted); font-size:11px; text-transform:uppercase; letter-spacing:.05em; }}
.stat .value {{ font-family:var(--display); font-size:26px; font-weight:700; font-variant-numeric:tabular-nums; }}
.stat.hero .value {{ font-size:34px; }}
.value.ok {{ color:var(--ok); }} .value.bad {{ color:var(--bad); }}
.note {{ padding:12px 14px; border:1px solid var(--line); background:var(--card); border-radius:10px; font-size:13.5px; display:grid; gap:6px; }}
.note p {{ margin:0; }}
.tablewrap {{ overflow-x:auto; background:var(--card); border:1px solid var(--line); border-radius:12px; }}
table {{ width:100%; border-collapse:collapse; font-size:13px; min-width:640px; }}
th, td {{ padding:8px 10px; border-bottom:1px solid var(--line); text-align:left; vertical-align:top; }}
th {{ color:var(--muted); font-weight:500; font-size:12px; }}
tr:last-child td {{ border-bottom:none; }}
.num {{ text-align:right; font-variant-numeric:tabular-nums; white-space:nowrap; }}
.src {{ color:var(--muted); font-size:12px; }}
.chip {{ font-size:11.5px; padding:2px 8px; border-radius:999px; border:1px solid var(--line); background:var(--mkt); white-space:nowrap; }}
.chip.ok {{ color:var(--ok); background:var(--ok-bg); border-color:transparent; }}
.chip.warn {{ color:var(--warn); background:var(--warn-bg); border-color:transparent; }}
.chip.bad {{ color:var(--bad); background:var(--bad-bg); border-color:transparent; }}
</style>
<main>
  <header class="top">
    <div class="eyebrow">Simulador · voletas finales</div>
    <h1>Banco de 100 soles desde el 9 de noviembre</h1>
    <p>Apuesta fija de S/ {sim['apuesta']:.0f} por voleta. Se actualiza con cada liquidación.</p>
  </header>
  <div class="summary">
    <div class="stat hero"><div class="label">Saldo</div><div class="value {tono}">{sol(sim['saldo'])}</div></div>
    <div class="stat"><div class="label">Ganancia</div><div class="value {tono}">{sol(sim['ganancia'])}</div></div>
    <div class="stat"><div class="label">ROI</div><div class="value">{roi}</div></div>
    <div class="stat"><div class="label">Jugadas</div><div class="value">{sim['ganadas']} de {sim['jugadas']}</div></div>
    <div class="stat"><div class="label">No jugadas</div><div class="value">{sim['no_jugadas']}</div></div>
    <div class="stat"><div class="label">Pendientes</div><div class="value">{sim['pendientes']}</div></div>
  </div>
  <div class="note">
    <p><strong>Cómo se juega cada voleta.</strong> Si registras la cuota real, se usa esa. Si no, se juega a cuota de cierre solo si cada pata cerró en su mínima o por encima, la misma regla que sigues en tu casa. Si una pata cerró bajo la mínima, la voleta no se juega y no mueve el saldo.</p>
    <p><strong>No es ganancia real.</strong> Mientras no registres cuotas, el saldo mide la cuota de cierre, que tu casa puede no pagar. El ROI esperado de estas combinadas es negativo, y pocas fechas no prueban nada.</p>
  </div>
  <section style="display:grid; gap:10px"><h2>Movimientos</h2>
    <div class="tablewrap"><table><thead><tr><th>Fecha</th><th>Voleta</th><th class="num">Mínima</th><th class="num">Cuota</th><th>Estado</th><th class="num">Apuesta</th><th class="num">Ganancia</th><th class="num">Saldo</th></tr></thead>
    <tbody>{filas or '<tr><td colspan="8">Todavía no hay voletas.</td></tr>'}</tbody></table></div>
  </section>
</main>
"""


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--inicio", default=INICIO)
    args = ap.parse_args()
    sim = simular(cargar(args.inicio))
    (PICKS_LOG_DIR / "simulador_voletas.json").write_text(json.dumps(sim, ensure_ascii=False, indent=1), encoding="utf-8")
    (PICKS_LOG_DIR / "simulador_voletas.html").write_text(render(sim), encoding="utf-8")
    print(f"Saldo S/ {sim['saldo']:.2f} | ganancia {sim['ganancia']:+.2f} | jugadas {sim['jugadas']} (ganadas {sim['ganadas']}) | "
          f"no jugadas {sim['no_jugadas']} | pendientes {sim['pendientes']}")


if __name__ == "__main__":
    main()
