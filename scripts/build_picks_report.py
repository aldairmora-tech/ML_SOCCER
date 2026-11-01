"""Genera un reporte HTML combinando picks_log/picks_<fecha>.json y
settlement_<fecha>.json (si existe) -- una sola pagina para ver picks,
estado (ganado/perdido/pendiente) y ROI acumulado del dia.

Uso:
    python scripts/build_picks_report.py --date 2026-10-23
"""

import argparse
import json
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
PICKS_LOG_DIR = REPO_ROOT / "picks_log"

HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8">
<title>Picks {date}</title>
<style>
  body {{ font-family: -apple-system, Segoe UI, Arial, sans-serif; background: #0f1115; color: #e6e6e6; margin: 0; padding: 24px; }}
  h1 {{ font-size: 22px; margin-bottom: 4px; }}
  .sub {{ color: #9aa0a6; margin-bottom: 20px; }}
  .warning {{ background: #2a1f0f; border: 1px solid #8a6d1f; border-radius: 8px; padding: 14px 18px; margin-bottom: 16px; font-size: 14px; line-height: 1.5; }}
  .warning b {{ color: #e8b84b; }}
  .note {{ background: #10202a; border: 1px solid #1f5a7a; border-radius: 8px; padding: 14px 18px; margin-bottom: 20px; font-size: 14px; line-height: 1.5; }}
  .note b {{ color: #5bb8e8; }}
  .summary {{ display: flex; gap: 16px; margin-bottom: 24px; flex-wrap: wrap; }}
  .card {{ background: #1a1d24; border-radius: 10px; padding: 16px 20px; min-width: 140px; }}
  .card .label {{ color: #9aa0a6; font-size: 12px; text-transform: uppercase; letter-spacing: 0.04em; }}
  .card .value {{ font-size: 26px; font-weight: 600; margin-top: 4px; }}
  .value.pos {{ color: #4caf50; }}
  .value.neg {{ color: #ef5350; }}
  .value.neutral {{ color: #e6e6e6; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
  th, td {{ padding: 8px 10px; text-align: left; border-bottom: 1px solid #262a33; }}
  th {{ color: #9aa0a6; font-weight: 500; text-transform: uppercase; font-size: 11px; letter-spacing: 0.03em; }}
  tr:hover {{ background: #1a1d24; }}
  .badge {{ padding: 2px 8px; border-radius: 12px; font-size: 11px; font-weight: 600; }}
  .badge.won {{ background: #1b3a1f; color: #4caf50; }}
  .badge.lost {{ background: #3a1b1b; color: #ef5350; }}
  .badge.pending {{ background: #2a2d35; color: #9aa0a6; }}
  .badge.susp {{ background: #3a2a0f; color: #e8b84b; margin-left: 6px; }}
  .ev-pos {{ color: #4caf50; font-weight: 600; }}
  .profit-pos {{ color: #4caf50; font-weight: 600; }}
  .profit-neg {{ color: #ef5350; font-weight: 600; }}
  footer {{ margin-top: 24px; color: #6b7280; font-size: 12px; }}
</style>
</head>
<body>
  <h1>Picks &amp; ROI -- {date}</h1>
  <div class="sub">Sistema de 28 ligas / 87 modelos (scripts/predict_per_league.py). Generado: {generated_at}</div>

  <div class="warning">
    <b>Advertencia (backtest, no de este sistema):</b> el pipeline ORIGINAL (un modelo compartido
    de 32 ligas pooled, arquitectura distinta a este) backtesteo la MISMA regla de seleccion
    (EV&gt;0 sobre cuota cruda) y midio ROI negativo en los 3 mercados: 1X2 goles -12.61%,
    corners O/U -4.91%, tarjetas O/U -2.99%/-2.49% (CI 95% bootstrap enteramente negativo).
    No es evidencia de que ESTE sistema (modelos calibrados por separado por liga) se comporte igual --
    por eso existe la columna "Resultado real" de abajo: para medirlo, no asumirlo.
  </div>

  <div class="note">
    <b>Picks marcados [SOSPECHOSO]:</b> EV&gt;50% contra un mercado liquido (&gt;=10 casas de acuerdo
    entre si). Verificado que no es un bug de lectura de cuotas (cuotas consistentes entre casas) --
    es una divergencia real modelo-vs-mercado, que historicamente es mas probable que sea el modelo
    con informacion incompleta (lesiones, bajas, contexto) que ventaja real.
  </div>

  <div class="summary">
    <div class="card"><div class="label">Picks totales</div><div class="value neutral">{n_total}</div></div>
    <div class="card"><div class="label">Liquidados</div><div class="value neutral">{n_settled}</div></div>
    <div class="card"><div class="label">Pendientes</div><div class="value neutral">{n_pending}</div></div>
    <div class="card"><div class="label">Ganados / Perdidos</div><div class="value neutral">{n_wins} / {n_losses}</div></div>
    <div class="card"><div class="label">Stake liquidado</div><div class="value neutral">{total_stake:.1f}u</div></div>
    <div class="card"><div class="label">Profit</div><div class="value {profit_class}">{total_profit:+.2f}u</div></div>
    <div class="card"><div class="label">ROI real (este sistema)</div><div class="value {profit_class}">{roi_pct:+.2f}%</div></div>
  </div>

  <table>
    <thead>
      <tr>
        <th>Fixture</th><th>Liga</th><th>Mercado</th><th>Linea</th><th>Lado</th>
        <th>P. modelo</th><th>Cuota</th><th>EV</th><th>Casas</th><th>Estado</th><th>Profit</th>
      </tr>
    </thead>
    <tbody>
      {rows}
    </tbody>
  </table>

  <footer>picks_log/picks_{date}.json &middot; picks_log/settlement_{date}.json</footer>
</body>
</html>
"""

ROW_TEMPLATE = """<tr>
  <td>{fixture_id}</td><td>{league_id}</td><td>{market}</td><td>{linea}</td><td>{seleccion}</td>
  <td>{p_modelo:.1f}%</td><td>{cuota:.2f}</td><td class="ev-pos">{ev:+.1f}%</td><td>{n_bookmakers}</td>
  <td><span class="badge {status_class}">{status_label}</span>{susp_badge}</td>
  <td class="{profit_class}">{profit_str}</td>
</tr>"""


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", required=True)
    args = parser.parse_args()

    picks_path = PICKS_LOG_DIR / f"picks_{args.date}.json"
    settlement_path = PICKS_LOG_DIR / f"settlement_{args.date}.json"
    if not picks_path.exists():
        print(f"No existe {picks_path}")
        return

    picks_data = json.loads(picks_path.read_text(encoding="utf-8"))
    settlement_data = json.loads(settlement_path.read_text(encoding="utf-8")) if settlement_path.exists() else None

    fixture_league = {f["fixture_id"]: f["league_id"] for f in picks_data["fixtures_evaluated"]}
    settled_by_key = {}
    if settlement_data:
        for p in settlement_data["settled_picks"]:
            key = (p["fixture_id"], p["market"], p["seleccion"], p["linea"])
            settled_by_key[key] = p

    rows_html = []
    for pick in sorted(picks_data["picks"], key=lambda p: -p["ev"]):
        key = (pick["fixture_id"], pick["market"], pick["seleccion"], pick["linea"])
        settled = settled_by_key.get(key)
        if settled is None:
            status_class, status_label, profit_str, profit_class = "pending", "pendiente", "-", ""
        elif settled["gano"]:
            status_class, status_label = "won", "ganado"
            profit_str, profit_class = f"{settled['profit']:+.2f}u", "profit-pos"
        else:
            status_class, status_label = "lost", "perdido"
            profit_str, profit_class = f"{settled['profit']:+.2f}u", "profit-neg"

        susp_badge = '<span class="badge susp">SOSPECHOSO</span>' if pick.get("sospechoso") else ""
        linea = "-" if pick["linea"] is None else f"{pick['linea']:g}"
        rows_html.append(ROW_TEMPLATE.format(
            fixture_id=pick["fixture_id"], league_id=fixture_league.get(pick["fixture_id"], "?"),
            market=pick["market"], linea=linea, seleccion=pick["seleccion"],
            p_modelo=pick["p_modelo"] * 100, cuota=pick["cuota"], ev=pick["ev"] * 100,
            n_bookmakers=pick["n_bookmakers"], status_class=status_class, status_label=status_label,
            susp_badge=susp_badge, profit_str=profit_str, profit_class=profit_class,
        ))

    n_total = len(picks_data["picks"])
    n_settled = settlement_data["n_settled"] if settlement_data else 0
    n_pending = n_total - n_settled
    n_wins = settlement_data["n_wins"] if settlement_data else 0
    n_losses = n_settled - n_wins
    total_stake = settlement_data["total_stake"] if settlement_data else 0.0
    total_profit = settlement_data["total_profit"] if settlement_data else 0.0
    roi_pct = settlement_data["roi_pct"] if settlement_data else 0.0
    profit_class = "pos" if total_profit > 0 else ("neg" if total_profit < 0 else "neutral")

    html = HTML_TEMPLATE.format(
        date=args.date, generated_at=picks_data.get("generated_at", "?"),
        n_total=n_total, n_settled=n_settled, n_pending=n_pending,
        n_wins=n_wins, n_losses=n_losses, total_stake=total_stake,
        total_profit=total_profit, roi_pct=roi_pct, profit_class=profit_class,
        rows="\n      ".join(rows_html),
    )

    out_path = PICKS_LOG_DIR / f"report_{args.date}.html"
    out_path.write_text(html, encoding="utf-8")
    print(f"Reporte HTML guardado en {out_path}")


if __name__ == "__main__":
    main()
