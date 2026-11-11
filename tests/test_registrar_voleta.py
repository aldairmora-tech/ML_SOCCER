import pytest

import json

from scripts.registrar_voleta import marcar_no_jugada, pendientes, registrar
from scripts.settle_voletas import cuota_cierre_pata


def _data():
    return {"voletas": [{"id": "a", "stake": 1.0, "cuota_total": None, "patas": [{"x": 1}, {"x": 2}]}]}


def test_registra_cuotas_y_calcula_total():
    d = _data()
    v = registrar(d, "a", [1.6, 1.5], "1xbet", "12:40", stake=2.0)
    assert v["cuota_total"] == 2.4
    assert v["stake"] == 2.0
    assert v["patas"][1] == {"x": 2, "cuota_jugada": 1.5, "casa": "1xbet", "hora_jugada": "12:40"}


def test_total_informado_manda_sobre_el_producto():
    assert registrar(_data(), "a", [1.6, 1.5], "c", "h", total=2.3)["cuota_total"] == 2.3


@pytest.mark.parametrize("cuotas", [[1.6], [1.0, 1.5]])
def test_rechaza_cuotas_invalidas(cuotas):
    with pytest.raises(ValueError):
        registrar(_data(), "a", cuotas, "c", "h")


def test_rechaza_voleta_inexistente():
    with pytest.raises(ValueError):
        registrar(_data(), "b", [1.6, 1.5], "c", "h")


def _odds(book, value, label="Under"):
    return {"bookmaker_id": book, "market_id": 80, "label": label, "total": "3.5", "handicap": None, "value": str(value), "stopped": False}


def test_cierre_toma_la_mediana_y_compara_con_la_jugada():
    leg = {"mercado": "goals_total", "seleccion": "under", "linea": 3.5, "cuota_jugada": 1.6}
    c = cuota_cierre_pata(leg, [_odds(1, 1.4), _odds(2, 1.5), _odds(3, 1.45)])
    assert c["cierre"] == 1.45
    assert c["clv"] == pytest.approx(1.6 / 1.45 - 1, abs=1e-3)


def test_cierre_sin_cuota_jugada_no_da_clv():
    c = cuota_cierre_pata({"mercado": "goals_total", "seleccion": "under", "linea": 3.5}, [_odds(1, 1.4), _odds(2, 1.5)])
    assert c["cierre"] == 1.45
    assert c["clv"] is None


def test_cierre_sin_cotizacion():
    assert cuota_cierre_pata({"mercado": "goals_total", "seleccion": "under", "linea": 2.5}, [_odds(1, 1.4), _odds(2, 1.5)]) == {"cierre": None, "clv": None}


def test_basta_la_cuota_total_y_guarda_hora_de_registro():
    v = registrar(_data(), "a", None, "1xbet", total=2.05, ahora="21:10")
    assert v["cuota_total"] == 2.05
    assert (v["jugada"], v["casa"], v["hora_jugada"], v["hora_es_registro"]) == (True, "1xbet", "21:10", True)
    assert v["patas"][0]["cuota_jugada"] is None


def test_hora_informada_no_se_marca_como_registro():
    assert registrar(_data(), "a", None, "c", hora="12:40", total=2.0)["hora_es_registro"] is False


@pytest.mark.parametrize("kw", [{"cuotas": None}, {"cuotas": None, "total": 0.9}, {"cuotas": [1.5, 1.5], "casa": ""}])
def test_rechaza_registro_incompleto(kw):
    args = {"cuotas": None, "casa": "c", "total": None} | kw
    with pytest.raises(ValueError):
        registrar(_data(), "a", args["cuotas"], args["casa"], total=args["total"])


def test_no_jugo_borra_cuotas_y_queda_marcada():
    d = _data()
    registrar(d, "a", [1.6, 1.5], "c", "h")
    v = marcar_no_jugada(d, "a")
    assert v["jugada"] is False and v["cuota_total"] is None
    assert v["patas"][0]["cuota_jugada"] is None


def test_pendientes_lista_solo_las_finales_sin_registro(tmp_path):
    escribir = lambda nombre, voletas: (tmp_path / nombre).write_text(json.dumps({"voletas": voletas}), encoding="utf-8")
    escribir("voletas_2026-11-08.json", [{"id": "r", "cuota_total": 2.0, "jugada": True}, {"id": "n", "jugada": False}, {"id": "p", "liga": "L"}])
    escribir("voletas_2026-11-07.json", [{"id": "vieja"}])
    escribir("voletas_candidatos_2026-11-08.json", [{"id": "control"}])
    assert pendientes(tmp_path, "2026-11-08") == [("2026-11-08", "p", "L")]
    assert len(pendientes(tmp_path)) == 2
