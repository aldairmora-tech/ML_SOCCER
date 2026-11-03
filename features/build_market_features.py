"""Mercado (PROMPT~1.MD): probabilidad implicita des-vigorizada de la
cuota de cierre, por los 3 metodos de `features/odds_devig.py`. Sirve
tanto como FEATURE opcional (para el modelo) como BENCHMARK separado
(punto de comparacion "duro" -- batirlo consistentemente es dificil y no
se asume que se logre, PROMPT~1.MD).

Restringido a `fixtures_with_verified_odds` (la vista ya existente que
usa presencia REAL de filas en `odds`, nunca el flag `has_odds` de la API,
ver `ingest/db.py`) -- sin cobertura antes de 2017 (Fase 3,
`reports/10_sesgo_odds.md`, "pared temporal dura").

Sin riesgo de fuga temporal en el sentido de las demas familias: cada fila
es una transformacion PURA de la cuota de cierre de ESE partido, no
depende de ningun otro partido ni de historial -- no hay estado
cronologico que mutar. El riesgo de fuga aca es distinto (usar una cuota
post-cierre/liquidada en vez de la de cierre real) y se mitiga tomando,
por bookmaker y por lado, la fila con el `latest_bookmaker_update` mas
reciente ANTES del partido -- la ultima actualizacion capturada es la
cuota de cierre, no una posterior (el trial no ingiere odds in-play, que
es un recurso/entitlement separado, "Access inplay odds").

Mercado 1X2 (`market_id=1`, "Match Winner"/"Fulltime Result" -- mismo
`market_id`, dos nombres segun el bookmaker). Etiquetas normalizadas
cubren >99.99% de las filas reales (verificado contra la base: 1/X/2 y
Home/Draw/Away explican 7,441,957 de 7,442,880 filas de `market_id=1`) --
el resto (nombres de equipo como label, un artefacto de un puñado de
bookmakers) se descarta por bookmaker/fixture, no se intenta resolver
via join a `teams.name` por el volumen minusculo que representa.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from features.odds_devig import devig_multiplicative, devig_power, devig_shin

MATCH_WINNER_MARKET_ID = 1

LABEL_TO_OUTCOME = {
    "1": "home",
    "home": "home",
    "x": "draw",
    "draw": "draw",
    "empate": "draw",
    "tie": "draw",
    "match nul": "draw",
    "2": "away",
    "away": "away",
}


@dataclass(frozen=True)
class MarketFeatureRow:
    fixture_id: int
    league_id: int
    home_odds: float
    draw_odds: float
    away_odds: float
    home_prob_multiplicative: float
    draw_prob_multiplicative: float
    away_prob_multiplicative: float
    home_prob_shin: float
    draw_prob_shin: float
    away_prob_shin: float
    home_prob_power: float
    draw_prob_power: float
    away_prob_power: float
    n_bookmakers: int


def build_market_features(conn) -> list[MarketFeatureRow]:
    rows = conn.execute(
        """
        SELECT o.fixture_id, f.league_id, o.bookmaker_id, o.label, o.value, o.latest_bookmaker_update
        FROM odds o
        JOIN fixtures_with_verified_odds f ON o.fixture_id = f.fixture_id AND f.has_verified_odds
        WHERE o.market_id = ?
          AND (o.latest_bookmaker_update IS NULL OR o.latest_bookmaker_update < f.starting_at)
        """,
        [MATCH_WINNER_MARKET_ID],
    ).fetchall()

    # closing line por (fixture, bookmaker, outcome): la fila con el
    # latest_bookmaker_update mas reciente -- ya restringido arriba a filas
    # ANTES del arranque (hallazgo 2026-11-02: 596 fixtures ago-sep tenian
    # al menos una fila con latest_bookmaker_update posterior al kickoff,
    # que sin este filtro ganaba por ser "mas reciente" y filtraba
    # movimiento in-play/post-cierre a la feature de pre-partido).
    latest: dict[tuple[int, int, str], tuple] = {}
    for fixture_id, league_id, bookmaker_id, label, value, updated_at in rows:
        outcome = LABEL_TO_OUTCOME.get(label.strip().lower())
        if outcome is None or value is None:
            continue
        key = (fixture_id, bookmaker_id, outcome)
        existing = latest.get(key)
        if existing is None or (updated_at is not None and (existing[0] is None or updated_at > existing[0])):
            latest[key] = (updated_at, league_id, float(value))

    # agrupar por fixture: solo bookmakers que dieron los 3 lados
    by_fixture_bookmaker: dict[int, dict[int, dict[str, float]]] = defaultdict(lambda: defaultdict(dict))
    league_by_fixture: dict[int, int] = {}
    for (fixture_id, bookmaker_id, outcome), (_updated_at, league_id, value) in latest.items():
        by_fixture_bookmaker[fixture_id][bookmaker_id][outcome] = value
        league_by_fixture[fixture_id] = league_id

    output: list[MarketFeatureRow] = []
    for fixture_id, by_bookmaker in by_fixture_bookmaker.items():
        home_vals, draw_vals, away_vals = [], [], []
        for outcomes in by_bookmaker.values():
            if {"home", "draw", "away"} <= outcomes.keys():
                home_vals.append(outcomes["home"])
                draw_vals.append(outcomes["draw"])
                away_vals.append(outcomes["away"])
        if not home_vals:
            continue

        n_bookmakers = len(home_vals)
        home_odds = sum(home_vals) / n_bookmakers
        draw_odds = sum(draw_vals) / n_bookmakers
        away_odds = sum(away_vals) / n_bookmakers
        raw_probs = [1.0 / home_odds, 1.0 / draw_odds, 1.0 / away_odds]

        mult = devig_multiplicative(raw_probs)
        shin = devig_shin(raw_probs)
        power = devig_power(raw_probs)

        output.append(
            MarketFeatureRow(
                fixture_id=fixture_id,
                league_id=league_by_fixture[fixture_id],
                home_odds=home_odds,
                draw_odds=draw_odds,
                away_odds=away_odds,
                home_prob_multiplicative=mult[0],
                draw_prob_multiplicative=mult[1],
                away_prob_multiplicative=mult[2],
                home_prob_shin=shin[0],
                draw_prob_shin=shin[1],
                away_prob_shin=shin[2],
                home_prob_power=power[0],
                draw_prob_power=power[1],
                away_prob_power=power[2],
                n_bookmakers=n_bookmakers,
            )
        )

    return output
