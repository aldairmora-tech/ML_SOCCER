import json
from datetime import date

import pytest

from scripts import refresh_public_site


DAY = date(2026, 10, 19)
PAGE = '''<!doctype html><html><head><meta name="viewport" content="width=device-width,initial-scale=1"></head><body>
<article class="fx"><div class="hd"><span class="xi-badge">XI: sin captura</span></div>
<h3>Local <span class="vs">vs</span> Visitante</h3>
<section class="mkt"><h4>Árbitro</h4><p>Corte anterior</p></section>
<section class="mkt"><h4>Cuotas</h4><p>1.83 Pinnacle</p></section></article>
</body></html>'''


def _prepare(tmp_path, monkeypatch, home="Local"):
    reports = tmp_path / "reports"
    reports.mkdir()
    site = tmp_path / "site"
    (site / "dist").mkdir(parents=True)
    (site / "dist" / "index.html").write_text(PAGE, encoding="utf-8")
    item = {
        "fixture_id": 7, "home": home, "away": "Visitante",
        "xi": {"confirmed_at_local": "2026-10-19T09:18:00-05:00",
               "home": {"confirmed": True, "players": [{"name": f"L{i}"} for i in range(11)]},
               "away": {"confirmed": True, "players": [{"name": f"V{i}"} for i in range(11)]}},
        "referee": {"id": 77, "name": "Árbitro Prueba"},
        "cards": {"mu_home": 2.1, "mu_away": 2.4, "total_over": {"3.5": 0.64}},
    }
    (reports / f"predicciones_{DAY}.json").write_text(json.dumps([item]), encoding="utf-8")
    monkeypatch.setattr(refresh_public_site, "ROOT", tmp_path)
    return site


def test_refresh_preserves_existing_markets_and_is_idempotent(tmp_path, monkeypatch):
    site = _prepare(tmp_path, monkeypatch)
    assert refresh_public_site.refresh_public_site(DAY, site)
    result = (site / "dist" / "index.html").read_text(encoding="utf-8")
    assert "1.83 Pinnacle" in result
    assert "Árbitro Prueba" in result
    assert "XI oficial 09:18" in result
    assert "L10" in result and "V10" in result
    assert "64.0%" in result
    assert not refresh_public_site.refresh_public_site(DAY, site)


def test_mismatched_site_is_not_modified(tmp_path, monkeypatch):
    site = _prepare(tmp_path, monkeypatch, home="Otro")
    with pytest.raises(ValueError, match="Orden o nombres distintos"):
        refresh_public_site.refresh_public_site(DAY, site)
    assert (site / "dist" / "index.html").read_text(encoding="utf-8") == PAGE
