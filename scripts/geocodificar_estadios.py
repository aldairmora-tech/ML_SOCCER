"""Coordenadas y altitud de las ciudades de los estadios, gratis con Open-Meteo.

La tabla `venues` solo tiene nombre y ciudad. Open-Meteo (geocoding, sin clave,
uso no comercial) da latitud, longitud y altitud por ciudad, filtrando por pais.
Es altitud de la ciudad, no del estadio, y dentro de un pais se elige la ciudad
mas poblada con ese nombre: un homonimo puede caer mal, asi que hay que revisar
la salida antes de usarla. Solo se envia el nombre de la ciudad.

Se puede reiniciar: no repite ciudades ya resueltas en data/processed/venue_geo.csv.

Uso:
    python -m scripts.geocodificar_estadios --leagues 764 672 743 648 779
"""

from __future__ import annotations

import argparse
import csv
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import duckdb
import httpx

REPO_ROOT = Path(__file__).resolve().parents[1]
DB_PATH = REPO_ROOT / "data" / "football.duckdb"
GEO_PATH = REPO_ROOT / "data" / "processed" / "venue_geo.csv"
URL = "https://geocoding-api.open-meteo.com/v1/search"
PAISES = {764: ["PE"], 672: ["CO"], 743: ["MX"], 648: ["BR"], 779: ["US", "CA"]}
COLUMNAS = ["league_id", "city", "name", "country_code", "lat", "lon", "elevation", "population"]

# Revisadas a mano sobre las ciudades con mas partidos: Open-Meteo no las encontro o
# eligio un homonimo (Vancouver -> Vancouver Island, Harrison -> Scranton). Tarma va
# por nombre de estadio porque `venues` no trae su ciudad.
MANUAL = [
    (764, "Matute", "Lima", "PE", -12.0464, -77.0428, 152),
    (764, "Estadio Municipal Unión de Tarma", "Tarma", "PE", -11.4198, -75.6899, 3050),
    (743, "San Luis de Potosi", "San Luis Potosí", "MX", 22.1565, -100.9855, 1860),
    (743, "León de los Aldamas", "León", "MX", 21.1250, -101.6859, 1815),
    (743, "D.F.", "Mexico City", "MX", 19.4326, -99.1332, 2240),
    (648, "Várzea das Moças Niterói", "Niterói", "BR", -22.8833, -43.1036, 40),
    (779, "Vancouver", "Vancouver", "CA", 49.2827, -123.1207, 5),
    (779, "Harrison", "Harrison", "US", 40.7465, -74.1563, 10),
]


def aplicar_manual(filas: list[dict]) -> list[dict]:
    """Lo manual reemplaza lo que haya para esa liga y ciudad."""
    claves = {(m[0], m[1]) for m in MANUAL}
    salida = [f for f in filas if (int(f["league_id"]), f["city"]) not in claves]
    for liga, city, name, pais, lat, lon, elev in MANUAL:
        salida.append({"league_id": liga, "city": city, "name": name, "country_code": pais,
                       "lat": lat, "lon": lon, "elevation": elev, "population": None})
    return salida


def limpiar_ciudad(city: str) -> str:
    """'Washington, D.C.' -> 'Washington'; 'Belo Horizonte, Minas Gerais' -> 'Belo Horizonte'."""
    return city.split(",")[0].strip()


def elegir(resultados: list[dict]) -> dict | None:
    """La mas poblada; sin altitud no sirve."""
    validos = [r for r in resultados if r.get("elevation") is not None and r.get("latitude") is not None]
    return max(validos, key=lambda r: r.get("population") or 0, default=None)


def buscar(city: str, paises: list[str]) -> dict | None:
    resultados: list[dict] = []
    for pais in paises:
        r = httpx.get(URL, params={"name": limpiar_ciudad(city), "count": 10, "format": "json", "countryCode": pais}, timeout=30)
        r.raise_for_status()
        resultados += r.json().get("results") or []
        time.sleep(0.25)
    return elegir(resultados)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--leagues", type=int, nargs="+", required=True)
    args = parser.parse_args()

    filas: list[dict] = []
    if GEO_PATH.exists():
        with GEO_PATH.open(encoding="utf-8", newline="") as f:
            filas = list(csv.DictReader(f))
    hechas = {(int(f["league_id"]), f["city"]) for f in filas}

    con = duckdb.connect(str(DB_PATH), read_only=True)
    GEO_PATH.parent.mkdir(parents=True, exist_ok=True)
    for liga in args.leagues:
        ciudades = [r[0] for r in con.execute(
            "SELECT DISTINCT v.city FROM fixtures f JOIN venues v USING (venue_id) "
            "WHERE f.league_id = ? AND f.starting_at >= '2017-01-01' AND v.city IS NOT NULL AND v.city <> ''", [liga]).fetchall()]
        faltan = [c for c in ciudades if (liga, c) not in hechas]
        sin = 0
        for city in faltan:
            res = buscar(city, PAISES[liga])
            sin += res is None
            filas.append({
                "league_id": liga, "city": city, "name": res and res["name"], "country_code": res and res["country_code"],
                "lat": res and res["latitude"], "lon": res and res["longitude"],
                "elevation": res and res["elevation"], "population": res and res.get("population"),
            })
        print(f"liga {liga}: {len(ciudades)} ciudades, {len(faltan)} consultadas, {sin} sin resultado", flush=True)
        with GEO_PATH.open("w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, COLUMNAS)
            w.writeheader()
            w.writerows(aplicar_manual(filas))


if __name__ == "__main__":
    main()
