"""Mercado de conteo (Fase 4, paso 3): probabilidad implicita
des-vigorizada de la cuota de cierre para mercados over/under de linea
multiple (corners `market_id=67` "Corners Over Under", tarjetas
`market_id=255` "Cards Over/Under") -- benchmark duro por linea, mismo
patron que `features/build_market_features.py` para 1X2.

Cada linea es un mercado de 2 vias (Over/Under): la des-vigorizacion
multiplicativa (`features/odds_devig.py`) es exacta para 2 resultados (no
hace falta Shin/Potencia -- esos metodos existen para capturar el sesgo
favorito-longshot en mercados de 3+ resultados, ver reports/17; con 2
resultados simetricos el metodo multiplicativo ya reparte el margen de
forma neutral).

Restringido a `fixtures_with_verified_odds`. Cierre = fila con
`latest_bookmaker_update` mas reciente por (fixture, bookmaker, linea,
lado) -- mismo criterio que el mercado 1X2.

Match de `market_description` (reports/28, reports/29): 1X2 nunca filtro
por `market_description`, solo normaliza `label` (`build_market_features.py`,
`LABEL_TO_OUTCOME`) -- eso deja afuera de este mercado over/under, por
default, a bookmakers que cotizan el MISMO `market_id` con otra
`market_description` (otro idioma: "Corners" en vez de "Corners Over
Under", "Number of Cards In Match" en vez de "Cards Over/Under", etc. --
verificado contra la base, ver reports/28 seccion 1 y reports/29 seccion 1).
`relaxed=True` aplica el MISMO criterio amplio que 1X2: no filtra
`market_description`, solo normaliza `label` a Over/Under en varios
idiomas (`normalize_over_under_label`). `relaxed=False` (default)
preserva el comportamiento historico exacto -- necesario para no alterar
en silencio los resultados ya publicados de scripts anteriores
(`scripts/phase3_*.py`, `scripts/phase4b_*.py`, reports/18/19/21/23/24/25)
que llaman a esta funcion con `market_description` exacta.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from features.odds_devig import devig_multiplicative

# Alias reconocidos de Over/Under en varios idiomas -- verificado contra la
# base (no asumido, ver reports/28 seccion 1 y reports/29 seccion 1): los
# bookmakers que no usan "Corners Over Under"/"Cards Over/Under" cotizan
# los mismos dos lados con `label` en portugues ("Mais de"/"Menos de"),
# frances ("Plus de"/"Moins de"), español ("Más de"/"Menos de") o sueco
# ("Över"/"Under"), siempre con la linea en la columna `total` (nunca
# codificada dentro del label mismo -- eso es una convencion DISTINTA,
# deliberadamente fuera de alcance, ver mas abajo).
OVER_ALIASES = {"over", "mais de", "plus de", "más de", "över"}
UNDER_ALIASES = {"under", "menos de", "moins de"}


def normalize_over_under_label(label: str) -> str | None:
    """Normaliza un `label` de odds a 'Over'/'Under' sin importar el
    idioma/bookmaker -- mismo principio que `LABEL_TO_OUTCOME` de
    `build_market_features.py`. Deliberadamente NO cubre labels que
    codifican la linea adentro del label mismo (p.ej. 'Over 10.0', '3.5 |
    Over', 'Exactly 9.0') -- esa es una convencion de mercado distinta
    (line-in-label en vez de columna `total`), no un simple problema de
    idioma, y 1X2 tampoco tiene ese caso (siempre usa la columna `value`)."""
    key = (label or "").strip().lower()
    if key in OVER_ALIASES:
        return "Over"
    if key in UNDER_ALIASES:
        return "Under"
    return None


@dataclass(frozen=True)
class CountMarketLineRow:
    fixture_id: int
    league_id: int
    line: float
    over_odds: float
    under_odds: float
    p_over: float
    n_bookmakers: int


def build_over_under_market_lines(
    conn,
    market_id: int,
    standard_lines: list[float],
    market_description: str | None = None,
    relaxed: bool = False,
) -> list[CountMarketLineRow]:
    """Lector unico de mercados over/under de linea multiple (corners,
    tarjetas) -- una sola consulta/agregacion, usada tanto por el backtest
    de sensibilidad (`scripts/reaudit29_bookmaker_sensitivity.py`) como por
    `scripts/generate_picks.py`, para que un cambio en el criterio de match
    se refleje IDENTICO en ambos (reports/29: "cualquier cambio en como se
    leen las cuotas debe aplicarse identico en el backtest y en picks").

    `relaxed=False` (default): reproduce EXACTO el comportamiento
    historico -- exige `market_description == market_description` y
    `label IN ('Over','Under')`. `relaxed=True`: ignora
    `market_description`, acepta cualquier `label` que normalice a
    Over/Under en varios idiomas (`normalize_over_under_label`).
    """
    if not relaxed and market_description is None:
        raise ValueError("market_description es obligatorio cuando relaxed=False")

    lines_set = set(standard_lines)
    if relaxed:
        rows = conn.execute(
            """
            SELECT o.fixture_id, f.league_id, o.bookmaker_id, o.label, o.total, o.value, o.latest_bookmaker_update
            FROM odds o
            JOIN fixtures_with_verified_odds f ON o.fixture_id = f.fixture_id AND f.has_verified_odds
            WHERE o.market_id = ? AND o.total IS NOT NULL
            """,
            [market_id],
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT o.fixture_id, f.league_id, o.bookmaker_id, o.label, o.total, o.value, o.latest_bookmaker_update
            FROM odds o
            JOIN fixtures_with_verified_odds f ON o.fixture_id = f.fixture_id AND f.has_verified_odds
            WHERE o.market_id = ? AND o.market_description = ? AND o.label IN ('Over', 'Under') AND o.total IS NOT NULL
            """,
            [market_id, market_description],
        ).fetchall()

    # closing por (fixture, bookmaker, linea, lado)
    latest: dict[tuple[int, int, float, str], tuple] = {}
    for fixture_id, league_id, bookmaker_id, label, total, value, updated_at in rows:
        try:
            line = float(total)
        except (TypeError, ValueError):
            continue
        if line not in lines_set or value is None:
            continue
        norm_label = normalize_over_under_label(label) if relaxed else label
        if norm_label not in ("Over", "Under"):
            continue
        key = (fixture_id, bookmaker_id, line, norm_label)
        existing = latest.get(key)
        if existing is None or (updated_at is not None and (existing[0] is None or updated_at > existing[0])):
            latest[key] = (updated_at, league_id, float(value))

    # agrupar por (fixture, linea, bookmaker): solo bookmakers con ambos lados
    by_fl_bookmaker: dict[tuple[int, float], dict[int, dict[str, float]]] = defaultdict(lambda: defaultdict(dict))
    league_by_fixture: dict[int, int] = {}
    for (fixture_id, bookmaker_id, line, label), (_updated_at, league_id, value) in latest.items():
        by_fl_bookmaker[(fixture_id, line)][bookmaker_id][label] = value
        league_by_fixture[fixture_id] = league_id

    output: list[CountMarketLineRow] = []
    for (fixture_id, line), by_bookmaker in by_fl_bookmaker.items():
        over_vals, under_vals = [], []
        for outcomes in by_bookmaker.values():
            if {"Over", "Under"} <= outcomes.keys():
                over_vals.append(outcomes["Over"])
                under_vals.append(outcomes["Under"])
        if not over_vals:
            continue
        n_bookmakers = len(over_vals)
        over_odds = sum(over_vals) / n_bookmakers
        under_odds = sum(under_vals) / n_bookmakers
        p_over, _p_under = devig_multiplicative([1.0 / over_odds, 1.0 / under_odds])
        output.append(
            CountMarketLineRow(
                fixture_id=fixture_id,
                league_id=league_by_fixture[fixture_id],
                line=line,
                over_odds=over_odds,
                under_odds=under_odds,
                p_over=p_over,
                n_bookmakers=n_bookmakers,
            )
        )
    return output
