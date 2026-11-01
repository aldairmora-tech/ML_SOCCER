from __future__ import annotations

import gzip
import hashlib
import json
import os
import uuid
import zlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _canonical_key(endpoint: str, params: dict[str, Any] | None) -> str:
    normalized_params = json.dumps(params or {}, sort_keys=True, separators=(",", ":"))
    return f"{endpoint}?{normalized_params}"


def cache_path(cache_dir: Path, endpoint: str, params: dict[str, Any] | None) -> Path:
    key = _canonical_key(endpoint, params)
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
    endpoint_dir = cache_dir / endpoint.strip("/").replace("/", "_")
    return endpoint_dir / f"{digest}.json.gz"


def read_cache(cache_dir: Path, endpoint: str, params: dict[str, Any] | None) -> dict[str, Any] | None:
    path = cache_path(cache_dir, endpoint, params)
    if not path.exists():
        return None
    try:
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            envelope = json.load(fh)
    except (EOFError, OSError, zlib.error, json.JSONDecodeError):
        # Cache corrupta -- normalmente por un proceso matado a mitad de
        # escritura (confirmado en produccion: un kill externo dejo un
        # .json.gz truncado que rompia con EOFError en cada lectura
        # posterior, sin que ningun reintento pudiera arreglarlo solo). La
        # tratamos como cache miss: se borra y se vuelve a pedir a la API.
        path.unlink(missing_ok=True)
        return None
    return envelope["data"]


def write_cache(
    cache_dir: Path,
    endpoint: str,
    params: dict[str, Any] | None,
    url: str,
    data: dict[str, Any],
) -> Path:
    """Escribe la cache de forma atomica (archivo temporal + rename) para
    que un proceso matado a mitad de escritura nunca deje un .json.gz
    corrupto en la ruta final -- el rename es atomico incluso si el proceso
    muere justo despues de escribir el temporal."""
    path = cache_path(cache_dir, endpoint, params)
    path.parent.mkdir(parents=True, exist_ok=True)
    envelope = {
        "url": url,
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "data": data,
    }
    tmp_path = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        with gzip.open(tmp_path, "wt", encoding="utf-8") as fh:
            json.dump(envelope, fh)
        os.replace(tmp_path, path)
    finally:
        tmp_path.unlink(missing_ok=True)
    return path
