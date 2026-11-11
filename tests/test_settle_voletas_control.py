import pytest

from scripts.settle_voletas import (acumular_a_cierre, acumular_cambios, faltantes_registro, faltas_criterio, medir_cambios,
                                    clv_voleta, es_cuota_real, rendimiento_a_cierre, settle_voletas, resumir_cambios, roi_por_pata, semaforo)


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


def _rep(voletas):
    return {"final": {"voletas": voletas}}


def _vol(gano, cierres=(1.5, 1.4), total=None, jugada=None):
    v = {"gano": gano, "patas": [{"cierre": c} for c in cierres], "cuota_total": total}
    if jugada is None and total is not None:
        jugada = True  # registrada con registrar_voleta
    if jugada is not None:
        v["jugada"] = jugada
    return v


def test_clv_voleta_compara_total_con_producto_de_cierres():
    assert clv_voleta(_vol(True, total=2.31)) == pytest.approx(2.31 / 2.1 - 1, abs=1e-4)
    assert clv_voleta(_vol(True)) is None
    assert clv_voleta(_vol(True, total=2.3, jugada=False)) is None
    assert clv_voleta(_vol(True, cierres=(1.5, None), total=2.3)) is None


def test_semaforo_sin_muestra_no_decide():
    s = semaforo([_rep([_vol(True), _vol(False)])])
    assert s["estado"] == "falta_muestra" and s["voletas_a_cierre"] == 2


def test_semaforo_baja_apuesta_con_roi_negativo_y_sin_clv():
    s = semaforo([_rep([_vol(False)] * 100 + [_vol(True)] * 60)])  # 160 voletas, ROI (60*1.1 - 100)/160 < 0
    assert s["estado"] == "bajar"


def test_semaforo_para_desde_la_segunda_revision():
    s = semaforo([_rep([_vol(False)] * 200 + [_vol(True)] * 110)])
    assert s["estado"] == "parar"


def test_semaforo_evidencia_a_favor_pide_roi_y_clv():
    voletas = [_vol(True, total=2.3)] * 120 + [_vol(False, total=2.3)] * 40  # ROI ~ +57%, CLV +9.5%
    assert semaforo([_rep(voletas)])["estado"] == "a_favor"
    sin_clv = [_vol(True)] * 120 + [_vol(False)] * 40
    assert semaforo([_rep(sin_clv)])["estado"] == "seguir"


def test_semaforo_avisa_si_la_cuota_no_le_gana_al_cierre():
    s = semaforo([_rep([_vol(True, total=2.0)] * 60)])
    assert any("no le gana al cierre" in a for a in s["avisos"])


def test_cuota_de_referencia_sin_registro_no_es_real():
    # 02/11: cuota_total de referencia del script, patas sin cuota_jugada ni jugada=True
    ref = {"cuota_total": 2.3, "patas": [{"cierre": 1.5, "cuota": 1.5}, {"cierre": 1.4, "cuota": 1.53}]}
    assert not es_cuota_real(ref) and clv_voleta(ref) is None
    por_pata = {"cuota_total": 2.13, "patas": [{"cierre": 1.57, "cuota_jugada": 1.6}, {"cierre": 1.3, "cuota_jugada": 1.33}]}
    assert es_cuota_real(por_pata) and clv_voleta(por_pata) > 0
    assert not es_cuota_real({"cuota_total": 2.0, "jugada": False, "patas": []})


def test_ganancia_real_ignora_cuota_de_referencia():
    ref = {"stake": 1.0, "cuota_total": 2.3, "patas": [{"mercado": "goals_total", "seleccion": "under", "linea": 3.5, "fixture_id": 1}]}
    _, resumen = settle_voletas([ref], lambda p: p, {1: _res(1, 0)})
    assert resumen["ganadas"] == 1 and resumen["stake"] == 0
