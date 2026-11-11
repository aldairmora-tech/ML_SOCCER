import pytest

from scripts.settle_voletas import (acumular_a_cierre, acumular_cambios, faltantes_registro, faltas_criterio, medir_cambios,
                                    rendimiento_a_cierre, resumir_cambios, roi_por_pata)


def _f(nombre, impacto):
    return {"factor": nombre, "impacto": impacto, "evidencia": "e", "fuente": "s"}


def test_criterio_rechaza_peso_en_bajas_rotacion_y_motivacion():
    final = {"voletas": [{"patas": [_leg(1, factores=[_f("Bajas", 2)]), _leg(2, factores=[_f("Rotación", 1)]),
                                    _leg(3, factores=[_f("Motivación", -1)]), _leg(4, factores=[_f("Bajas y momento", 1)])]}]}
    faltan = " ".join(faltas_criterio(_cand(_leg(1), _leg(2), _leg(3), _leg(4)), final))
    assert all(f"P{i}" in faltan for i in (1, 2, 3, 4))


def test_criterio_acepta_contexto_en_cero_y_factores_con_peso():
    final = {"voletas": [{"patas": [_leg(1, factores=[_f("Bajas", 0), _f("Momento", 1), _f("Estilo", -1), _f("Calidad", 1)])]}]}
    assert faltas_criterio(_cand(_leg(1)), final) == []


def test_criterio_no_confunde_palabras_parecidas():
    final = {"voletas": [{"patas": [_leg(1, factores=[_f("Llaneros visitante poco goleador", 1), _f("Bajas Orgryte", 1)])]}]}
    faltan = faltas_criterio(_cand(_leg(1)), final)
    assert len(faltan) == 1 and "Bajas Orgryte" in faltan[0]


def _leg(fid, sel="under", **extra):
    return {"fixture_id": fid, "mercado": "goals_total", "seleccion": sel, "linea": 2.5, "partido": f"P{fid}", "texto": f"t{fid}", **extra}


def _cand(*legs):
    patas = {str(i): l for i, l in enumerate(legs)}
    return {"patas": patas, "voletas_preliminares": [{"patas": list(patas)}]}


def _res(home, away):
    return {"home_goals": home, "away_goals": away, "corners_home": 0, "corners_away": 0, "cards_home": 0, "cards_away": 0}


def test_cierre_usa_producto_y_separa_voletas_sin_cierre():
    a, b, c = _leg(1, cierre=1.5), _leg(2, cierre=2.0), _leg(3)
    settled = [{"gano": True, "patas": [a, b]}, {"gano": False, "patas": [a, b]}, {"gano": True, "patas": [a, c]}, {"gano": None, "patas": [a, b]}]
    assert rendimiento_a_cierre(settled, lambda p: p) == {"voletas": 2, "ganadas": 1, "sin_cierre": 1, "profit": 1.0, "roi": 0.5}


def test_verificar_pide_control_si_no_existe():
    assert "Falta voletas_candidatos" in faltantes_registro(None, {"voletas": []})[0]


def test_verificar_marca_cada_cambio_sin_motivo():
    final = {"voletas": [{"patas": [_leg(2)]}], "descartadas": [_leg(3, categoria="inventada")]}
    faltan = " ".join(faltantes_registro(_cand(_leg(1)), final))
    assert "P1" in faltan and "P2" in faltan and "P3" in faltan


def test_verificar_acepta_registro_completo():
    final = {"voletas": [{"patas": [_leg(1), _leg(2, categoria_cambio="bajas")]}], "descartadas": [_leg(3, categoria="mercado")]}
    assert faltantes_registro(_cand(_leg(1), _leg(3)), final) == []


def test_aporte_resta_lo_que_daban_las_quitadas():
    final = {"voletas": [{"patas": [_leg(1), _leg(2, categoria_cambio="bajas", cierre=2.0)]}],
             "descartadas": [_leg(3, categoria="bajas", cierre=1.5), _leg(4, categoria="bajas", cierre=1.8)]}
    results = {2: _res(1, 0), 3: _res(1, 0), 4: _res(3, 1)}
    filas = medir_cambios(_cand(_leg(1), _leg(3)), final, results)
    assert resumir_cambios(filas)["bajas"] == {"quitadas": 2, "quitadas_acertaron": 1, "quitadas_con_cierre": 2, "profit_quitadas": -0.5,
                                               "agregadas": 1, "agregadas_acertaron": 1, "agregadas_con_cierre": 1, "profit_agregadas": 1.0,
                                               "quitadas_vs_base": 0, "agregadas_vs_base": 0, "aporte": 0.0, "aporte_vs_cero": 1.5}


def test_aporte_compara_contra_la_base_del_dia():
    # quitadas -1 y +0.5 contra jugadas a -0.10 por pata: (-0.1 - -1) + (-0.1 - 0.5) = 0.3
    # agregada +1.0 contra modelo a -0.05 por pata: 1.05
    filas = [{"accion": "quitada", "categoria": "c", "acierto": False, "profit_a_cierre": -1.0},
             {"accion": "quitada", "categoria": "c", "acierto": True, "profit_a_cierre": 0.5},
             {"accion": "agregada", "categoria": "c", "acierto": True, "profit_a_cierre": 1.0}]
    cat = resumir_cambios(filas, base_quitadas=-0.10, base_agregadas=-0.05)["c"]
    assert cat["aporte"] == pytest.approx(1.35)
    assert cat["aporte_vs_cero"] == pytest.approx(1.5)
    assert (cat["quitadas_vs_base"], cat["agregadas_vs_base"]) == (2, 1)


def test_quitar_patas_iguales_a_las_jugadas_no_aporta():
    # Antes, descartar patas que pierden el margen como todas daba aporte positivo. Contra la base da 0.
    filas = [{"accion": "quitada", "categoria": "c", "acierto": a, "profit_a_cierre": p} for a, p in ((True, 0.4), (False, -1.0))]
    cat = resumir_cambios(filas, base_quitadas=-0.3)["c"]
    assert cat["aporte"] == pytest.approx(0.0)
    assert cat["aporte_vs_cero"] == pytest.approx(0.6)


def test_roi_por_pata_ignora_patas_sin_resultado_o_cierre():
    assert roi_por_pata([(True, 1.5), (False, 2.0), (None, 1.8), (True, None)]) == pytest.approx(-0.25)
    assert roi_por_pata([(None, 1.5)]) is None


def test_acumulado_suma_categorias_con_campos_nuevos_y_viejos():
    viejo = {"quitadas": 1, "aporte": 1.0}
    nuevo = {"quitadas": 2, "aporte": 0.5, "quitadas_vs_base": 2}
    out = acumular_cambios({"a": {"cambios": {"c": viejo}}, "b": {"cambios": {"c": nuevo}}})["c"]
    assert out == {"quitadas": 3, "aporte": 1.5, "quitadas_vs_base": 2}


def test_pata_del_modelo_sin_descarte_cuenta_como_sin_motivo():
    filas = medir_cambios(_cand(_leg(1)), {"voletas": [], "descartadas": []}, {1: _res(0, 0)})
    assert [(f["accion"], f["categoria"], f["acierto"]) for f in filas] == [("quitada", "sin_motivo", True)]


def test_sin_control_no_inventa_agregadas_y_descartes_viejos_no_rompen():
    final = {"voletas": [{"patas": [_leg(1)]}], "descartadas": [{"partido": "viejo", "pata": "x", "motivo": "y"}]}
    assert medir_cambios(None, final, {1: _res(0, 0)}) == []


def test_pata_sin_cierre_cuenta_en_acierto_pero_no_en_profit():
    fila = medir_cambios(None, {"voletas": [], "descartadas": [_leg(1, categoria="datos")]}, {1: _res(0, 0)})
    assert resumir_cambios(fila)["datos"]["quitadas_acertaron"] == 1
    assert resumir_cambios(fila)["datos"]["profit_quitadas"] == 0.0
    assert resumir_cambios(fila)["datos"]["quitadas_con_cierre"] == 0


def test_acumulado_a_cierre_solo_usa_dias_con_ambas_versiones():
    uno = {"voletas": 2, "ganadas": 1, "profit": 1.0, "roi": 0.5}
    out = acumular_a_cierre({"a": {"preliminar_a_cierre": uno, "final_a_cierre": uno}, "b": {"final_a_cierre": uno}})
    assert out["fechas_comparables"] == 1
    assert out["final"]["voletas"] == 2


def test_acumulado_de_cambios_suma_por_categoria():
    cat = {"quitadas": 1, "profit_quitadas": -1.0, "aporte": 1.0}
    assert acumular_cambios({"a": {"cambios": {"bajas": cat}}, "b": {"cambios": {"bajas": cat}}})["bajas"]["aporte"] == pytest.approx(2.0)
