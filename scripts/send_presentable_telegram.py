"""Envia un resumen presentable (con nombre de equipos, hora, liga, banderas
e iconos por mercado) de los picks bien filtrados del dia a Telegram --
reemplaza/complementa el envio automatico ya disparado por
generate_picks_per_league.py, que solo muestra mercado/linea/lado sin
contexto del partido.

Uso:
    python scripts/send_presentable_telegram.py --date 2026-10-28 [--dry-run]
"""

import argparse
import json
from datetime import datetime, timedelta
from pathlib import Path

import duckdb

from scripts.telegram_notify import advertencias_footer, advertencias_texto, send_message

REPO_ROOT = Path(__file__).resolve().parents[1]
PICKS_LOG_DIR = REPO_ROOT / "picks_log"
DB_PATH = REPO_ROOT / "data" / "football.duckdb"

LIMA_OFFSET = timedelta(hours=-5)  # Lima/Peru es UTC-5 todo el ano, sin horario de verano


def to_lima(starting_at_utc: str) -> str:
    dt = datetime.strptime(starting_at_utc, "%Y-%m-%d %H:%M:%S") + LIMA_OFFSET
    return dt.strftime("%H:%M")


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

LEAGUE_FLAGS = {
    564: "🇪🇸", 82: "🇩🇪", 8: "🏴󠁧󠁢󠁥󠁮󠁧󠁿", 384: "🇮🇹",
    636: "🇦🇷", 648: "🇧🇷", 72: "🇳🇱",
    301: "🇫🇷", 462: "🇵🇹", 968: "🇯🇵", 743: "🇲🇽",
    9: "🏴󠁧󠁢󠁥󠁮󠁧󠁿", 779: "🇺🇸", 567: "🇪🇸", 600: "🇹🇷",
    672: "🇨🇴", 989: "🇨🇳", 208: "🇧🇪",
    770: "🇺🇾", 444: "🇳🇴", 1034: "🇰🇷",
    271: "🇩🇰", 944: "🇸🇦",
    292: "🇫🇮", 663: "🇨🇱", 651: "🇧🇷",
    764: "🇵🇪", 573: "🇸🇪", 345: "🇮🇸",
}

MARKET_ICON = {
    "Corners Over/Under": "🚩",
    "Cards Over/Under": "🟨",
    "1X2 (goles)": "⚽",
}


def load_fixture_info(fixture_ids: list[int]) -> dict[int, dict]:
    """Liga, hora y nombres de equipos desde `fixtures`/`teams` -- antes se
    leian de predictions_<fecha>.json, que obligaba a correr
    generate_full_predictions.py (~1 min por partido, recalcula todo el
    historico de la liga) solo para tener los nombres."""
    conn = duckdb.connect(str(DB_PATH), read_only=True)
    placeholders = ",".join("?" * len(fixture_ids))
    rows = conn.execute(
        f"""
        SELECT f.fixture_id, f.league_id, f.starting_at, th.name, ta.name
        FROM fixtures f
        LEFT JOIN teams th ON th.team_id = f.home_team_id
        LEFT JOIN teams ta ON ta.team_id = f.away_team_id
        WHERE f.fixture_id IN ({placeholders})
        """,
        fixture_ids,
    ).fetchall()
    conn.close()
    return {
        r[0]: {"league_id": r[1], "starting_at": r[2].strftime("%Y-%m-%d %H:%M:%S"), "home_name": r[3], "away_name": r[4]}
        for r in rows
    }


def ev_tier(ev: float) -> str:
    if ev >= 0.15:
        return "🔥"
    if ev >= 0.05:
        return "✅"
    return "▫️"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", required=True)
    parser.add_argument("--dry-run", action="store_true", help="Imprime el mensaje sin enviarlo")
    parser.add_argument(
        "--update", action="store_true",
        help="Anuncia solo la ultima actualizacion (generate_picks_per_league.py --fixture-ids): "
             "picks vigentes de esos partidos + los anulados.",
    )
    args = parser.parse_args()

    picks_data = json.loads((PICKS_LOG_DIR / f"picks_{args.date}.json").read_text(encoding="utf-8"))
    anulados: list[dict] = []
    if args.update:
        if not picks_data.get("actualizaciones"):
            print("No hay actualizaciones registradas en el log -- no se envia nada.")
            return
        ultima = picks_data["actualizaciones"][-1]
        update_ids = set(ultima["fixture_ids"])
        picks_data["picks"] = [p for p in picks_data["picks"] if p["fixture_id"] in update_ids]
        anulados = ultima["anulados"]
    fixture_info = load_fixture_info(sorted({p["fixture_id"] for p in picks_data["picks"] + anulados} or {-1}))

    # Partidos ya empezados al momento de enviar: el pick ya no se puede
    # tomar pre-partido, no se anuncia (sigue en picks_<fecha>.json y se
    # liquida igual).
    now_utc = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")
    started = {fid for fid, fx in fixture_info.items() if fx["starting_at"] <= now_utc}
    if started:
        print(f"Se omiten {len(started)} partido(s) ya empezados: {sorted(started)}")

    filtered = [p for p in picks_data["picks"] if not p.get("sospechoso") and p["fixture_id"] not in started]
    anulados = [p for p in anulados if not p.get("sospechoso") and p["fixture_id"] not in started]
    if not filtered and not anulados:
        print("No hay picks bien filtrados hoy -- no se envia nada.")
        return

    by_fixture: dict[int, list[dict]] = {}
    for p in filtered:
        by_fixture.setdefault(p["fixture_id"], []).append(p)
    anulados_by_fixture: dict[int, list[dict]] = {}
    for p in anulados:
        anulados_by_fixture.setdefault(p["fixture_id"], []).append(p)
        by_fixture.setdefault(p["fixture_id"], [])

    by_league: dict[int, list[int]] = {}
    for fid in by_fixture:
        lid = fixture_info.get(fid, {}).get("league_id")
        by_league.setdefault(lid, []).append(fid)

    # Ordenar ligas por hora del primer partido con pick, y partidos dentro de cada liga por hora.
    def league_sort_key(lid):
        fids = by_league[lid]
        return min(fixture_info.get(fid, {}).get("starting_at", "") for fid in fids)

    leagues_sorted = sorted(by_league.keys(), key=league_sort_key)
    n_fixtures = len(by_fixture)

    date_fmt = datetime.strptime(args.date, "%Y-%m-%d").strftime("%d/%m/%Y")
    titulo = f"🔄 <b>ACTUALIZACIÓN PICKS DEL {date_fmt}</b>" if args.update else f"🔮 <b>PICKS DEL {date_fmt}</b>"
    resumen = f"🕐 Hora Lima/Perú (UTC-5) · {len(filtered)} picks en {n_fixtures} partidos"
    if args.update:
        resumen += f" · {len(anulados)} anulado(s)"
    lines = [
        titulo,
        resumen,
        "━━━━━━━━━━━━━━━━━━",
    ]

    for lid in leagues_sorted:
        flag = LEAGUE_FLAGS.get(lid, "🏳️")
        league_name = LEAGUE_NAMES.get(lid, str(lid))
        lines.append("")
        lines.append(f"{flag} <b>{league_name.upper()}</b>")

        fids_sorted = sorted(by_league[lid], key=lambda fid: fixture_info.get(fid, {}).get("starting_at", ""))
        for fid in fids_sorted:
            fx = fixture_info.get(fid, {})
            hora = to_lima(fx["starting_at"]) if fx.get("starting_at") else "?"
            lines.append(f"🕐 {hora}  <b>{fx.get('home_name','?')} vs {fx.get('away_name','?')}</b>")
            for p in sorted(by_fixture[fid], key=lambda x: -x["ev"]):
                linea = "" if p["linea"] is None else f" {p['linea']:g}"
                icon = MARKET_ICON.get(p["market"], "📊")
                market_short = p["market"].replace(" Over/Under", "")
                aviso = f" ⚠️ <i>{advertencias_texto(p)}</i>" if p.get("advertencias") else ""
                lines.append(
                    f"   {ev_tier(p['ev'])} {icon} {market_short}{linea} <b>{p['seleccion'].split(' ')[0]}</b> "
                    f"· cuota <code>{p['cuota']:.2f}</code> · EV <b>+{p['ev']*100:.1f}%</b> ({p['n_bookmakers']} casas){aviso}"
                )
            for p in anulados_by_fixture.get(fid, []):
                linea = "" if p["linea"] is None else f" {p['linea']:g}"
                market_short = p["market"].replace(" Over/Under", "")
                lines.append(f"   ❌ <s>{market_short}{linea} {p['seleccion'].split(' ')[0]}</s> · ANULADO (ya no tiene EV&gt;0)")

    lines.append("")
    lines.append("━━━━━━━━━━━━━━━━━━")
    lines.append("🔥 EV≥15%  ✅ EV≥5%  ▫️ EV&lt;5%")
    footer = advertencias_footer(filtered)
    if footer:
        lines += [""] + footer

    text = "\n".join(lines).strip()
    if args.dry_run:
        print(text)
        return
    send_message(text)
    print(f"Mensaje presentable enviado a Telegram ({len(filtered)} picks, {n_fixtures} partidos, {len(leagues_sorted)} ligas).")


if __name__ == "__main__":
    main()
