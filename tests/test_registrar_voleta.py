import pytest

from scripts.registrar_voleta import registrar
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
