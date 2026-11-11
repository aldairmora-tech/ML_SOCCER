"""Guarda capturas fechadas de las cuotas pre-partido, para tener historial.

La tabla `odds` no sirve para esto: `ingest_live_odds` borra las cuotas del
partido antes de insertar, asi que solo queda la ultima foto. Sin capturas no se
puede saber si un pick le gano a la cuota de cierre ni medir el movimiento de
linea, y lo que no se captura hoy no se recupera despues.

Solo lee la API y escribe parquet en data/raw/odds_history/, sin tocar
football.duckdb, para no chocar con la corrida diaria. Cada archivo es una captura
de un partido. Esos datos no estan en git ni se pueden regenerar.

Cuanto mas cerca del inicio, mas seguido se captura (ver INTERVALOS). La ultima
captura antes del inicio hace de cuota de cierre: con el ciclo de 15 min queda a
menos de 15 min del partido si el proceso esta corriendo.

Los errores de httpx traen la URL con el token: aqui nunca se imprimen.

Uso:
    python -m scripts.capturar_cuotas             # una pasada
    python -m scripts.capturar_cuotas --loop      # una pasada cada 15 min
    python -m scripts.capturar_cuotas --resumen   # que hay guardado

Tarea de Windows "EXPERIMENTO_ALDAIR captura cuotas" (cada 15 min, una pasada):
corre con pythonw, sin ventana, y escribe en logs/captura_cuotas.log con --log.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx
import pyarrow as pa
import pyarrow.parquet as pq

from ingest.config import load_settings
from scripts.fixture_calendar import fetch_calendar

REPO_ROOT = Path(__file__).resolve().parents[1]
HISTORY_DIR = REPO_ROOT / "data" / "raw" / "odds_history"
STATE_PATH = HISTORY_DIR / "estado.json"
LOCK_PATH = HISTORY_DIR / ".capturando.lock"
LOCK_STALE_MIN = 30

# 1X2, BTTS, corners, goles y tarjetas: los mercados que usa el proyecto.
MARKET_IDS = frozenset({1, 14, 67, 80, 255})
UEFA_LEAGUE_IDS = (2, 5, 2286)
DIAS_ADELANTE = 7
CICLO_MIN = 15
PAUSA_ENTRE_PARTIDOS_S = 0.25

# (hasta cuantos minutos antes del inicio, cada cuantos minutos se captura)
INTERVALOS = (
    (60, 10),         # ultima hora: en cada ciclo de 15 min
    (6 * 60, 60),
    (24 * 60, 3 * 60),
    (48 * 60, 6 * 60),
    (DIAS_ADELANTE * 24 * 60, 24 * 60),
)

ESQUEMA = pa.schema([
    ("captured_at_utc", pa.timestamp("s")),
    ("fixture_id", pa.int64()),
    ("league_id", pa.int64()),
    ("starting_at", pa.timestamp("s")),
    ("minutos_antes", pa.float64()),
    ("odd_id", pa.int64()),
    ("bookmaker_id", pa.int64()),
    ("market_id", pa.int64()),
    ("label", pa.string()),
    ("total", pa.string()),
    ("handicap", pa.string()),
    ("value", pa.float64()),
    ("stopped", pa.bool_()),
    ("latest_bookmaker_update", pa.string()),
])


def parse_utc(texto: str) -> datetime:
    return datetime.strptime(texto[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)


def intervalo_min(minutos_antes: float) -> int | None:
    """Cada cuanto capturar a esa distancia del inicio. None: no capturar."""
    if minutos_antes <= 0:
        return None  # ya empezo: esas cuotas no son pre-partido
    for hasta, cada in INTERVALOS:
        if minutos_antes <= hasta:
            return cada
    return None


def debe_capturar(minutos_antes: float, ultima: datetime | None, ahora: datetime) -> bool:
    cada = intervalo_min(minutos_antes)
    if cada is None:
        return False
    return ultima is None or (ahora - ultima) >= timedelta(minutes=cada)


def filas_de_captura(rows: list[dict], fx: dict, ahora: datetime) -> list[dict]:
    """Solo mercados del proyecto, y nunca una cuota sin precio."""
    kickoff = parse_utc(fx["starting_at"])
    minutos = round((kickoff - ahora).total_seconds() / 60, 1)
    salida = []
    for row in rows:
        if row.get("market_id") not in MARKET_IDS or row.get("value") in (None, ""):
            continue
        salida.append({
            "captured_at_utc": ahora.replace(tzinfo=None, microsecond=0),
            "fixture_id": fx["id"],
            "league_id": fx.get("league_id"),
            "starting_at": kickoff.replace(tzinfo=None),
            "minutos_antes": minutos,
            "odd_id": row.get("id"),
            "bookmaker_id": row.get("bookmaker_id"),
            "market_id": row["market_id"],
            "label": row.get("label"),
            "total": None if row.get("total") is None else str(row["total"]),
            "handicap": None if row.get("handicap") is None else str(row["handicap"]),
            "value": float(row["value"]),
            "stopped": row.get("stopped"),
            "latest_bookmaker_update": row.get("latest_bookmaker_update"),
        })
    return salida


def guardar(filas: list[dict], fixture_id: int, ahora: datetime, base: Path = HISTORY_DIR) -> Path:
    """Escribe a un temporal y renombra: un corte nunca deja un parquet a medias."""
    carpeta = base / f"fecha={ahora:%Y-%m-%d}"
    carpeta.mkdir(parents=True, exist_ok=True)
    destino = carpeta / f"{fixture_id}_{ahora:%Y%m%dT%H%M%S}.parquet"
    temporal = destino.with_suffix(".tmp")
    pq.write_table(pa.Table.from_pylist(filas, schema=ESQUEMA), temporal, compression="zstd")
    os.replace(temporal, destino)
    return destino


def cargar_estado(path: Path = STATE_PATH) -> dict[str, str]:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def guardar_estado(estado: dict[str, str], ahora: datetime, path: Path = STATE_PATH) -> None:
    """Olvida partidos de hace mas de 3 dias, para que el archivo no crezca sin fin."""
    limite = ahora - timedelta(days=3)
    vivos = {k: v for k, v in estado.items() if parse_utc(v) >= limite}
    temporal = path.with_suffix(".tmp")
    temporal.write_text(json.dumps(vivos), encoding="utf-8")
    os.replace(temporal, path)


def tomar_lock(ahora: datetime, path: Path = LOCK_PATH) -> bool:
    """Evita dos pasadas a la vez. Un lock viejo es de un proceso que murio."""
    if path.exists():
        edad = ahora.timestamp() - path.stat().st_mtime
        if edad < LOCK_STALE_MIN * 60:
            return False
        path.unlink(missing_ok=True)
    try:
        with path.open("x", encoding="utf-8") as f:
            f.write(str(os.getpid()))
    except FileExistsError:
        return False
    return True


def ligas_por_defecto() -> list[int]:
    from scripts.predict_per_league import LEAGUE_REGISTRY
    return sorted({*LEAGUE_REGISTRY, *UEFA_LEAGUE_IDS})


def pedir_cuotas(settings, fixture_id: int) -> list[dict]:
    r = httpx.get(settings.base_url + f"football/odds/pre-match/fixtures/{fixture_id}",
                  params={"api_token": settings.api_token}, timeout=60)
    r.raise_for_status()
    return r.json().get("data") or []


def una_pasada(settings, ligas: list[int]) -> dict:
    ahora = datetime.now(timezone.utc)
    HISTORY_DIR.mkdir(parents=True, exist_ok=True)
    if not tomar_lock(ahora):
        return {"omitida": "otra pasada en curso"}
    res = {"partidos": 0, "capturados": 0, "sin_cuotas": 0, "filas": 0, "errores": 0}
    try:
        estado = cargar_estado()
        hoy = ahora.date()
        calendario = fetch_calendar(settings, hoy, date.fromordinal(hoy.toordinal() + DIAS_ADELANTE), ligas, include="state")
        for fx in calendario:
            if (fx.get("state") or {}).get("short_name") != "NS":
                continue
            res["partidos"] += 1
            # Una pasada larga dura minutos: la hora se toma partido a partido.
            ahora = datetime.now(timezone.utc)
            minutos = (parse_utc(fx["starting_at"]) - ahora).total_seconds() / 60
            previa = estado.get(str(fx["id"]))
            if not debe_capturar(minutos, parse_utc(previa) if previa else None, ahora):
                continue
            try:
                cuotas = pedir_cuotas(settings, fx["id"])
                ahora = datetime.now(timezone.utc)  # despues de la respuesta: nunca antes de los datos
                filas = filas_de_captura(cuotas, fx, ahora)
            except httpx.HTTPError as exc:
                res["errores"] += 1
                codigo = getattr(getattr(exc, "response", None), "status_code", type(exc).__name__)
                print(f"fixture {fx['id']}: error {codigo}", flush=True)
                if codigo == 429:
                    break
                continue
            if filas:
                guardar(filas, fx["id"], ahora)
                res["capturados"] += 1
                res["filas"] += len(filas)
            else:
                res["sin_cuotas"] += 1
            estado[str(fx["id"])] = f"{ahora:%Y-%m-%d %H:%M:%S}"
            time.sleep(PAUSA_ENTRE_PARTIDOS_S)
        guardar_estado(estado, ahora)
    finally:
        LOCK_PATH.unlink(missing_ok=True)
    return res


def resumen(base: Path = HISTORY_DIR) -> dict:
    """Cuanto hay guardado y cuantos partidos ya jugados tienen cuota cerca del cierre."""
    import duckdb

    archivos = list(base.glob("fecha=*/*.parquet"))
    if not archivos:
        return {"capturas": 0}
    patron = (base / "fecha=*" / "*.parquet").as_posix()
    con = duckdb.connect()
    capturas, partidos, filas, primera, ultima = con.execute(
        f"SELECT count(DISTINCT (fixture_id, captured_at_utc)), count(DISTINCT fixture_id), count(*), "
        f"min(captured_at_utc), max(captured_at_utc) FROM read_parquet('{patron}')").fetchone()
    con_cierre = con.execute(
        f"SELECT count(*) FILTER (WHERE m <= 30), count(*) FROM ("
        f"SELECT fixture_id, min(minutos_antes) m FROM read_parquet('{patron}') "
        f"WHERE starting_at < now()::TIMESTAMP GROUP BY 1)").fetchone()
    return {
        "capturas": capturas, "partidos": partidos, "filas": filas,
        "primera": str(primera), "ultima": str(ultima),
        "ya_empezados_con_cuota_a_30min_o_menos": con_cierre[0], "ya_empezados": con_cierre[1],
        "megas": round(sum(a.stat().st_size for a in archivos) / 1e6, 1),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--loop", action="store_true", help=f"repite cada {CICLO_MIN} min")
    parser.add_argument("--resumen", action="store_true")
    parser.add_argument("--leagues", type=int, nargs="*")
    parser.add_argument("--log", type=Path, help="anexa la salida a este archivo (pythonw no tiene consola)")
    args = parser.parse_args()

    if args.log:
        args.log.parent.mkdir(parents=True, exist_ok=True)
        sys.stdout = sys.stderr = open(args.log, "a", encoding="utf-8", buffering=1)

    if args.resumen:
        print(json.dumps(resumen(), ensure_ascii=False, indent=1))
        return

    settings = load_settings()
    ligas = args.leagues or ligas_por_defecto()
    while True:
        inicio = time.monotonic()
        try:
            res = una_pasada(settings, ligas)
        except httpx.HTTPError as exc:
            res = {"error_calendario": getattr(getattr(exc, "response", None), "status_code", type(exc).__name__)}
        print(f"{datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC {json.dumps(res)}", flush=True)
        if not args.loop:
            return
        time.sleep(max(0, CICLO_MIN * 60 - (time.monotonic() - inicio)))


if __name__ == "__main__":
    main()
