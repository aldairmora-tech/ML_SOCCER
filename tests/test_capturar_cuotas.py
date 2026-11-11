from datetime import datetime, timedelta, timezone

import pyarrow.parquet as pq

from scripts.capturar_cuotas import debe_capturar, filas_de_captura, guardar, guardar_estado, cargar_estado, intervalo_min, tomar_lock

AHORA = datetime(2026, 11, 7, 12, 0, tzinfo=timezone.utc)
FX = {"id": 1, "league_id": 764, "starting_at": "2026-11-07 14:00:00"}


def _odd(market_id=80, value="1.90", **extra):
    return {"id": 9, "bookmaker_id": 2, "market_id": market_id, "label": "Over", "total": "2.5", "value": value, **extra}


def test_no_captura_despues_del_inicio_ni_fuera_de_ventana():
    assert intervalo_min(0) is None
    assert intervalo_min(-5) is None
    assert intervalo_min(8 * 24 * 60) is None


def test_captura_mas_seguido_cerca_del_inicio():
    assert intervalo_min(30) < intervalo_min(120) < intervalo_min(12 * 60) < intervalo_min(36 * 60) < intervalo_min(4 * 24 * 60)


def test_ultima_hora_captura_en_cada_ciclo_de_15_min():
    assert debe_capturar(30, AHORA - timedelta(minutes=15), AHORA)


def test_respeta_el_intervalo_y_captura_si_nunca_se_capturo():
    assert debe_capturar(36 * 60, None, AHORA)
    assert not debe_capturar(36 * 60, AHORA - timedelta(hours=2), AHORA)
    assert debe_capturar(36 * 60, AHORA - timedelta(hours=7), AHORA)


def test_filtra_mercados_y_cuotas_sin_precio():
    filas = filas_de_captura([_odd(), _odd(market_id=6), _odd(value=None)], FX, AHORA)
    assert len(filas) == 1
    assert filas[0]["market_id"] == 80
    assert filas[0]["value"] == 1.90
    assert filas[0]["minutos_antes"] == 120.0


def test_guardar_escribe_parquet_con_fecha_de_captura(tmp_path):
    destino = guardar(filas_de_captura([_odd(stopped=False)], FX, AHORA), 1, AHORA, base=tmp_path)
    assert destino.parent.name == "fecha=2026-11-07"
    tabla = pq.read_table(destino).to_pylist()
    assert tabla[0]["captured_at_utc"] == AHORA.replace(tzinfo=None)
    assert tabla[0]["total"] == "2.5"
    assert not list(tmp_path.rglob("*.tmp"))


def test_estado_olvida_partidos_viejos(tmp_path):
    path = tmp_path / "estado.json"
    guardar_estado({"1": "2026-11-07 11:00:00", "2": "2026-11-01 11:00:00"}, AHORA, path=path)
    assert cargar_estado(path) == {"1": "2026-11-07 11:00:00"}


def test_lock_impide_dos_pasadas(tmp_path):
    path = tmp_path / "lock"
    ahora = datetime.now(timezone.utc)
    assert tomar_lock(ahora, path=path)
    assert not tomar_lock(ahora, path=path)
