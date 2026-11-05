"""Tests de scripts/build_resumen_dia.py: cuentas del modelo, patas de voleta y
avisos del HTML, sin consultar la API."""
import pytest

from scripts.build_resumen_dia import build_html, leg_detail, match_row, model_summary, outcome, voletas_stats


def _result(hg=2, ag=1, ch=5, ca=4, kh=2, ka=1):
    return {"home_goals": hg, "away_goals": ag, "corners_home": ch, "corners_away": ca, "cards_home": kh, "cards_away": ka}


def _match(fixture_id=1, home="Local <FC>", away="Visita", league_id=8, p=(0.5, 0.3, 0.2), p25=0.6, btts=0.55):
    return {
        "fixture_id": fixture_id, "league_id": league_id, "starting_at": "2026-11-04 20:00:00",
        "home_name": home, "away_name": away,
        "pred": {
            "goals": {"p_home_win": p[0], "p_draw": p[1], "p_away_win": p[2], "p_btts": btts, "total_over": {"2.5": p25}},
            "corners": {"mu_home": 5.0, "mu_away": 4.0, "total_over": {}},
            "cards": {"mu_home": 2.0, "mu_away": 2.0, "total_over": {}},
        },
    }


def _settlement(n_settled=1, pending=None):
    pick = {"fixture_id": 1, "market": "Cards Over/Under", "seleccion": "Under 6.5", "linea": 6.5, "p_modelo": 0.77, "cuota": 1.8,
            "gano": False, "profit": -1.0, "resultado_real": _result(kh=5, ka=5)}
    return {"n_total": 1, "n_settled": n_settled, "n_wins": 0, "total_stake": 1.0, "total_profit": -1.0, "roi_pct": -100.0,
            "pending_fixtures": pending or [], "settled_picks": [pick] if n_settled else []}


def test_outcome():
    assert outcome(_result(2, 1)) == "home"
    assert outcome(_result(1, 1)) == "draw"
    assert outcome(_result(0, 1)) == "away"


def test_model_summary_counts_hits_and_expected():
    rows = [match_row(_match(1), _result(2, 1)), match_row(_match(2), _result(0, 0)), match_row(_match(3), None)]
    s = model_summary(rows)
    assert s["n"] == 2
    assert s["favorite"]["hits"] == 1
    assert s["favorite"]["expected"] == pytest.approx(1.0)
    # 2.5: el modelo eligio Over en ambos; 3 goles acierta, 0 goles falla.
    assert s["over25"]["hits"] == 1
    assert s["btts"]["hits"] == 1
    assert s["corners"]["real"] == pytest.approx(9.0)
    assert s["corners"]["expected"] == pytest.approx(9.0)


def test_model_summary_without_results_is_none():
    assert model_summary([match_row(_match(), None)]) is None


def test_model_summary_skips_missing_stats():
    s = model_summary([match_row(_match(), _result(ch=None, ca=None, kh=None, ka=None))])
    assert s["corners"]["real"] is None
    assert s["cards"]["real"] is None


def test_leg_detail_marks_limit_and_actual():
    leg = {"mercado": "goals_total", "seleccion": "under", "linea": 3.5}
    near = leg_detail(leg, _result(2, 1))
    assert near == {"won": True, "actual": "3 goles", "at_limit": True}
    assert leg_detail(leg, _result(1, 0))["at_limit"] is False


def test_leg_detail_team_market_uses_team_value():
    leg = {"mercado": "corners_team_home", "seleccion": "over", "linea": 4.5}
    detail = leg_detail(leg, _result(ch=5, ca=9))
    assert detail["won"] is True
    assert detail["actual"] == "5 corners"
    assert detail["at_limit"] is True


def test_leg_detail_pending_without_result_or_stats():
    leg = {"mercado": "cards_total", "seleccion": "under", "linea": 5.5}
    assert leg_detail(leg, None)["won"] is None
    assert leg_detail(leg, _result(kh=None, ka=None))["won"] is None


def test_voletas_stats_separates_dc_short_and_discards():
    voletas = [
        {"perfil": "normal", "gano": False, "resultado_patas": [True, False, None],
         "patas": [{"mercado": "dc", "p_ajustada": 0.7}, {"mercado": "btts", "p_ajustada": 0.6}, {"mercado": "goals_total", "p_ajustada": 0.5}]},
        {"perfil": "corta", "gano": True, "resultado_patas": [True], "patas": [{"mercado": "goals_total", "p_ajustada": 0.8}]},
    ]
    discards = [{"fixture_id": 9, "mercado": "goals_total", "seleccion": "under", "linea": 3.5}]
    s = voletas_stats(voletas, discards, {9: _result(2, 1)})
    assert (s["legs"], s["legs_won"]) == (3, 2)
    assert s["legs_expected"] == pytest.approx(2.1)
    assert (s["dc"], s["dc_won"]) == (1, 1)
    assert (s["short"], s["short_won"]) == (1, 1)
    assert (s["discards"], s["discards_won"]) == (1, 1)


def test_cada_competicion_uefa_sale_por_separado():
    matches = [_match(2, "Porto", "Napoli", league_id=2), _match(3, "Celtic", "Besiktas", league_id=5), _match(4, "Getafe", "Brighton", league_id=2286)]
    html = _html(uefa_matches=matches, results={1: _result(), 2: _result(), 3: _result(), 4: _result()})
    for title in ("Champions, exploratoria", "Europa League, modelo de goles no validado", "Conference League, modelo de goles no validado"):
        assert title in html


def _html(**kwargs):
    base = dict(date="2026-11-04", settlement=_settlement(), liquidation=None, discards=[], league_matches=[_match()],
                uefa_matches=[], results={1: _result()}, all_picks=[], history=None)
    base.update(kwargs)
    return build_html(**base)


def test_html_escapes_team_names():
    html = _html()
    assert "Local &lt;FC&gt;" in html
    assert "Local <FC>" not in html


def test_html_flags_partial_day():
    assert "Resumen parcial" in _html(results={1: None})
    assert "Resumen parcial" in _html(settlement=_settlement(n_settled=0, pending=[1]))
    assert "Resumen parcial" not in _html()


def test_html_survives_missing_files():
    html = _html(settlement=None, league_matches=[], results={})
    assert "No hay liquidacion de picks" in html
    assert "No hay liquidacion de voletas" in html
    assert "No hay predicciones guardadas" in html


def test_html_separates_champions_from_leagues():
    html = _html(uefa_matches=[_match(2, "Porto", "Napoli", league_id=2)], results={1: _result(), 2: _result(1, 1)})
    assert "Champions, exploratoria y sin cuotas" in html
    assert html.index(">Ligas<") < html.index("Champions, exploratoria")
