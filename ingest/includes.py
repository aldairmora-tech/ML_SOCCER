from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import httpx

from ingest.http_client import SportMonksClient

# Confirmado empiricamente en Fase 1.1 (reports/01_suscripcion.md) contra el
# plan Growth + add-ons Odds/Historical Data, sin Predictions/xG/Premium
# Odds/Pressure. Regenerable via scripts/phase1_subscription.py, que ademas
# persiste data/processed/entitlements.json con el detalle completo.
DEFAULT_FORBIDDEN_INCLUDES = {"predictions", "xgfixture", "premiumodds", "pressure"}

# Confirmado en Fase 1.1: responden 200 pero NO forman parte del plan
# permanente Growth -- probable bonus de trial (vence 2026-09-19T20:36 UTC).
# PROHIBIDO por decision del usuario: no usar en ninguna feature de
# produccion. Ver README.md y tests/test_no_nonproductive_features.py.
# `weatherreport` se agrego en Fase 3 (probado contra el fixture 19713062:
# 200 con datos reales de clima) -- mismo patron exacto que matchfacts y
# predictedlineups: aparece en `my/enrichments` ("Access Weather") pero no
# es ninguno de los add-ons contratados (Euro Club Tournaments, Odds,
# Historical Data). Ver reports/01_suscripcion.md.
NON_PRODUCTIVE_INCLUDES = {"matchfacts", "predictedlineups", "weatherreport"}

_FORBIDDEN_INCLUDE_MESSAGE = re.compile(r"access to the '([\w.]+)' include", re.IGNORECASE)


def load_known_forbidden_includes(entitlements_path: Path | None = None) -> set[str]:
    forbidden = set(DEFAULT_FORBIDDEN_INCLUDES)
    if entitlements_path and entitlements_path.exists():
        data = json.loads(entitlements_path.read_text(encoding="utf-8"))
        forbidden |= {k.lower() for k, v in data.items() if v == "forbidden"}
    return forbidden


def get_with_safe_includes(
    client: SportMonksClient,
    endpoint: str,
    includes: list[str],
    params: dict[str, Any] | None = None,
    use_cache: bool = True,
    known_forbidden: set[str] | None = None,
) -> tuple[dict[str, Any], list[str]]:
    """Pide `endpoint` con la lista de includes mas amplia posible.

    Filtra primero los includes ya conocidos como prohibidos (Fase 1.1). Si
    la API igual devuelve 403 por un include que no conociamos, lo extrae
    del mensaje de error, lo quita, y reintenta -- en vez de que un solo
    include prohibido tire toda la respuesta (confirmado en Fase 1.3).
    Devuelve (respuesta, includes_finalmente_usados).
    """
    known_forbidden = known_forbidden or DEFAULT_FORBIDDEN_INCLUDES
    active = [inc for inc in includes if inc.split(".")[0].lower() not in known_forbidden]

    for _ in range(len(includes) + 1):
        include_str = ";".join(active)
        request_params = dict(params or {})
        if include_str:
            request_params["include"] = include_str
        try:
            response = client.get(endpoint, params=request_params, use_cache=use_cache)
            return response, active
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code != 403:
                raise
            match = _FORBIDDEN_INCLUDE_MESSAGE.search(exc.response.text)
            if not match:
                raise
            offending = match.group(1).split(".")[0].lower()
            before = len(active)
            active = [inc for inc in active if inc.split(".")[0].lower() != offending]
            if len(active) == before:
                raise  # no identificamos que quitar, evitar loop infinito
    raise RuntimeError(f"No se encontro una combinacion de includes valida para {endpoint}")
