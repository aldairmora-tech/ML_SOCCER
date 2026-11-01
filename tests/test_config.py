import pytest

from ingest.config import MissingApiTokenError, load_settings


def test_load_settings_raises_without_token(monkeypatch, tmp_path):
    monkeypatch.delenv("SPORTMONKS_API_TOKEN", raising=False)
    empty_env = tmp_path / ".env"
    empty_env.write_text("", encoding="utf-8")
    with pytest.raises(MissingApiTokenError):
        load_settings(env_path=empty_env)


def test_load_settings_reads_token_from_env_file(monkeypatch, tmp_path):
    monkeypatch.delenv("SPORTMONKS_API_TOKEN", raising=False)
    monkeypatch.delenv("SPORTMONKS_BASE_URL", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text("SPORTMONKS_API_TOKEN=abc123\n", encoding="utf-8")
    settings = load_settings(env_path=env_file)
    assert settings.api_token == "abc123"
    assert settings.base_url == "https://api.sportmonks.com/v3/"


def test_load_settings_respects_custom_base_url(monkeypatch, tmp_path):
    monkeypatch.delenv("SPORTMONKS_API_TOKEN", raising=False)
    monkeypatch.delenv("SPORTMONKS_BASE_URL", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text(
        "SPORTMONKS_API_TOKEN=abc123\nSPORTMONKS_BASE_URL=https://example.test/\n",
        encoding="utf-8",
    )
    settings = load_settings(env_path=env_file)
    assert settings.base_url == "https://example.test/"
