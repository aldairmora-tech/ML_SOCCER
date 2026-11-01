"""Tests de `cards_lines_allowed` en build_candidates (mismo mecanismo que
`corners_lines_allowed`): restringe Cards a lineas especificas por liga y
no toca Corners ni las ligas sin override."""

import pytest

import scripts.generate_picks_per_league as gp

LEAGUE = 999_999  # liga ficticia, sin override real


def _pred(p_over=0.2):
    # p_over bajo -> Under con EV>0 en todas las lineas con cuota 2.0
    lines_corners = {l: p_over for l in gp.CORNERS_TOTAL_LINES}
    lines_cards = {l: p_over for l in gp.CARDS_TOTAL_LINES}
    return {
        "goals": {"p_home_win": 0.4, "p_draw": 0.3, "p_away_win": 0.3},
        "corners": {"total_over": lines_corners},
        "cards": {"total_over": lines_cards},
    }


def _odds(lines):
    return {l: {"over": {"odds": 2.0, "n_bookmakers": 5}, "under": {"odds": 2.0, "n_bookmakers": 5}} for l in lines}


def _run(overrides):
    if overrides is not None:
        gp.LEAGUE_SELECTION_OVERRIDES[LEAGUE] = overrides
    try:
        return gp.build_candidates(
            1, LEAGUE, _pred(), {}, _odds(gp.CORNERS_TOTAL_LINES), _odds(gp.CARDS_TOTAL_LINES), min_bookmakers=3,
        )
    finally:
        gp.LEAGUE_SELECTION_OVERRIDES.pop(LEAGUE, None)


def _lines(cands, market):
    return sorted(c["linea"] for c in cands if c["market"] == market)


def test_without_override_all_cards_lines_pass():
    assert _lines(_run(None), "Cards Over/Under") == gp.CARDS_TOTAL_LINES


def test_cards_lines_allowed_restricts_cards():
    cands = _run({"cards_lines_allowed": {3.5}})
    assert _lines(cands, "Cards Over/Under") == [3.5]
    assert all(c["seleccion"] == "Under 3.5" for c in cands if c["market"] == "Cards Over/Under")


def test_cards_lines_allowed_does_not_touch_corners():
    cands = _run({"cards_lines_allowed": {3.5}})
    assert len(_lines(cands, "Corners Over/Under")) > 1


def test_corners_lines_allowed_does_not_touch_cards():
    cands = _run({"corners_lines_allowed": {8.5}})
    assert _lines(cands, "Corners Over/Under") == [8.5]
    assert _lines(cands, "Cards Over/Under") == gp.CARDS_TOTAL_LINES


def test_cards_never_offers_over_even_with_lines_allowed():
    cands = _run({"cards_lines_allowed": {3.5}})
    assert not any(c["seleccion"].startswith("Over") for c in cands if c["market"] == "Cards Over/Under")


def test_empty_cards_lines_allowed_disables_cards():
    assert _lines(_run({"cards_lines_allowed": set()}), "Cards Over/Under") == []


@pytest.mark.parametrize("league_id", [82, 72])
def test_bundesliga_eredivisie_cards_line_not_applied(league_id):
    # El hallazgo "Cards Under 3.5" no paso la validacion en 3 ventanas
    # anuales disjuntas -> no debe estar activo en produccion.
    assert "cards_lines_allowed" not in gp.LEAGUE_SELECTION_OVERRIDES.get(league_id, {})
