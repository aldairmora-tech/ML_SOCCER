import httpx
import pytest
import respx

from ingest.cache import read_cache
from ingest.config import Settings
from ingest.http_client import SportMonksClient, _entity_from_endpoint


@pytest.fixture
def settings(tmp_path):
    return Settings(
        api_token="test-token",
        base_url="https://api.sportmonks.com/v3/",
        cache_dir=tmp_path / "raw",
        log_path=tmp_path / "logs" / "requests.jsonl",
    )


def test_entity_from_endpoint_strips_known_namespace_prefixes():
    assert _entity_from_endpoint("football/fixtures/1") == "fixtures"
    assert _entity_from_endpoint("core/types") == "types"
    assert _entity_from_endpoint("my/enrichments") == "enrichments"


def test_entity_from_endpoint_keeps_unknown_first_segment():
    assert _entity_from_endpoint("something-else/foo") == "something-else"


@respx.mock
def test_get_fetches_and_caches_response(settings):
    route = respx.get("https://api.sportmonks.com/v3/football/fixtures/1").mock(
        return_value=httpx.Response(
            200,
            json={
                "data": {"id": 1},
                "rate_limit": {"remaining": 2999, "resets_in_seconds": 3600, "requested_entity": "fixtures"},
            },
        )
    )
    client = SportMonksClient(settings)
    result = client.get("football/fixtures/1")
    assert result["data"]["id"] == 1
    assert route.called
    cached = read_cache(settings.cache_dir, "football/fixtures/1", {})
    assert cached["data"]["id"] == 1


@respx.mock
def test_get_uses_cache_on_second_call(settings):
    route = respx.get("https://api.sportmonks.com/v3/football/fixtures/1").mock(
        return_value=httpx.Response(200, json={"data": {"id": 1}})
    )
    client = SportMonksClient(settings)
    client.get("football/fixtures/1")
    client.get("football/fixtures/1")
    assert route.call_count == 1


@respx.mock
def test_get_never_logs_api_token(settings):
    respx.get("https://api.sportmonks.com/v3/football/fixtures/1").mock(
        return_value=httpx.Response(200, json={"data": {"id": 1}})
    )
    client = SportMonksClient(settings)
    client.get("football/fixtures/1")
    log_content = settings.log_path.read_text(encoding="utf-8")
    assert "test-token" not in log_content


@respx.mock
def test_get_retries_on_429_then_succeeds(settings):
    route = respx.get("https://api.sportmonks.com/v3/football/fixtures/1")
    route.side_effect = [
        httpx.Response(429, json={"message": "Too Many Requests"}),
        httpx.Response(200, json={"data": {"id": 1}}),
    ]
    client = SportMonksClient(settings, retry_wait_min=0, retry_wait_max=0)
    result = client.get("football/fixtures/1")
    assert result["data"]["id"] == 1
    assert route.call_count == 2


@respx.mock
def test_get_retries_on_connection_error_then_succeeds(settings):
    # Regresion: un httpx.ReadError (conexion cortada por el host remoto,
    # WinError 10054 en produccion) tumbaba toda la corrida porque solo
    # reintentabamos por status HTTP, no por errores de transporte.
    route = respx.get("https://api.sportmonks.com/v3/football/fixtures/1")
    route.side_effect = [
        httpx.ReadError("connection reset by peer"),
        httpx.Response(200, json={"data": {"id": 1}}),
    ]
    client = SportMonksClient(settings, retry_wait_min=0, retry_wait_max=0)
    result = client.get("football/fixtures/1")
    assert result["data"]["id"] == 1
    assert route.call_count == 2


@respx.mock
def test_get_raises_after_exhausting_retries(settings):
    respx.get("https://api.sportmonks.com/v3/football/fixtures/1").mock(
        return_value=httpx.Response(500, json={"message": "Server Error"})
    )
    client = SportMonksClient(settings, retry_max_attempts=3, retry_wait_min=0, retry_wait_max=0)
    with pytest.raises(Exception):
        client.get("football/fixtures/1", use_cache=False)


@respx.mock
def test_get_updates_rate_limiter_and_throttles_same_entity(settings):
    respx.get("https://api.sportmonks.com/v3/football/fixtures/1").mock(
        return_value=httpx.Response(
            200,
            json={
                "data": {"id": 1},
                "rate_limit": {"remaining": 0, "resets_in_seconds": 5, "requested_entity": "fixtures"},
            },
        )
    )
    route2 = respx.get("https://api.sportmonks.com/v3/football/fixtures/2").mock(
        return_value=httpx.Response(200, json={"data": {"id": 2}})
    )
    slept = []
    client = SportMonksClient(settings)
    client._rate_limiter._sleeper = slept.append
    client.get("football/fixtures/1")
    client.get("football/fixtures/2")
    assert len(slept) == 1
    assert slept[0] == pytest.approx(5, abs=0.5)
    assert route2.called


from datetime import datetime, timedelta, timezone

from ingest.budget import BudgetExceededError, BudgetGuard


@respx.mock
def test_get_records_call_on_budget_guard(settings):
    respx.get("https://api.sportmonks.com/v3/football/fixtures/1").mock(
        return_value=httpx.Response(200, json={"data": {"id": 1}})
    )
    budget = BudgetGuard(max_calls=10, trial_ends_at=datetime.now(timezone.utc) + timedelta(days=1))
    client = SportMonksClient(settings, budget=budget)
    client.get("football/fixtures/1")
    assert budget.calls_made == 1


@respx.mock
def test_get_does_not_record_call_on_cache_hit(settings):
    respx.get("https://api.sportmonks.com/v3/football/fixtures/1").mock(
        return_value=httpx.Response(200, json={"data": {"id": 1}})
    )
    budget = BudgetGuard(max_calls=10, trial_ends_at=datetime.now(timezone.utc) + timedelta(days=1))
    client = SportMonksClient(settings, budget=budget)
    client.get("football/fixtures/1")
    client.get("football/fixtures/1")  # segunda vez sale de cache
    assert budget.calls_made == 1


@respx.mock
def test_get_raises_budget_exceeded_before_making_request(settings):
    route = respx.get("https://api.sportmonks.com/v3/football/fixtures/1").mock(
        return_value=httpx.Response(200, json={"data": {"id": 1}})
    )
    budget = BudgetGuard(max_calls=0, trial_ends_at=datetime.now(timezone.utc) + timedelta(days=1))
    client = SportMonksClient(settings, budget=budget)
    with pytest.raises(BudgetExceededError):
        client.get("football/fixtures/1", use_cache=False)
    assert not route.called  # el guard corta antes de llegar a la red
