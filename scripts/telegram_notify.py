"""Envia notificaciones a Telegram usando TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID
(definidos en .env).

Uso como script:
    python scripts/telegram_notify.py --text "mensaje libre"
    python scripts/telegram_notify.py --date 2026-10-23   # resumen de picks del dia
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

import requests
from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[1]
PICKS_LOG_DIR = REPO_ROOT / "picks_log"
MAX_PICKS_IN_MESSAGE = 15

# Texto que se muestra por cada advertencia que generate_picks_per_league.py
# deja en pick["advertencias"] (dato pre-partido que faltaba al generar).
ADVERTENCIA_TEXTO = {
    "sin_arbitro": "árbitro sin anunciar",
}


def advertencias_texto(pick: dict) -> str:
    return ", ".join(ADVERTENCIA_TEXTO.get(a, a) for a in pick.get("advertencias", []))


def advertencias_footer(picks: list[dict]) -> list[str]:
    """Lineas de aviso para el pie del mensaje, una por tipo de advertencia
    presente en los picks del dia (vacia si no hay ninguna)."""
    lines = []
    for code, texto in ADVERTENCIA_TEXTO.items():
        n = sum(1 for p in picks if code in p.get("advertencias", []))
        if n:
            lines.append(
                f"⚠️ {n} pick(s) con {texto}: el modelo usó su valor por defecto, "
                "tomarlos con más cautela."
            )
    return lines


class MissingTelegramConfigError(RuntimeError):
    pass


def send_message(text: str, parse_mode: str = "HTML") -> dict:
    load_dotenv(dotenv_path=REPO_ROOT / ".env", override=False)
    bot_token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")
    if not bot_token or not chat_id:
        raise MissingTelegramConfigError(
            "TELEGRAM_BOT_TOKEN y/o TELEGRAM_CHAT_ID no estan definidos en .env."
        )
    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    resp = requests.post(
        url,
        json={
            "chat_id": chat_id,
            "text": text,
            "parse_mode": parse_mode,
            "disable_web_page_preview": True,
        },
        timeout=10,
    )
    resp.raise_for_status()
    data = resp.json()
    if not data.get("ok"):
        raise RuntimeError(f"Telegram API error: {data}")
    return data


def build_daily_summary(date: str) -> str:
    picks_path = PICKS_LOG_DIR / f"picks_{date}.json"
    if not picks_path.exists():
        return f"No existe picks_log/picks_{date}.json"

    picks_data = json.loads(picks_path.read_text(encoding="utf-8"))
    picks = sorted(picks_data["picks"], key=lambda p: -p["ev"])
    n_fixtures = len(picks_data.get("fixtures_evaluated", []))

    lines = [
        f"<b>Picks {date}</b> - {len(picks)} candidatos EV&gt;0 ({n_fixtures} fixtures evaluados)",
        "",
    ]
    for pick in picks[:MAX_PICKS_IN_MESSAGE]:
        linea = "" if pick["linea"] is None else f" {pick['linea']:g}"
        flag = " [SOSPECHOSO]" if pick.get("sospechoso") else ""
        if pick.get("advertencias"):
            flag += f" ⚠️ {advertencias_texto(pick)}"
        lines.append(
            f"- {pick['market']}{linea} <b>{pick['seleccion']}</b> -- EV {pick['ev'] * 100:+.1f}% "
            f"(cuota {pick['cuota']:.2f}, {pick['n_bookmakers']} casas){flag}"
        )
    if len(picks) > MAX_PICKS_IN_MESSAGE:
        lines.append(f"... y {len(picks) - MAX_PICKS_IN_MESSAGE} mas (ver picks_log/picks_{date}.json).")
    footer = advertencias_footer(picks)
    if footer:
        lines += [""] + footer
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--text", help="Mensaje libre a enviar")
    group.add_argument("--date", help="Enviar resumen de picks_log/picks_<date>.json")
    args = parser.parse_args()

    text = args.text if args.text else build_daily_summary(args.date)
    send_message(text)
    print("Mensaje enviado a Telegram.")


if __name__ == "__main__":
    main()
