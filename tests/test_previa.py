from datetime import datetime

import duckdb
import pytest

from scripts.medir_hora_xi import diff_events
from scripts.previa_datos import compare_xi, referee_rate, referee_summary
from scripts.revision_previa import parse_fixture, price_signals


def _xi(*ids):
    return {i: f"J{i}" for i in ids}


def test_compare_xi_cuenta_cambios_y_nombres():
    recent = [{"jugadores": _xi(*range(1, 12))}]
    current = _xi(*range(1, 9), 20, 21, 22)
    r = compare_xi(current, recent)
    assert r["cambios"] == 3
    assert r["entran"] == ["J20", "J21", "J22"]
    assert r["salen"] == ["J10", "J11", "J9"]
    assert r["ausentes_nucleo"] is None  # con 1 partido no hay nucleo


def test_compare_xi_nucleo_son_los_mas_usados():
    usual = _xi(*range(1, 12))
    once = _xi(*range(2, 12), 50)
    recent = [{"jugadores": once}] + [{"jugadores": usual}] * 4
    r = compare_xi(_xi(*range(2, 12), 50), recent)
    assert r["cambios"] == 0
    assert r["ausentes_nucleo"] == 1
    assert r["nucleo_ausente"] == ["J1"]


def test_compare_xi_sin_historial():
    assert compare_xi(_xi(*range(1, 12)), [])["cambios"] is None


def _conn():
    conn = duckdb.connect()
    conn.execute("CREATE TABLE referees (referee_id BIGINT, name VARCHAR, canonical_referee_id BIGINT)")
    conn.execute("CREATE TABLE fixtures (fixture_id BIGINT, league_id INT, starting_at TIMESTAMP, home_goals INT, referee_id BIGINT)")
    conn.execute("CREATE TABLE events (fixture_id BIGINT, type_id INT, minute INT)")
    conn.execute("INSERT INTO referees VALUES (1, 'Duplicado', 2), (2, 'Canonico', NULL)")
    return conn


def _match(conn, fid, referee, cards, when="2026-01-01", league=9):
    conn.execute("INSERT INTO fixtures VALUES (?, ?, ?, 1, ?)", [fid, league, when, referee])
    conn.execute("INSERT INTO events VALUES (?, 14, 10)", [fid])  # gol: prueba que hubo eventos
    for _ in range(cards):
        conn.execute("INSERT INTO events VALUES (?, 19, 40)", [fid])


def test_arbitro_junta_ids_duplicados_y_compara_con_la_liga():
    conn = _conn()
    _match(conn, 1, 1, 6)
    _match(conn, 2, 2, 2)
    _match(conn, 3, 99, 2)
    r = referee_summary(conn, 1, 9, datetime(2026, 6, 1), [4.5])
    assert r["n"] == 2 and r["media"] == 4.0
    assert r["media_liga"] == pytest.approx(3.33)
    assert r["lineas"]["4.5"] == 0.5
    assert r["suficiente"] is False


def test_arbitro_no_cuenta_prorroga_ni_futuro():
    conn = _conn()
    _match(conn, 1, 2, 1)
    conn.execute("INSERT INTO events VALUES (1, 19, 105)")
    _match(conn, 2, 2, 5, when="2026-09-01")
    r = referee_summary(conn, 2, 9, datetime(2026, 6, 1), [])
    assert r["n"] == 1 and r["media"] == 1.0


def test_arbitro_sin_anunciar():
    r = referee_summary(_conn(), None, 9, datetime(2026, 6, 1), [4.5])
    assert r["anunciado"] is False and r["suficiente"] is False


def _fx(confirmed=True):
    return {"id": 7, "league_id": 9, "starting_at": "2026-11-05 22:30:00",
            "participants": [{"id": 10, "name": "A", "meta": {"location": "home"}}, {"id": 20, "name": "B", "meta": {"location": "away"}}],
            "metadata": [{"type_id": 572, "values": {"confirmed": confirmed}}],
            "referees": [{"type_id": 7, "referee_id": 5}, {"type_id": 6, "referee_id": 6}],
            "lineups": [{"type_id": 11, "team_id": 10, "player_id": 1, "player_name": "X"},
                        {"type_id": 12, "team_id": 10, "player_id": 2, "player_name": "Banca"},
                        {"type_id": 11, "team_id": 20, "player_id": 3, "player_name": "Y"}]}


def test_parse_fixture_separa_lados_y_usa_arbitro_principal():
    r = parse_fixture(_fx())
    assert r["referee_id"] == 6
    assert r["xi_confirmado"] is True
    assert r["lados"]["home"]["titulares"] == {1: "X"}
    assert r["lados"]["away"]["titulares"] == {3: "Y"}


def test_xi_con_titulares_no_es_confirmado_sin_metadata():
    fx = _fx()
    fx["metadata"] = []
    assert parse_fixture(fx)["xi_confirmado"] is False


def _market(alerta=False, cuota=1.5):
    return {"alerta": alerta, "cuota_mercado": cuota}


def test_senales_de_precio():
    assert price_signals({"cuota_minima": 1.4}, _market()) == []
    assert price_signals({"cuota_minima": 1.6}, _market()) == ["NO_LLEGA"]
    assert price_signals({"cuota_minima": 1.4}, _market(alerta=True)) == ["MERCADO"]
    assert price_signals({"cuota_minima": 1.4}, _market(alerta=None, cuota=None)) == ["SIN_COTIZACION"]


def test_senales_prefieren_la_cuota_del_usuario():
    assert price_signals({"cuota_minima": 1.6, "cuota_real": 1.7}, _market(cuota=1.5)) == []


def test_eventos_del_medidor_de_xi():
    empty = {"confirmado": False, "arbitro": None, "titulares": []}
    prob = {"confirmado": False, "arbitro": 1, "titulares": [1, 2]}
    assert diff_events(None, empty) == []
    assert diff_events(None, prob) == ["xi_publicado", "arbitro"]
    assert diff_events(prob, prob) == []
    assert diff_events(prob, {**prob, "titulares": [1, 3]}) == ["xi_cambio"]
    assert diff_events(prob, {**prob, "confirmado": True}) == ["xi_confirmado"]


class _Row:
    def __init__(self, ref, cards, when, league=9, uncertain=False):
        self.referee_canonical_id, self.cards_total, self.starting_at = ref, cards, when
        self.league_id, self.target_uncertain = league, uncertain


def _rows(ref_cards, others_cards, n=30, when=datetime(2026, 1, 1)):
    return [_Row(1, ref_cards, when) for _ in range(n)] + [_Row(2, others_cards, when) for _ in range(n)]


def test_arbitro_alto_con_muestra_suficiente():
    r = referee_rate(_rows(7, 3), 1, 9, datetime(2026, 1, 2))
    assert r["arbitro_alto"] is True and r["diferencia_tasa"] > 0.25


def test_arbitro_bajo_no_es_alto():
    assert referee_rate(_rows(3, 7), 1, 9, datetime(2026, 1, 2))["arbitro_alto"] is False


def test_arbitro_con_poca_muestra_no_es_alto():
    assert referee_rate(_rows(9, 3, n=5), 1, 9, datetime(2026, 1, 2))["arbitro_alto"] is False


def test_tasa_no_mira_partidos_futuros_ni_inciertos():
    rows = _rows(3, 3) + [_Row(1, 20, datetime(2026, 6, 1)) for _ in range(30)] + [_Row(1, 20, datetime(2026, 1, 1), uncertain=True) for _ in range(30)]
    assert referee_rate(rows, 1, 9, datetime(2026, 1, 2))["arbitro_alto"] is False


def _xi_match(fid, when, starters, goals=None, cards=None, corners=5):
    return {"fixture_id": fid, "team_id": 1, "when": when, "starters": starters,
            "minutes": {p: 90 for p in starters}, "goals": goals or {}, "cards": cards or {}, "corners": corners}


def test_perfil_xi_no_mira_el_partido_actual():
    from scripts.experiment_xi_jugadores import PRIOR_CARDS, player_features
    df = player_features([
        _xi_match(1, datetime(2026, 1, 1), [10], cards={10: 5}),
        _xi_match(2, datetime(2026, 1, 8), [10]),
    ])
    assert df.cards_nivel[0] == pytest.approx(PRIOR_CARDS)
    assert df.cards_nivel[1] == pytest.approx((5 + PRIOR_CARDS * 10) / 11)


def test_carga_cuenta_solo_14_dias():
    from scripts.experiment_xi_jugadores import player_features
    df = player_features([
        _xi_match(1, datetime(2026, 1, 1), [10]),
        _xi_match(2, datetime(2026, 1, 10), [10]),
        _xi_match(3, datetime(2026, 2, 1), [10]),
    ])
    assert df.carga.tolist() == [0, 90, 0]


def test_delta_compara_con_los_xi_previos_del_equipo():
    from scripts.experiment_xi_jugadores import player_features
    matches = [_xi_match(i, datetime(2026, 1, 1 + i), [10]) for i in range(5)]
    matches.append(_xi_match(9, datetime(2026, 1, 20), [99]))
    df = player_features(matches)
    assert df.goals_delta[:5].isna().all()
    assert not pd_isna(df.goals_delta[5])


def pd_isna(value):
    return value != value


def test_xi_de_hoy_recibe_perfil_sin_sumar_datos():
    from scripts.experiment_xi_jugadores import player_features
    from scripts.revision_previa import xi_goals_warning, xi_virtual_matches
    fx = parse_fixture(_fx())
    fx["lados"]["home"]["titulares"] = {i: "J" for i in range(1, 12)}
    virtual = xi_virtual_matches({7: fx})
    assert [m["team_id"] for m in virtual] == [10]  # el visitante no tiene 11
    twice = player_features(virtual + virtual)
    assert twice.carga.tolist() == [0, 0] and twice.goals_nivel[0] == twice.goals_nivel[1]


def test_aviso_xi_solo_en_menos_de_goles():
    from scripts.revision_previa import xi_goals_warning
    under = {"mercado": "goals_total", "seleccion": "under"}
    assert xi_goals_warning(under, {"goals_delta": 0.3}) is True
    assert xi_goals_warning(under, {"goals_delta": 0.29}) is False
    assert xi_goals_warning(under, {"goals_delta": None}) is False
    assert xi_goals_warning(under, None) is False
    assert xi_goals_warning({"mercado": "corners_total", "seleccion": "under"}, {"goals_delta": 0.5}) is False


def test_medidor_tolera_titular_sin_id():
    from scripts.medir_hora_xi import snapshot
    fx = {**_fx(), "lineups": [{"type_id": 11, "player_id": 2}, {"type_id": 11, "player_id": None}, {"type_id": 11, "player_id": 1}]}
    assert snapshot(fx)["titulares"] == [1, 2]
