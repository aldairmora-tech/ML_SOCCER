from datetime import datetime

import pytest

from scripts.revisar_patas_voleta import longest_gap_days, review_market, tecnico_nuevo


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


def test_fetch_team_finished_ignora_partido_anterior_al_inicio_de_la_ventana(monkeypatch):
    """La API filtra por dia. Un partido del dia de inicio, antes de esa hora, no cuenta (falsa alerta del 6 nov 2026)."""
    from datetime import datetime
    from types import SimpleNamespace

    from scripts import revisar_patas_voleta as rpv

    league_id = next(iter(rpv.SYNCED_LEAGUE_IDS))
    fixtures = [
        {"id": 1, "league_id": league_id, "starting_at": "2026-08-08 17:45:00", "name": "Antes", "state": {"short_name": "FT"}},
        {"id": 2, "league_id": league_id, "starting_at": "2026-08-08 22:30:00", "name": "Dentro", "state": {"short_name": "FT"}},
    ]
    response = SimpleNamespace(raise_for_status=lambda: None, json=lambda: {"data": fixtures, "pagination": {"has_more": False}})
    monkeypatch.setattr(rpv.httpx, "get", lambda *args, **kwargs: response)

    found = rpv.fetch_team_finished(
        SimpleNamespace(base_url="https://example.test/", api_token="x"), 7, datetime(2026, 8, 8, 22, 15), datetime(2026, 11, 6, 22, 15)
    )

    assert list(found) == [2]


def test_tecnico_nuevo_cuenta_tres_partidos_con_este():
    from scripts.revisar_patas_voleta import tecnico_nuevo

    assert tecnico_nuevo([1, 1, 1], 2) is True  # debut
    assert tecnico_nuevo([2, 1, 1], 2) is True  # segundo partido
    assert tecnico_nuevo([2, 2, 1], 2) is True  # tercer partido
    assert tecnico_nuevo([2, 2, 2], 2) is False
    assert tecnico_nuevo([2, 2, 1], None) is True  # sin tecnico publicado: mira los 3 previos
    assert tecnico_nuevo([2, 2, 2], None) is False
    assert tecnico_nuevo([], 2) is False


def test_cuota_muy_alta_y_corners_final():
    from scripts.revisar_patas_voleta import corners_over_final, cuota_muy_alta

    assert cuota_muy_alta(1.70, 0.70) is True
    assert cuota_muy_alta(1.47, 0.71) is False
    assert cuota_muy_alta(None, 0.71) is False
    over = {"mercado": "corners_total", "seleccion": "over"}
    assert corners_over_final(over, {"ronda": 36, "total": 38}) is True
    assert corners_over_final(over, {"ronda": 35, "total": 38}) is False
    assert corners_over_final(over, None) is None
    assert corners_over_final({"mercado": "goals_total", "seleccion": "under"}, None) is False


def test_suplente_de_un_partido_no_hace_nuevo_al_titular():
    assert tecnico_nuevo([1, 9, 1, 1, 1], 1) is False


def test_tecnico_que_llega_es_nuevo():
    assert tecnico_nuevo([2, 9, 9, 9, 9], 2) is True
    assert tecnico_nuevo([9, 9, 9, 9], 2) is True


def test_mismo_tecnico_no_es_nuevo():
    assert tecnico_nuevo([1, 1, 1, 1], 1) is False
