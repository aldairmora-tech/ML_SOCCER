"""Estilo y disciplina (PROMPT~1.MD): ratio corners/tiros, tarjetas por
falta, faltas recibidas (proxy = value_against de la familia faltas), y
tendencia de corners concedidos por el RIVAL de este partido. Es una capa
DERIVADA sobre Forma ya construida (corners/tiros/tarjetas/faltas) -- no
tiene estado cronologico propio, asi que no le aplica un test de mutacion
anti-leakage (no hay historial propio que mutar): la garantia la heredan
los 4 insumos, ya testeados en tests/test_no_leakage.py.
"""

from features.build_style_features import StyleInputRow, build_style_features


def _row(fixture_id, team_id, league_id, value_for_rate, value_against_rate=0.0):
    return StyleInputRow(fixture_id=fixture_id, team_id=team_id, league_id=league_id, value_for_rate=value_for_rate, value_against_rate=value_against_rate)


def test_corners_per_shot_is_the_ratio_of_the_two_forma_rates():
    corners = {(1, 10): _row(1, 10, 1, 5.0)}
    shots = {(1, 10): _row(1, 10, 1, 10.0)}
    cards = {(1, 10): _row(1, 10, 1, 2.0)}
    fouls = {(1, 10): _row(1, 10, 1, 10.0)}
    out = build_style_features(corners, shots, cards, fouls)
    row = next(r for r in out if r.team_id == 10)
    assert row.corners_per_shot == 0.5


def test_cards_per_foul_is_the_ratio_of_the_two_forma_rates():
    corners = {(1, 10): _row(1, 10, 1, 5.0)}
    shots = {(1, 10): _row(1, 10, 1, 10.0)}
    cards = {(1, 10): _row(1, 10, 1, 2.0)}
    fouls = {(1, 10): _row(1, 10, 1, 10.0)}
    out = build_style_features(corners, shots, cards, fouls)
    row = next(r for r in out if r.team_id == 10)
    assert row.cards_per_foul == 0.2


def test_ratio_is_none_when_denominator_is_zero():
    corners = {(1, 10): _row(1, 10, 1, 5.0)}
    shots = {(1, 10): _row(1, 10, 1, 0.0)}
    cards = {(1, 10): _row(1, 10, 1, 2.0)}
    fouls = {(1, 10): _row(1, 10, 1, 0.0)}
    out = build_style_features(corners, shots, cards, fouls)
    row = next(r for r in out if r.team_id == 10)
    assert row.corners_per_shot is None
    assert row.cards_per_foul is None


def test_fouls_drawn_proxy_is_the_opponents_fouls_committed_rate():
    # "faltas recibidas" de un equipo ~ "faltas cometidas" por el rival --
    # ya lo tiene la familia faltas como value_against del propio equipo
    # (Forma ya resuelve for/against por lado, no hace falta un type_id nuevo).
    corners = {(1, 10): _row(1, 10, 1, 5.0), (1, 20): _row(1, 20, 1, 4.0)}
    shots = {(1, 10): _row(1, 10, 1, 10.0), (1, 20): _row(1, 20, 1, 8.0)}
    cards = {(1, 10): _row(1, 10, 1, 2.0), (1, 20): _row(1, 20, 1, 1.5)}
    fouls = {(1, 10): _row(1, 10, 1, 10.0, value_against_rate=7.5), (1, 20): _row(1, 20, 1, 7.5, value_against_rate=10.0)}
    out = build_style_features(corners, shots, cards, fouls)
    row10 = next(r for r in out if r.team_id == 10)
    assert row10.fouls_drawn_proxy == 7.5


def test_opponent_corners_conceded_pulls_the_other_teams_row_for_the_same_fixture():
    corners = {(1, 10): _row(1, 10, 1, 5.0, value_against_rate=3.0), (1, 20): _row(1, 20, 1, 4.0, value_against_rate=6.0)}
    shots = {(1, 10): _row(1, 10, 1, 10.0), (1, 20): _row(1, 20, 1, 8.0)}
    cards = {(1, 10): _row(1, 10, 1, 2.0), (1, 20): _row(1, 20, 1, 1.5)}
    fouls = {(1, 10): _row(1, 10, 1, 10.0), (1, 20): _row(1, 20, 1, 7.5)}
    out = build_style_features(corners, shots, cards, fouls)
    row10 = next(r for r in out if r.team_id == 10)
    row20 = next(r for r in out if r.team_id == 20)
    # equipo 10 ve la tendencia de corners CONCEDIDOS de su rival (20): 6.0
    assert row10.opponent_corners_conceded_rate == 6.0
    assert row20.opponent_corners_conceded_rate == 3.0


def test_league_id_present_explicitly():
    corners = {(1, 10): _row(1, 10, 7, 5.0)}
    shots = {(1, 10): _row(1, 10, 7, 10.0)}
    cards = {(1, 10): _row(1, 10, 7, 2.0)}
    fouls = {(1, 10): _row(1, 10, 7, 10.0)}
    out = build_style_features(corners, shots, cards, fouls)
    assert all(r.league_id == 7 for r in out)


def test_missing_opponent_row_gives_none_opponent_corners():
    corners = {(1, 10): _row(1, 10, 1, 5.0)}  # solo un lado de la fixture 1
    shots = {(1, 10): _row(1, 10, 1, 10.0)}
    cards = {(1, 10): _row(1, 10, 1, 2.0)}
    fouls = {(1, 10): _row(1, 10, 1, 10.0)}
    out = build_style_features(corners, shots, cards, fouls)
    row10 = next(r for r in out if r.team_id == 10)
    assert row10.opponent_corners_conceded_rate is None
