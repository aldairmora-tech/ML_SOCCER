from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

# Raiz de la API, no "v3/football/": core/ y my/ cuelgan de la raiz, solo los
# endpoints de futbol van bajo "football/" (verificado empiricamente en Fase 1).
BASE_URL_DEFAULT = "https://api.sportmonks.com/v3/"


class MissingApiTokenError(RuntimeError):
    pass


@dataclass(frozen=True)
class Settings:
    api_token: str
    base_url: str
    cache_dir: Path
    log_path: Path


def load_settings(env_path: Path | None = None) -> Settings:
    load_dotenv(dotenv_path=env_path, override=False)
    token = os.environ.get("SPORTMONKS_API_TOKEN")
    if not token:
        raise MissingApiTokenError(
            "SPORTMONKS_API_TOKEN no esta definido. Copia .env.example a .env y anade tu token."
        )
    base_url = os.environ.get("SPORTMONKS_BASE_URL", BASE_URL_DEFAULT)
    cache_dir = Path(os.environ.get("SPORTMONKS_CACHE_DIR", "data/raw"))
    log_path = Path(os.environ.get("SPORTMONKS_LOG_PATH", "logs/requests.jsonl"))
    return Settings(api_token=token, base_url=base_url, cache_dir=cache_dir, log_path=log_path)
