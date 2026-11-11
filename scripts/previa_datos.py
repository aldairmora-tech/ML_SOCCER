"""Datos que una pata necesita antes del partido: historial del arbitro y cambios del XI.

Lo usan revisar_patas_voleta (en la manana) y revision_previa (cerca del inicio). Son
datos para decidir, no probabilidades. La tasa del arbitro ya entra al modelo de
tarjetas si estaba anunciado al predecir: no se debe sumar otra vez a la probabilidad.
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta

from features.referee import DEFAULT_REFEREE_HALF_LIFE_DAYS, referee_card_rate_feature
from features.temporal_window import TemporalHistory

CARD_EVENT_TYPE_IDS = (19, 20, 21)  # amarilla, roja y doble amarilla (features/targets.py)
LIMITE_MINUTO = 90  # las lineas se liquidan sin prorroga
VENTANA_RECIENTE_DIAS = 730
MUESTRA_MINIMA = 20
XI_PREVIOS = 8
XI_MINIMOS_NUCLEO = 5


# Medido en scripts/experiment_voleta_previa.py (T1): con la tasa del arbitro 0.25 tarjetas o mas sobre la
# media de su liga, el under rindio 4.2 puntos menos frente al mercado en 3 ventanas. No medido en UEFA.
UMBRAL_ARBITRO_ALTO = 0.25
MUESTRA_ARBITRO = 15.0


def referee_rate(target_rows, canonical_id: int, league_id: int | None, kickoff: datetime) -> dict:
    """Tasa del arbitro con el mismo metodo del modelo y del experimento: solo partidos previos, con decaimiento."""
    def history(rows) -> TemporalHistory:
        out = TemporalHistory(half_life_days=DEFAULT_REFEREE_HALF_LIFE_DAYS)
        for r in sorted(rows, key=lambda x: x.starting_at):
            out.add(r.starting_at, float(r.cards_total))
        return out

    past = [r for r in target_rows if r.starting_at < kickoff and not r.target_uncertain]
    own = history(r for r in past if r.referee_canonical_id == canonical_id).query_as_of(kickoff)
    league = history(r for r in past if r.league_id == league_id).query_as_of(kickoff)
    league_mean = league.ewma_mean if league.ewma_mean is not None else history(past).query_as_of(kickoff).ewma_mean
    league_mean = league_mean if league_mean is not None else 0.0
    rate = referee_card_rate_feature(
        referee_id=canonical_id, referee_effective_sample=own.effective_sample_size, referee_mean_cards=own.ewma_mean,
        league_mean_cards=league_mean, min_sample=MUESTRA_ARBITRO,
    )
    delta = rate - league_mean
    enough = own.effective_sample_size >= MUESTRA_ARBITRO
    return {"tasa": round(rate, 2), "tasa_liga": round(league_mean, 2), "diferencia_tasa": round(delta, 2),
            "muestra_efectiva": round(own.effective_sample_size, 1), "arbitro_alto": bool(enough and delta >= UMBRAL_ARBITRO_ALTO)}


def canonical_referee(conn, referee_id: int) -> tuple[int, str | None]:
    rows = conn.execute("SELECT COALESCE(canonical_referee_id, referee_id), name FROM referees WHERE referee_id = ?", [referee_id]).fetchall()
    return rows[0] if rows else (referee_id, None)


def _cards_query(where: str) -> str:
    """Tarjetas por partido. Exige algun evento en el partido: sin eventos no se sabe si hubo 0 tarjetas."""
    types = ",".join(map(str, CARD_EVENT_TYPE_IDS))
    return f"""
        SELECT f.fixture_id, COUNT(*) FILTER (WHERE e.type_id IN ({types}) AND e.minute <= {LIMITE_MINUTO}) AS tarjetas
        FROM fixtures f JOIN events e USING (fixture_id)
        WHERE f.home_goals IS NOT NULL AND f.starting_at < ? AND {where}
        GROUP BY f.fixture_id
    """


def referee_summary(conn, referee_id: int | None, league_id: int | None, kickoff: datetime, lineas: list[float], target_rows=None) -> dict:
    """Media de tarjetas del arbitro en los ultimos 2 anios, frente a la de su liga, y como salieron las lineas."""
    if referee_id is None:
        return {"anunciado": False, "referee_id": None, "nombre": None, "n": 0, "suficiente": False, "lineas": {}}
    canonical, name = canonical_referee(conn, referee_id)
    since = kickoff - timedelta(days=VENTANA_RECIENTE_DIAS)
    own = conn.execute(
        _cards_query("f.starting_at >= ? AND f.referee_id IN (SELECT referee_id FROM referees WHERE COALESCE(canonical_referee_id, referee_id) = ?)"),
        [kickoff, since, canonical],
    ).fetchall()
    values = [r[1] for r in own]
    league_mean = None
    if league_id is not None:
        rows = conn.execute(_cards_query("f.starting_at >= ? AND f.league_id = ?"), [kickoff, since, league_id]).fetchall()
        league_mean = round(sum(r[1] for r in rows) / len(rows), 2) if rows else None
    mean = round(sum(values) / len(values), 2) if values else None
    rate = referee_rate(target_rows, canonical, league_id, kickoff) if target_rows is not None else {}
    return {
        **rate, "anunciado": True, "referee_id": referee_id, "nombre": name, "n": len(values), "media": mean, "media_liga": league_mean,
        "diferencia": round(mean - league_mean, 2) if mean is not None and league_mean is not None else None,
        "suficiente": len(values) >= MUESTRA_MINIMA,
        "lineas": {str(line): round(sum(v < line for v in values) / len(values), 3) for line in lineas} if values else {},
    }


def team_recent_xis(conn, team_id: int, kickoff: datetime) -> list[dict]:
    """XI validos de los ultimos partidos del equipo antes del inicio, del mas reciente al mas antiguo."""
    fixtures = conn.execute(
        """
        SELECT f.fixture_id, f.starting_at FROM fixtures f JOIN lineup_quality q ON q.fixture_id = f.fixture_id AND q.team_id = ?
        WHERE q.lineup_confirmed_valid AND f.starting_at < ? ORDER BY f.starting_at DESC LIMIT ?
        """,
        [team_id, kickoff, XI_PREVIOS],
    ).fetchall()
    out = []
    for fixture_id, starting_at in fixtures:
        players = conn.execute("SELECT player_id, player_name FROM lineups WHERE fixture_id = ? AND team_id = ? AND type_id = 11", [fixture_id, team_id]).fetchall()
        out.append({"fixture_id": fixture_id, "fecha": starting_at, "jugadores": dict(players)})
    return out


def compare_xi(current: dict[int, str], recent: list[dict]) -> dict:
    """Cambios frente al partido anterior y ausentes entre los 11 mas usados. `current` es {player_id: nombre}."""
    if not recent:
        return {"cambios": None, "entran": [], "salen": [], "ausentes_nucleo": None, "nucleo_ausente": [], "xi_previos": 0}
    last = recent[0]["jugadores"]
    names = {pid: name for xi in reversed(recent) for pid, name in xi["jugadores"].items()}
    result = {
        "cambios": len(set(last) - set(current)),
        "entran": sorted(str(current[p]) for p in set(current) - set(last)),
        "salen": sorted(str(last[p]) for p in set(last) - set(current)),
        "ausentes_nucleo": None, "nucleo_ausente": [], "xi_previos": len(recent),
    }
    if len(recent) >= XI_MINIMOS_NUCLEO:
        counts = Counter(pid for xi in recent for pid in xi["jugadores"])
        core = [pid for pid, _ in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:11]]
        absent = [pid for pid in core if pid not in current]
        result["ausentes_nucleo"] = len(absent)
        result["nucleo_ausente"] = sorted(str(names[p]) for p in absent)
    return result
