from __future__ import annotations

import time
from typing import Any

import httpx
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from ingest.cache import read_cache, write_cache
from ingest.config import Settings
from ingest.logging_utils import log_request
from ingest.rate_limiter import RateLimiter

RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}


class RetryableStatusError(Exception):
    def __init__(self, response: httpx.Response):
        super().__init__(f"Retryable status {response.status_code} for {response.request.url}")
        self.response = response


# Prefijos de namespace de la API (no son entidades en si mismos): las
# entidades reales que SportMonks factura para rate limiting son el segmento
# siguiente (fixtures, types, enrichments...).
_NAMESPACE_PREFIXES = {"football", "core", "my"}


def _entity_from_endpoint(endpoint: str) -> str:
    segments = [segment for segment in endpoint.strip("/").split("/") if segment]
    if segments and segments[0] in _NAMESPACE_PREFIXES and len(segments) > 1:
        segments = segments[1:]
    return segments[0] if segments else "unknown"


def _count_records(data: Any) -> int:
    if isinstance(data, dict) and isinstance(data.get("data"), list):
        return len(data["data"])
    if isinstance(data, dict) and "data" in data:
        return 1
    return 0


class SportMonksClient:
    def __init__(
        self,
        settings: Settings,
        rate_limiter: RateLimiter | None = None,
        clock=time.monotonic,
        retry_max_attempts: int = 5,
        retry_wait_min: float = 1.0,
        retry_wait_max: float = 30.0,
        budget=None,
    ):
        self._settings = settings
        self._http = httpx.Client(base_url=settings.base_url, timeout=30.0)
        self._rate_limiter = rate_limiter or RateLimiter()
        self._clock = clock
        self._retry_max_attempts = retry_max_attempts
        self._retry_wait_min = retry_wait_min
        self._retry_wait_max = retry_wait_max
        self._budget = budget

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> "SportMonksClient":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def get(self, endpoint: str, params: dict[str, Any] | None = None, use_cache: bool = True) -> dict[str, Any]:
        params = params or {}
        if use_cache:
            cached = read_cache(self._settings.cache_dir, endpoint, params)
            if cached is not None:
                log_request(
                    self._settings.log_path,
                    endpoint=endpoint,
                    params=params,
                    status=200,
                    n_records=_count_records(cached),
                    latency_ms=0.0,
                    cache_hit=True,
                )
                return cached

        if self._budget is not None:
            self._budget.check_time()
            self._budget.check_calls()

        entity = _entity_from_endpoint(endpoint)
        self._rate_limiter.before_request(entity)

        request_params = {**params, "api_token": self._settings.api_token}
        started = self._clock()
        response = self._get_with_retries(endpoint, request_params)
        if self._budget is not None:
            self._budget.record_call()
        latency_ms = (self._clock() - started) * 1000

        data = response.json()
        rate_info = data.get("rate_limit") if isinstance(data, dict) else None
        if rate_info:
            self._rate_limiter.update(
                entity,
                remaining=rate_info["remaining"],
                resets_in_seconds=rate_info["resets_in_seconds"],
            )

        write_cache(self._settings.cache_dir, endpoint, params, str(response.request.url), data)
        log_request(
            self._settings.log_path,
            endpoint=endpoint,
            params=params,
            status=response.status_code,
            n_records=_count_records(data),
            latency_ms=latency_ms,
            cache_hit=False,
        )
        return data

    def _get_with_retries(self, endpoint: str, request_params: dict[str, Any]) -> httpx.Response:
        @retry(
            # httpx.TransportError cubre ConnectError/ReadError/WriteError/
            # *Timeout -- errores de red a nivel de conexion (caidas de
            # internet, resets del host remoto), distintos de los status
            # HTTP retryables. Sin esto, un solo error de conexion tumbaba
            # toda una corrida de horas (confirmado en produccion: WinError
            # 10054, conexion cerrada por el host remoto).
            retry=retry_if_exception_type((RetryableStatusError, httpx.TransportError)),
            stop=stop_after_attempt(self._retry_max_attempts),
            wait=wait_exponential(multiplier=1, min=self._retry_wait_min, max=self._retry_wait_max),
            reraise=True,
        )
        def _do_request() -> httpx.Response:
            response = self._http.get(endpoint, params=request_params)
            if response.status_code in RETRYABLE_STATUS_CODES:
                raise RetryableStatusError(response)
            response.raise_for_status()
            return response

        return _do_request()
