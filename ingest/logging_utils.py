from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def log_request(
    log_path: Path,
    *,
    endpoint: str,
    params: dict[str, Any],
    status: int,
    n_records: int,
    latency_ms: float,
    cache_hit: bool,
) -> None:
    safe_params = {k: v for k, v in params.items() if k != "api_token"}
    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "endpoint": endpoint,
        "params": safe_params,
        "status": status,
        "n_records": n_records,
        "latency_ms": round(latency_ms, 2),
        "cache_hit": cache_hit,
    }
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry) + "\n")
