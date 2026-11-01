"""Agrupacion de picks correlacionados en `scripts/generate_picks.py`.

Varias lineas Over/Under del mismo fixture/mercado/direccion son UNA sola
lectura del partido, no ventajas independientes. El modulo no cambia el
stake por pick; expone la exposicion agregada para que no quede oculta.
"""

from scripts.generate_picks import annotate_correlation_groups, correlation_group_key


def _pick(fixture_id, market, linea, seleccion, stake=1.0):
    return {
        "fixture_id": fixture_id, "market": market, "linea": linea,
        "seleccion": seleccion, "stake": stake,
    }


def test_same_fixture_market_and_direction_is_one_group():
    picks = [
        _pick(1, "Corners Over/Under", 6.5, "Under 6.5"),
        _pick(1, "Corners Over/Under", 7.5, "Under 7.5"),
        _pick(1, "Corners Over/Under", 8.5, "Under 8.5"),
    ]
    groups = annotate_correlation_groups(picks)
    assert len(groups) == 1
    group = next(iter(groups.values()))
    assert group["n_picks"] == 3
    assert group["stake_total"] == 3.0
    assert group["lineas"] == [6.5, 7.5, 8.5]
    assert all(p["correlation_group"] == group["group"] for p in picks)


def test_opposite_directions_are_not_correlated():
    """Under 6.5 y Over 9.5 del mismo partido son tesis OPUESTAS -- no se
    agrupan, aunque compartan fixture y mercado."""
    picks = [
        _pick(1, "Corners Over/Under", 6.5, "Under 6.5"),
        _pick(1, "Corners Over/Under", 9.5, "Over 9.5"),
    ]
    groups = annotate_correlation_groups(picks)
    assert groups == {}
    assert all(p["correlation_group"] is None for p in picks)


def test_different_fixtures_are_not_correlated():
    picks = [
        _pick(1, "Corners Over/Under", 6.5, "Under 6.5"),
        _pick(2, "Corners Over/Under", 6.5, "Under 6.5"),
    ]
    assert annotate_correlation_groups(picks) == {}


def test_1x2_is_never_grouped():
    """home/draw/away son mutuamente excluyentes, no correlacionados
    positivamente -- agruparlos seria incorrecto."""
    picks = [
        _pick(1, "1X2 (goles)", None, "home"),
        _pick(1, "1X2 (goles)", None, "draw"),
    ]
    assert annotate_correlation_groups(picks) == {}
    assert correlation_group_key(picks[0]) is None


def test_single_pick_in_a_would_be_group_is_not_flagged():
    picks = [_pick(1, "Corners Over/Under", 6.5, "Under 6.5")]
    assert annotate_correlation_groups(picks) == {}
    assert picks[0]["correlation_group"] is None


def test_stakes_are_never_modified():
    picks = [
        _pick(1, "Corners Over/Under", 6.5, "Under 6.5"),
        _pick(1, "Corners Over/Under", 7.5, "Under 7.5"),
    ]
    annotate_correlation_groups(picks)
    assert [p["stake"] for p in picks] == [1.0, 1.0]
