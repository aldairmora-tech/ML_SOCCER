from scripts.simulador_voletas import evaluar_voleta, simular


def _leg(cierre, minima, texto="t", jugada=None):
    return {"texto": texto, "partido": "A vs B", "cierre": cierre, "cuota_minima": minima, "cuota_jugada": jugada}


def _vol(gano, *legs, vid="v1", **extra):
    return {"id": vid, "liga": "L", "gano": gano, "cuota_minima_total": 2.0, "patas": list(legs), **extra}


def test_pendiente_antes_de_mirar_cierres():
    assert evaluar_voleta(_vol(None, _leg(None, 1.4)))["estado"] == "pendiente"


def test_no_se_juega_si_una_pata_cierra_bajo_la_minima():
    r = evaluar_voleta(_vol(True, _leg(1.5, 1.4), _leg(1.3, 1.35, texto="U3.5")))
    assert r["estado"] == "no jugada" and "U3.5" in r["motivo"]


def test_juega_a_cierre_y_usa_cuota_real_si_existe():
    assert evaluar_voleta(_vol(True, _leg(1.5, 1.4), _leg(1.4, 1.35))) == {"estado": "ganada", "cuota": 2.1, "base": "cierre"}
    real = _vol(False, _leg(1.2, 1.4), _leg(1.4, 1.35), cuota_total=2.3)
    assert evaluar_voleta(real, real) == {"estado": "perdida", "cuota": 2.3, "base": "real"}


def test_saldo_suma_ganancias_y_ignora_no_jugadas():
    liq = {"final": {"voletas": [_vol(True, _leg(1.5, 1.4), _leg(1.4, 1.35), vid="a"),
                                 _vol(False, _leg(1.5, 1.4), _leg(1.4, 1.35), vid="b"),
                                 _vol(True, _leg(1.2, 1.4), _leg(1.4, 1.35), vid="c")]}}
    s = simular([("2026-11-09", liq, None)])
    assert s["saldo"] == 100.5 and s["jugadas"] == 2 and s["ganadas"] == 1 and s["no_jugadas"] == 1
