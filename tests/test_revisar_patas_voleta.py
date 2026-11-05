from datetime import datetime

import pytest

from scripts.revisar_patas_voleta import longest_gap_days, review_market


def _ou(book, over, under, line="3.5", market=80):
    return [{"bookmaker_id": book, "market_id": market, "label": label, "total": line, "handicap": None, "value": value}
            for label, value in (("Over", over), ("Under", under))]


def _leg(p, mercado="goals_total", seleccion="under", linea=3.5):
    return {"mercado": mercado, "seleccion": seleccion, "linea": linea, "p_ajustada": p}


def test_modelo_muy_por_encima_del_mercado_da_alerta():
    # Caso Cardiff-West Ham: cuota 1.81 contra 75.5% ajustado.
    r = review_market(_leg(0.755), _ou(1, 1.95, 1.81) + _ou(2, 1.95, 1.81))
    assert r["alerta"] is True
    assert r["p_mercado"] == pytest.approx(0.519, abs=0.002)


def test_modelo_cerca_del_mercado_no_da_alerta():
    assert review_market(_leg(0.71), _ou(1, 3.0, 1.32) + _ou(2, 3.0, 1.32))["alerta"] is False


def test_modelo_por_debajo_del_mercado_no_da_alerta():
    assert review_market(_leg(0.50), _ou(1, 3.0, 1.32) + _ou(2, 3.0, 1.32))["alerta"] is False


def test_sin_cotizacion_no_pasa_por_buena():
    r = review_market(_leg(0.755), [])
    assert r["alerta"] is None and r["p_mercado"] is None


def test_doble_oportunidad_se_compara_con_el_1x2():
    rows = [{"bookmaker_id": b, "market_id": 1, "label": label, "total": None, "handicap": None, "value": v}
            for b in (1, 2) for label, v in (("Home", 2.0), ("Draw", 4.0), ("Away", 4.0))]
    r = review_market(_leg(0.90, "dc", "1X", None), rows)
    assert r["p_mercado"] == pytest.approx(0.75)
    assert r["alerta"] is True


def test_hueco_de_datos_se_mide_hasta_el_partido():
    kickoff = datetime(2026, 11, 4, 19)
    fechas = [datetime(2026, 8, 20), datetime(2026, 9, 19), datetime(2026, 10, 24), datetime(2026, 10, 31)]
    assert longest_gap_days(fechas, kickoff) == 35
    assert longest_gap_days([], kickoff) == 90
