"""Tests de la higiene de bookmaker en generate_picks.py (reports/28/29/30):
`n_bookmakers` viaja en cada candidato, `--min-bookmakers` filtra sobre el
conteo real (no un promedio), y se cuentan por separado los picks caidos
por el filtro y los que se salvan gracias al match multi-idioma."""

from types import SimpleNamespace

from scripts.generate_picks import apply_min_bookmakers_filter, picks_1x2, picks_over_under


def _market_row(home_odds=2.0, draw_odds=3.0, away_odds=4.0, n_bookmakers=5):
    return SimpleNamespace(home_odds=home_odds, draw_odds=draw_odds, away_odds=away_odds, n_bookmakers=n_bookmakers)


def _ou_row(over_odds=2.0, under_odds=2.0, n_bookmakers=5):
    return SimpleNamespace(over_odds=over_odds, under_odds=under_odds, n_bookmakers=n_bookmakers)


def test_picks_1x2_carries_n_bookmakers_and_no_exact_variant():
    pred = {"goals": {"1x2": {"home": 0.6, "draw": 0.2, "away": 0.2}}}
    picks = picks_1x2(1, pred, _market_row(home_odds=2.0, n_bookmakers=7))
    assert len(picks) == 1
    assert picks[0]["n_bookmakers"] == 7
    assert picks[0]["n_bookmakers_match_exacto"] is None


def test_picks_1x2_no_market_row_returns_empty():
    pred = {"goals": {"1x2": {"home": 0.6, "draw": 0.2, "away": 0.2}}}
    assert picks_1x2(1, pred, None) == []


def test_picks_over_under_carries_relaxed_and_exact_n():
    pred_block = {"total_over": {"9.5": 0.6}}
    lines_map = {(1, 9.5): _ou_row(over_odds=2.0, under_odds=2.0, n_bookmakers=5)}
    exact_map = {(1, 9.5): _ou_row(over_odds=1.9, under_odds=1.9, n_bookmakers=2)}
    picks = picks_over_under(1, pred_block, "Corners Over/Under", lines_map, [9.5], exact_map)
    over_pick = next(p for p in picks if p["seleccion"] == "Over 9.5")
    assert over_pick["n_bookmakers"] == 5
    assert over_pick["n_bookmakers_match_exacto"] == 2


def test_picks_over_under_missing_from_exact_map_counts_as_zero():
    # la linea solo existe bajo match relajado -- bajo match exacto historico
    # no habia ninguna cotizacion en absoluto para esa (fixture, linea).
    pred_block = {"total_over": {"9.5": 0.6}}
    lines_map = {(1, 9.5): _ou_row(n_bookmakers=4)}
    picks = picks_over_under(1, pred_block, "Corners Over/Under", lines_map, [9.5], exact_lines_map={})
    assert picks[0]["n_bookmakers_match_exacto"] == 0


def test_min_bookmakers_filter_drops_below_threshold():
    candidates = [
        {"market": "1X2 (goles)", "n_bookmakers": 5, "n_bookmakers_match_exacto": None},
        {"market": "1X2 (goles)", "n_bookmakers": 1, "n_bookmakers_match_exacto": None},
    ]
    breakdown = apply_min_bookmakers_filter(candidates, min_bookmakers=3)
    assert len(breakdown["kept"]) == 1
    assert len(breakdown["dropped"]) == 1
    assert breakdown["by_market"]["1X2 (goles)"]["candidatos_ev_positivo"] == 2
    assert breakdown["by_market"]["1X2 (goles)"]["picks_finales"] == 1
    assert breakdown["by_market"]["1X2 (goles)"]["caidos_por_min_bookmakers"] == 1


def test_min_bookmakers_filter_zero_disables_filter():
    candidates = [{"market": "Corners Over/Under", "n_bookmakers": 0, "n_bookmakers_match_exacto": 0}]
    breakdown = apply_min_bookmakers_filter(candidates, min_bookmakers=0)
    assert len(breakdown["kept"]) == 1
    assert len(breakdown["dropped"]) == 0


def test_saved_by_relaxed_match_only_counts_kept_picks_that_needed_it():
    candidates = [
        # pasa el filtro gracias al match relajado (bajo match exacto tenia n=1 < 3)
        {"market": "Corners Over/Under", "n_bookmakers": 4, "n_bookmakers_match_exacto": 1},
        # pasa el filtro pero YA tenia suficientes casas bajo match exacto -- no cuenta como "salvado"
        {"market": "Corners Over/Under", "n_bookmakers": 4, "n_bookmakers_match_exacto": 4},
        # cae igual (ni el match relajado alcanza)
        {"market": "Corners Over/Under", "n_bookmakers": 2, "n_bookmakers_match_exacto": 1},
    ]
    breakdown = apply_min_bookmakers_filter(candidates, min_bookmakers=3)
    stats = breakdown["by_market"]["Corners Over/Under"]
    assert stats["picks_finales"] == 2
    assert stats["caidos_por_min_bookmakers"] == 1
    assert stats["salvados_por_match_relajado"] == 1


def test_1x2_never_counted_as_saved_by_relaxed_match():
    candidates = [{"market": "1X2 (goles)", "n_bookmakers": 5, "n_bookmakers_match_exacto": None}]
    breakdown = apply_min_bookmakers_filter(candidates, min_bookmakers=3)
    assert breakdown["by_market"]["1X2 (goles)"]["salvados_por_match_relajado"] == 0
