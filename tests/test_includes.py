import httpx
import pytest
import respx

from ingest.config import Settings
from ingest.http_client import SportMonksClient
from ingest.includes import DEFAULT_FORBIDDEN_INCLUDES, NON_PRODUCTIVE_INCLUDES, get_with_safe_includes


@pytest.fixture
def settings(tmp_path):
    return Settings(
        api_token="test-token",
        base_url="https://api.sportmonks.com/v3/",
        cache_dir=tmp_path / "raw",
        log_path=tmp_path / "logs" / "requests.jsonl",
    )


@respx.mock
def test_filters_known_forbidden_includes_before_requesting(settings):
    route = respx.get("https://api.sportmonks.com/v3/football/fixtures/1").mock(
        return_value=httpx.Response(200, json={"data": {"id": 1}})
    )
    client = SportMonksClient(settings)
    data, used = get_with_safe_includes(client, "football/fixtures/1", ["statistics", "predictions", "odds"])
    assert "predictions" not in used
    assert "predictions" not in str(route.calls.last.request.url)
    assert "statistics" in str(route.calls.last.request.url)


@respx.mock
def test_retries_without_offending_include_on_403(settings):
    route = respx.get("https://api.sportmonks.com/v3/football/fixtures/1")
    route.side_effect = [
        httpx.Response(403, json={"message": "You do not have access to the 'weirdinclude' include"}),
        httpx.Response(200, json={"data": {"id": 1}}),
    ]
    client = SportMonksClient(settings)
    data, used = get_with_safe_includes(client, "football/fixtures/1", ["statistics", "weirdinclude"])
    assert "weirdinclude" not in used
    assert route.call_count == 2


@respx.mock
def test_reraises_403_when_offending_include_cannot_be_identified(settings):
    respx.get("https://api.sportmonks.com/v3/football/fixtures/1").mock(
        return_value=httpx.Response(403, json={"message": "something unrelated"})
    )
    client = SportMonksClient(settings)
    with pytest.raises(httpx.HTTPStatusError):
        get_with_safe_includes(client, "football/fixtures/1", ["statistics"])


def test_default_forbidden_includes_matches_fase_1_1_findings():
    assert DEFAULT_FORBIDDEN_INCLUDES == {"predictions", "xgfixture", "premiumodds", "pressure"}


def test_non_productive_includes_covers_weatherreport():
    # weatherreport devuelve 200 con datos reales (probado contra el fixture
    # 19713062) pero, igual que matchfacts/predictedlineups, no figura entre
    # los add-ons contratados (Euro Club Tournaments, Odds, Historical Data)
    # -- probable bonus de trial. Ver reports/01_suscripcion.md.
    assert "weatherreport" in NON_PRODUCTIVE_INCLUDES
