import json
from pathlib import Path

from ingest.logging_utils import log_request


def test_log_request_appends_jsonl_entry(tmp_path: Path):
    log_path = tmp_path / "logs" / "requests.jsonl"
    log_request(
        log_path,
        endpoint="fixtures/1",
        params={"include": "scores", "api_token": "secret"},
        status=200,
        n_records=1,
        latency_ms=12.345,
        cache_hit=False,
    )
    lines = log_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    entry = json.loads(lines[0])
    assert entry["endpoint"] == "fixtures/1"
    assert entry["status"] == 200
    assert entry["n_records"] == 1
    assert entry["latency_ms"] == 12.35
    assert entry["cache_hit"] is False
    assert "timestamp" in entry


def test_log_request_never_includes_api_token(tmp_path: Path):
    log_path = tmp_path / "requests.jsonl"
    log_request(
        log_path,
        endpoint="fixtures/1",
        params={"api_token": "super-secret-token"},
        status=200,
        n_records=1,
        latency_ms=1.0,
        cache_hit=False,
    )
    content = log_path.read_text(encoding="utf-8")
    assert "super-secret-token" not in content
    assert "api_token" not in content


def test_log_request_appends_multiple_entries(tmp_path: Path):
    log_path = tmp_path / "requests.jsonl"
    for _ in range(3):
        log_request(
            log_path,
            endpoint="teams/1",
            params={},
            status=200,
            n_records=1,
            latency_ms=1.0,
            cache_hit=False,
        )
    lines = log_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 3
