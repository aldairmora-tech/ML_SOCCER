import json
import sys

import pytest

import scripts.settle_picks as settle


def _result(starting_at="2026-10-23 18:45:00"):
    return {"home_goals": 1, "away_goals": 3, "corners_home": 2, "corners_away": 4, "cards_home": 5, "cards_away": 2,
            "starting_at": starting_at}


def test_aplazado_mas_de_48_horas():
    assert settle.was_postponed("2026-10-23 18:45:00", "2026-11-04 19:30:00")


def test_cambio_de_hora_o_pocas_horas_no_anula():
    assert not settle.was_postponed("2026-10-23 18:45:00", "2026-10-23 20:00:00")
    assert not settle.was_postponed("2026-10-23 18:45:00", "2026-10-25 18:45:00")


def test_sin_fecha_prevista_se_liquida_como_siempre():
    assert not settle.was_postponed(None, "2026-11-04 19:30:00")


@pytest.fixture()
def correr(tmp_path, monkeypatch):
    def _correr(results):
        log = {
            "fixtures_evaluated": [{"fixture_id": 1, "starting_at": "2026-10-23 18:45:00"}, {"fixture_id": 2, "starting_at": "2026-10-23 18:45:00"}],
            "picks": [{"fixture_id": 1, "market": "Corners Over/Under", "seleccion": "Under 9.5", "linea": 9.5, "cuota": 1.92},
                      {"fixture_id": 1, "market": "1X2 (goles)", "seleccion": "home", "linea": None, "cuota": 2.57},
                      {"fixture_id": 2, "market": "Corners Over/Under", "seleccion": "Under 9.5", "linea": 9.5, "cuota": 2.0}],
        }
        (tmp_path / "picks_2026-10-23.json").write_text(json.dumps(log), encoding="utf-8")
        monkeypatch.setattr(settle, "PICKS_LOG_DIR", tmp_path)
        monkeypatch.setattr(settle, "load_settings", lambda: None)
        monkeypatch.setattr(settle, "fetch_result", lambda _s, fid: results[fid])
        monkeypatch.setattr(sys, "argv", ["settle_picks", "--date", "2026-10-23"])
        settle.main()
        return json.loads((tmp_path / "settlement_2026-10-23.json").read_text(encoding="utf-8"))
    return _correr


def test_picks_de_partido_aplazado_quedan_fuera_del_roi(correr):
    out = correr({1: _result("2026-11-04 19:30:00"), 2: _result()})
    assert [v["fixture_id"] for v in out["void_fixtures"]] == [1]
    assert out["void_fixtures"][0]["picks"] == 2
    assert out["pending_fixtures"] == []
    assert [p["fixture_id"] for p in out["settled_picks"]] == [2]
    assert out["total_stake"] == 1.0


def test_partido_sin_terminar_sigue_pendiente_no_anulado(correr):
    out = correr({1: None, 2: _result()})
    assert out["pending_fixtures"] == [1]
    assert out["void_fixtures"] == []
