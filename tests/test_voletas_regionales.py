import pytest

from scripts.predict_per_league import SYNCED_LEAGUE_IDS
from scripts.voletas_regionales import REGION_DE_LIGA, armar, liquidar_voleta, resumir


def _leg(fid, lid, cuota=1.5, score=0.05, p=0.7):
    return {"leg_id": f"{fid}:goals_total:under:3.5", "fixture_id": fid, "league_id": lid, "partido": f"P{fid}",
            "mercado": "goals_total", "seleccion": "under", "linea": 3.5, "texto": "Menos de 3.5 goles",
            "cuota_ref": cuota, "score": score, "p_mezcla": p, "p_modelo": p}


def _control(*legs):
    return {"parametros": {"total_min": 1.80, "total_max": 3.00}, "patas": {l["leg_id"]: l for l in legs}}


def test_todas_las_ligas_sincronizadas_tienen_region():
    assert set(SYNCED_LEAGUE_IDS) <= set(REGION_DE_LIGA)


def test_junta_ligas_de_la_misma_region_y_separa_brasil_a_y_b():
    # La Liga + La Liga 2 forman Espana; un partido de Serie A y otro de Serie B no se mezclan.
    voletas = armar(_control(_leg(1, 564), _leg(2, 567), _leg(3, 648), _leg(4, 651)))
    assert [v["region"] for v in voletas] == ["España"]
    assert {p["fixture_id"] for p in voletas[0]["patas"]} == {1, 2}
    assert voletas[0]["id"] == "España-1"


def test_region_sin_dos_patas_en_rango_queda_sin_voleta():
    assert armar(_control(_leg(1, 8), _leg(2, 9, cuota=1.1))) == []  # 1.5 * 1.1 = 1.65 < 1.80
    assert armar(_control(_leg(1, 8))) == []


def test_no_repite_partido_dentro_de_una_voleta():
    a, b = _leg(1, 8), dict(_leg(1, 8), leg_id="1:goals_total:over:1.5")
    assert armar(_control(a, b)) == []


def _res(h, a):
    return {"home_goals": h, "away_goals": a, "corners_home": 5, "corners_away": 5, "cards_home": 2, "cards_away": 2}


def test_liquida_a_publicacion_y_cierre():
    v = {"region": "España", "cuota_total": 2.25, "patas": [dict(_leg(1, 564), cierre=1.4), dict(_leg(2, 567), cierre=1.6)]}
    out = liquidar_voleta(v, {1: _res(1, 0), 2: _res(2, 1)})
    assert out["gano"] is True and out["profit_publicacion"] == pytest.approx(1.25)
    assert out["profit_cierre"] == pytest.approx(1.4 * 1.6 - 1, abs=1e-3)
    pendiente = liquidar_voleta(v, {1: _res(1, 0), 2: None})
    assert pendiente["gano"] is None and "profit_publicacion" not in pendiente


def test_resumen_por_region_y_total():
    vs = [{"region": "España", "gano": True, "profit_publicacion": 1.0, "profit_cierre": 0.9},
          {"region": "España", "gano": False, "profit_publicacion": -1.0, "profit_cierre": None},
          {"region": "Asia", "gano": None}]
    r = resumir(vs)
    assert r["España"] == {"voletas": 2, "ganadas": 1, "roi_publicacion": 0.0, "con_cierre": 1, "roi_cierre": 0.9}
    assert r["TOTAL"]["voletas"] == 2 and "Asia" not in r
