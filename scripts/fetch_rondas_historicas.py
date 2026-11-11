"""Baja de la API la ronda y la etapa de cada partido de las 28 ligas desde 2021-07.

La base no guarda rondas. Solo escribe picks_log/rondas_historicas.json (fixture -> etapa, grupo,
numero de ronda y total de rondas de esa etapa). No toca la base. Se puede repetir: usa lo ya bajado.

Uso:
    python -m scripts.fetch_rondas_historicas
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import duckdb
import httpx

from ingest.config import load_settings
from scripts.predict_per_league import LEAGUE_REGISTRY

REPO_ROOT = Path(__file__).resolve().parents[1]
OUT = REPO_ROOT / "picks_log" / "rondas_historicas.json"


def main() -> None:
    settings = load_settings()
    conn = duckdb.connect(str(REPO_ROOT / "data" / "football.duckdb"), read_only=True)
    ids = ",".join(map(str, sorted(LEAGUE_REGISTRY)))
    seasons = conn.execute(
        f"SELECT DISTINCT league_id, season_id FROM fixtures WHERE league_id IN ({ids}) AND starting_at >= '2021-07-01'"
    ).fetchall()
    store = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {"temporadas": {}, "fallos": {}}
    url = settings.base_url.rstrip("/") + "/football/schedules/seasons/{}"
    for league_id, season_id in sorted(seasons):
        if str(season_id) in store["temporadas"]:
            continue
        try:
            r = httpx.get(url.format(season_id), params={"api_token": settings.api_token}, timeout=120)
            r.raise_for_status()
        except httpx.HTTPError as exc:
            # El texto de httpx trae el token en la URL: se guarda solo el tipo.
            store["fallos"][str(season_id)] = type(exc).__name__
            continue
        rows = {}
        for stage in r.json().get("data") or []:
            numbers = [int(x["name"]) for x in stage.get("rounds") or [] if re.fullmatch(r"\d+", str(x["name"]))]
            total = max(numbers) if numbers else None
            for rnd in stage.get("rounds") or []:
                if not re.fullmatch(r"\d+", str(rnd["name"])):
                    continue
                for fx in rnd.get("fixtures") or []:
                    rows[str(fx["id"])] = [stage["name"], fx.get("group_id"), int(rnd["name"]), total]
        store["temporadas"][str(season_id)] = {"league_id": league_id, "fixtures": rows}
        store["fallos"].pop(str(season_id), None)
        OUT.write_text(json.dumps(store), encoding="utf-8")
    OUT.write_text(json.dumps(store), encoding="utf-8")
    print("temporadas", len(store["temporadas"]), "fallos", store["fallos"])


if __name__ == "__main__":
    main()
