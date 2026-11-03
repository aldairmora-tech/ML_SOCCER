"""Cortes de la auditoria 2026-10-30 (nivel 1,
picks_log/DIAGNOSTICO_AUDITORIA_PRODUCCION_2026-10-30.md): Argentina sin
Corners, La Liga sin Corners. Premier perdio tambien el mercado completo
de Corners el 2026-11-01 (commit 0d7a941, picks_log/DIAGNOSTICO_PREMIER_8.md
-- ningun lado/linea con IC95% que no cruce cero en el scan anual). Se
verifica sobre build_candidates, con probabilidades que darian EV>0 en
ambos lados."""

import pytest

import scripts.generate_picks_per_league as gp


def _pred():
    # p_over 0.5 en todas las lineas: con cuota 2.5 hay EV>0 en Over y en Under
    flat = lambda lines: {"total_over": {l: 0.5 for l in lines}}
    return {"goals": {"p_home_win": 0.4, "p_draw": 0.3, "p_away_win": 0.3},
            "corners": flat(gp.CORNERS_TOTAL_LINES), "cards": flat(gp.CARDS_TOTAL_LINES)}


def _odds(lines):
    return {l: {"over": {"odds": 2.5, "n_bookmakers": 5}, "under": {"odds": 2.5, "n_bookmakers": 5}} for l in lines}


def _corner_sides(league_id):
    cands = gp.build_candidates(1, league_id, _pred(), {}, _odds(gp.CORNERS_TOTAL_LINES), _odds(gp.CARDS_TOTAL_LINES), 3)
    return {c["seleccion"].split()[0] for c in cands if c["market"] == "Corners Over/Under"}


@pytest.mark.parametrize("league_id", [636, 564, 8])
def test_corners_fully_excluded(league_id):
    assert _corner_sides(league_id) == set()


def test_cards_unaffected_by_corner_cuts():
    cands = gp.build_candidates(1, 8, _pred(), {}, _odds(gp.CORNERS_TOTAL_LINES), _odds(gp.CARDS_TOTAL_LINES), 3)
    assert any(c["market"] == "Cards Over/Under" for c in cands)
