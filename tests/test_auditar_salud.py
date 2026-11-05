from datetime import date, datetime

from scripts.auditar_salud import (
    Hallazgo,
    aplicar_conocidos,
    comparar_con_anterior,
    modelos_expuestos_a_crlf,
    pick_gana,
    problemas_prediccion,
    viola_reglas,
)
from scripts.fixture_calendar import partidos_ausentes

RESULTADO = {"home_goals": 2, "away_goals": 1, "corners_home": 6, "corners_away": 3, "cards_home": 2, "cards_away": None}


def _pred(**cambios):
    pred = {
        "goals": {"p_home_win": 0.5, "p_draw": 0.3, "p_away_win": 0.2, "lambda_home": 1.5, "lambda_away": 1.0, "total_over": {"1.5": 0.7, "2.5": 0.5}},
        "corners": {"total_over": {"8.5": 0.6, "9.5": 0.5}},
        "cards": {"total_over": {"3.5": 0.5, "4.5": 0.3}},
    }
    pred.update(cambios)
    return pred


def test_pick_gana_recalcula_cada_mercado():
    assert pick_gana({"market": "1X2 (goles)", "seleccion": "home"}, RESULTADO) is True
    assert pick_gana({"market": "1X2 (goles)", "seleccion": "draw"}, RESULTADO) is False
    assert pick_gana({"market": "Corners Over/Under", "seleccion": "Over 8.5", "linea": 8.5}, RESULTADO) is True
    assert pick_gana({"market": "Corners Over/Under", "seleccion": "Under 8.5", "linea": 8.5}, RESULTADO) is False


def test_pick_gana_sin_datos_no_decide():
    assert pick_gana({"market": "Cards Over/Under", "seleccion": "Under 4.5", "linea": 4.5}, RESULTADO) is None
    assert pick_gana({"market": "Mercado raro", "seleccion": "x"}, RESULTADO) is None


def test_viola_reglas_por_mercado_lado_y_linea():
    reglas = {9: {"exclude_markets": {"Corners Over/Under"}}, 764: {"exclude_corners_sides": {"over"}, "corners_lines_allowed": {8.5}}}
    assert viola_reglas({"market": "Corners Over/Under", "seleccion": "Under 9.5", "linea": 9.5}, 9, reglas, True)
    assert viola_reglas({"market": "Corners Over/Under", "seleccion": "Over 8.5", "linea": 8.5}, 764, reglas, True)
    assert viola_reglas({"market": "Corners Over/Under", "seleccion": "Under 9.5", "linea": 9.5}, 764, reglas, True)
    assert viola_reglas({"market": "Corners Over/Under", "seleccion": "Under 8.5", "linea": 8.5}, 764, reglas, True) is None


def test_viola_reglas_globales():
    assert viola_reglas({"market": "1X2 (goles)", "seleccion": "home"}, 1, {}, True) == "DISABLE_1X2 activo"
    assert viola_reglas({"market": "1X2 (goles)", "seleccion": "home"}, 1, {}, False) is None
    assert viola_reglas({"market": "Cards Over/Under", "seleccion": "Over 3.5", "linea": 3.5}, 1, {}, True) == "Cards solo Under"


def test_problemas_prediccion_sana_no_reporta():
    assert problemas_prediccion(_pred()) == []


def test_problemas_prediccion_detecta_imposibles():
    goles_mal = {"p_home_win": 0.9, "p_draw": 0.3, "p_away_win": 0.2, "lambda_home": 1.5, "lambda_away": 1.0, "total_over": {"2.5": 0.5}}
    assert any("1X2 suma" in x for x in problemas_prediccion(_pred(goals=goles_mal)))
    assert any("no decrece" in x for x in problemas_prediccion(_pred(corners={"total_over": {"8.5": 0.4, "9.5": 0.6}})))
    assert any("invalida" in x for x in problemas_prediccion(_pred(cards={"total_over": {"3.5": 1.4}})))


def test_comparar_con_anterior_separa_nuevos_persistentes_y_resueltos():
    hallazgos = [Hallazgo("a", "ALTO", "x", "t"), Hallazgo("b", "ALTO", "x", "t")]
    resueltos = comparar_con_anterior(hallazgos, {"b", "c"})
    assert [h.estado for h in hallazgos] == ["nuevo", "persistente"]
    assert resueltos == ["c"]


def test_aplicar_conocidos_vencido_vuelve_a_contar():
    vigente, vencido, sin_fecha = Hallazgo("a", "ALTO", "x", "t"), Hallazgo("b", "ALTO", "x", "t"), Hallazgo("c", "ALTO", "x", "t")
    conocidos = {"a": {"motivo": "m", "revisar_el": "2027-01-01"}, "b": {"motivo": "m", "revisar_el": "2026-01-01"}, "c": {"motivo": "m"}}
    assert aplicar_conocidos([vigente, vencido, sin_fecha], conocidos, date(2026, 11, 4)) == ["b", "c"]
    assert vigente.estado == "aceptado"
    assert vencido.estado == "nuevo" and sin_fecha.estado == "nuevo"


def test_modelos_expuestos_a_crlf():
    assert modelos_expuestos_a_crlf("true\n", "artifacts/a.txt: text: unspecified\n")
    assert not modelos_expuestos_a_crlf("true\n", "artifacts/a.txt: text: unset\n")
    assert not modelos_expuestos_a_crlf("", "artifacts/a.txt: text: unspecified\n")


def test_partidos_ausentes_solo_cuenta_terminados_de_nuestras_ligas():
    hasta = datetime(2026, 11, 4)
    def fila(id, liga=9, estado="FT", inicio="2026-10-10 14:00:00"):
        return {"id": id, "league_id": liga, "starting_at": inicio, "state": {"short_name": estado}}

    filas = [
        fila(1),                                  # falta
        fila(2),                                  # ya esta en la base
        fila(3, liga=999),                        # liga que no sincronizamos
        fila(4, estado="ABAN"),                   # abandonado
        fila(5, estado="NS"),                     # no jugado
        fila(6, inicio="2026-11-04 20:00:00"),    # puede no haberse cargado todavia
        fila(7, estado="AET"),                    # falta
    ]
    assert [fx["id"] for fx in partidos_ausentes(filas, {2}, {9}, hasta)] == [1, 7]
