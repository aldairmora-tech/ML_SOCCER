from datetime import datetime

import httpx

import scripts.fixture_status as fs


def _api_fixture(starters_home=11, starters_away=11, referee=901, confirmed=False):
    lineups = [{"team_id": 7, "type_id": 11} for _ in range(starters_home)] + [{"team_id": 8, "type_id": 11} for _ in range(starters_away)]
    lineups += [{"team_id": 7, "type_id": 12}]  # suplente: no cuenta
    return {
        "id": 1, "starting_at": "2026-11-05 20:00:00",
        "participants": [{"id": 7, "meta": {"location": "home"}}, {"id": 8, "meta": {"location": "away"}}],
        "referees": ([{"referee_id": 900, "type_id": 7}, {"referee_id": referee, "type_id": 6}] if referee else []),
        "lineups": lineups,
        "metadata": [{"type_id": 159, "values": {"home": "4-4-2"}}, {"type_id": 572, "values": {"confirmed": confirmed}}],
    }


def _match(**extra):
    return {"fixture_id": 1, "home_name": "A", "away_name": "B", **extra}


def test_cuenta_arbitro_principal_y_solo_titulares():
    assert fs.summarize_fixture(_api_fixture(11, 9)) == {"xi_confirmado": False, "arbitro": 901, "xi_local": 11, "xi_visita": 9}


def test_sin_datos_todavia():
    assert fs.summarize_fixture({"participants": [], "referees": [], "lineups": []}) == {"xi_confirmado": False, "arbitro": None, "xi_local": 0, "xi_visita": 0}


def test_once_titulares_probables_no_son_xi_confirmado():
    probable = fs.summarize_fixture(_api_fixture(11, 11, confirmed=False))
    assert probable["xi_confirmado"] is False
    assert "XI sin confirmar" in fs.status_chips(_match(), probable)
    assert "XI confirmado" not in fs.status_chips(_match(), probable)
    assert fs.summarize_fixture(_api_fixture(11, 11, confirmed=True))["xi_confirmado"] is True


def test_chips_de_cada_estado():
    completo = {"xi_confirmado": True, "arbitro": 901, "xi_local": 11, "xi_visita": 11}
    html = fs.status_chips(_match(referee_id=901), completo)
    assert "Arbitro anunciado" in html and "XI confirmado" in html and "class='falta'" not in html

    vacio = {"xi_confirmado": False, "arbitro": None, "xi_local": 0, "xi_visita": 0}
    html = fs.status_chips(_match(referee_id=None), vacio)
    assert "Arbitro sin anunciar" in html and "XI sin publicar" in html

    assert "sin consultar" in fs.status_chips(_match(), None)


def test_arbitro_anunciado_despues_pide_volver_a_correr():
    status = {"xi_confirmado": False, "arbitro": 901, "xi_local": 0, "xi_visita": 0}
    assert fs.needs_rerun(_match(referee_id=None), status)
    assert fs.needs_rerun(_match(referee_id=500), status)
    assert not fs.needs_rerun(_match(referee_id=901), status)
    assert "volver a correr" in fs.status_chips(_match(referee_id=None), status)


def test_prediccion_que_no_registro_arbitro_no_pide_correr():
    # Archivos anteriores de Champions, Europa y Conference no guardaban referee_id.
    assert not fs.needs_rerun(_match(), {"xi_confirmado": False, "arbitro": 901, "xi_local": 0, "xi_visita": 0})


def test_nota_avisa_que_el_xi_no_entra_al_modelo():
    statuses = {1: {"xi_confirmado": True, "arbitro": 901, "xi_local": 11, "xi_visita": 11}}
    html = fs.status_note([_match(referee_id=None)], statuses, now=datetime(2026, 11, 5, 11, 30))
    assert "11:30" in html and "1 de 1" in html and "todavia no lo recibe en vivo" in html
    assert "Conviene volver a correr" in html and "A vs B (1)" in html


def test_si_la_api_falla_lo_dice_sin_mostrar_el_token(monkeypatch, capsys):
    def falla(*a, **k):
        raise httpx.ConnectError("http://x/?api_token=secreto")

    monkeypatch.setattr(fs, "fetch_calendar", falla)
    assert fs.fetch_status(None, "2026-11-05", [9]) is None
    assert "secreto" not in capsys.readouterr().out
    assert "sin consultar" in fs.status_note([_match()], None)


def test_ligas_con_xi_segun_su_manifest():
    assert fs.leagues_using_xi([9, 764, 648]) == {9, 764}
