"""Auditoria de salud del proyecto: datos, liquidacion, picks, modelos y repo.

Solo lectura: abre la base en read_only y no modifica nada fuera de los
reportes picks_log/SALUD_<fecha>.{json,md}. Cada corrida se compara con la
anterior para separar lo NUEVO de lo que ya se sabia.

Nacio de bugs reales que estuvieron semanas sin que nadie los viera: la API
cambio el formato de `scores` (goles inflados), sync_fixture_results guardaba
solo 3 tipos de estadistica (cobertura de tiros a 0%), un POST 0-0 liquidado
como derrota, cuotas con update posterior al inicio. Por eso cada dato se
cruza contra otra fuente en vez de mirar solo si hay filas.

Un chequeo que truena se reporta como hallazgo ALTO: una auditoria que se salta
algo en silencio es justo lo que este script existe para evitar.

Uso:
    python -m scripts.auditar_salud
    python -m scripts.auditar_salud --api       # compara una muestra y el calendario contra SportMonks
    python -m scripts.auditar_salud --tests     # corre tambien pytest
"""

from __future__ import annotations

import argparse
import ast
import json
import math
import re
import shutil
import subprocess
import sys
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import duckdb

REPO_ROOT = Path(__file__).resolve().parents[1]
DB_PATH = REPO_ROOT / "data" / "football.duckdb"
PICKS_LOG_DIR = REPO_ROOT / "picks_log"
ARTIFACTS_DIR = REPO_ROOT / "artifacts"
CONOCIDOS_PATH = REPO_ROOT / ".claude" / "skills" / "salud-proyecto" / "conocidos.json"

SEVERIDADES = ("CRITICO", "ALTO", "MEDIO", "INFO")
FINAL_STATES = ("FT", "FTP", "AET")
FINAL_SQL = "('FT','FTP','AET')"

CORNERS_TYPE_ID = 34
GOALS_TYPE_ID = 52
REDCARDS_TYPE_ID = 83
YELLOWCARDS_TYPE_ID = 84
SHOTS_TOTAL_TYPE_ID = 42
POSSESSION_TYPE_ID = 45

MARKET_1X2 = "1X2 (goles)"
MARKET_CORNERS = "Corners Over/Under"
MARKET_CARDS = "Cards Over/Under"

# Descripciones de `scores` conocidas. Una nueva es la senal temprana de que la
# API volvio a cambiar el formato, como paso con 2ND_HALF_ONLY en sept 2026.
SCORE_DESCRIPTIONS_CONOCIDAS = {
    "1ST_HALF", "2ND_HALF", "2ND_HALF_ONLY", "CURRENT", "ET", "ET_ONLY",
    "EXTRA_TIME", "EXTRA_TIME_ONLY", "PENALTY_SHOOTOUT", "PENALTIES", "AGGREGATED",
}

# Reparaciones de datos: un artefacto entrenado antes se entreno con datos malos.
# La hora es la del respaldo previo a reparar los goles (hora local).
# El tercer valor dice que modelos toca: los de ese mercado o con esas features.
# Sin filtro, cada reparacion marcaria como malos a modelos que no usan ese dato.
REPARACIONES_DATOS = {
    datetime(2026, 11, 2, 21, 34): ("reparacion de goles inflados (--repair-goals-since 2026-09-05)", None, ()),
    datetime(2026, 11, 4, 0, 49): ("backfill de alineaciones, eventos, arbitro y DTs (--repair-details-since 2026-09-01)", "cards", ("xi_", "referee_", "trailing")),
    datetime(2026, 11, 5, 0, 0): ("backfill de 1076 partidos ausentes del 5-sep al 27-oct, con estadisticas y detalles", None, ()),
}

# Requieren reports/66_expansion_decision.json, que no existe en el repo. Se
# separan para que un fallo nuevo no quede escondido entre estos.
TESTS_CON_DEUDA = {"tests/test_predict_cli_smoke.py"}

MAX_MUESTRA_EVIDENCIA = 12
DIAS_PARTIDOS_AUSENTES = 120
UMBRAL_PARTIDOS_AUSENTES_CRITICO = 20


@dataclass
class Hallazgo:
    id: str
    severidad: str
    area: str
    titulo: str
    detalle: str = ""
    evidencia: list | dict | None = None
    accion: str = ""
    estado: str = "nuevo"
    motivo_aceptado: str = ""


@dataclass
class Ctx:
    conn: duckdb.DuckDBPyConnection | None
    ahora: datetime  # UTC naive, igual que fixtures.starting_at
    hallazgos: list[Hallazgo] = field(default_factory=list)
    revisado: list[dict] = field(default_factory=list)

    def add(self, id: str, severidad: str, area: str, titulo: str, detalle: str = "", evidencia=None, accion: str = "") -> None:
        self.hallazgos.append(Hallazgo(id, severidad, area, titulo, detalle, evidencia, accion))

    def ok(self, area: str, nombre: str, metrica: str = "") -> None:
        self.revisado.append({"area": area, "chequeo": nombre, "metrica": metrica})

    def q(self, sql: str, params: list | None = None) -> list[tuple]:
        return self.conn.execute(sql, params or []).fetchall()


def muestra(items, n: int = MAX_MUESTRA_EVIDENCIA) -> list:
    return list(items)[:n]


# ---------------------------------------------------------------------------
# Logica pura (probada en tests/test_auditar_salud.py)
# ---------------------------------------------------------------------------

def pick_gana(pick: dict, resultado: dict) -> bool | None:
    """Recalcula el resultado de un pick sin usar settle_picks, para que un bug
    alli no se confirme a si mismo. None si faltan datos para decidir."""
    market, sel, linea = pick.get("market"), pick.get("seleccion"), pick.get("linea")
    if market == MARKET_1X2:
        hg, ag = resultado.get("home_goals"), resultado.get("away_goals")
        if hg is None or ag is None:
            return None
        real = "home" if hg > ag else "away" if hg < ag else "draw"
        return sel == real
    if market == MARKET_CORNERS:
        a, b = resultado.get("corners_home"), resultado.get("corners_away")
    elif market == MARKET_CARDS:
        a, b = resultado.get("cards_home"), resultado.get("cards_away")
    else:
        return None
    if a is None or b is None or linea is None:
        return None
    total = a + b
    return total > linea if str(sel).startswith("Over") else total < linea


def viola_reglas(pick: dict, league_id: int, overrides: dict, disable_1x2: bool) -> str | None:
    """Motivo por el que un pick no deberia existir con las reglas actuales."""
    regla = overrides.get(league_id, {})
    market, sel, linea = pick.get("market"), str(pick.get("seleccion")), pick.get("linea")
    if market in regla.get("exclude_markets", set()):
        return f"mercado excluido en liga {league_id}"
    if market == MARKET_1X2:
        if disable_1x2:
            return "DISABLE_1X2 activo"
        if sel in regla.get("exclude_1x2_sides", set()):
            return f"lado {sel} excluido en liga {league_id}"
    if market == MARKET_CARDS and sel.startswith("Over"):
        return "Cards solo Under"
    if market == MARKET_CARDS and regla.get("cards_lines_allowed") is not None and linea not in regla["cards_lines_allowed"]:
        return f"linea {linea} no permitida en liga {league_id}"
    if market == MARKET_CORNERS:
        lado = "over" if sel.startswith("Over") else "under"
        if lado in regla.get("exclude_corners_sides", set()):
            return f"corners {lado} excluido en liga {league_id}"
        if regla.get("corners_lines_allowed") is not None and linea not in regla["corners_lines_allowed"]:
            return f"linea {linea} no permitida en liga {league_id}"
    return None


def problemas_prediccion(pred: dict) -> list[str]:
    """Probabilidades imposibles en una prediccion: suman mal, salen de [0,1] o
    P(Over) sube con la linea."""
    out = []
    goles = pred.get("goals") or {}
    p1x2 = [goles.get(k) for k in ("p_home_win", "p_draw", "p_away_win")]
    if any(p is None for p in p1x2):
        out.append("goles sin 1X2")
    elif abs(sum(p1x2) - 1.0) > 0.01:
        out.append(f"1X2 suma {sum(p1x2):.3f}")
    for nombre in ("lambda_home", "lambda_away"):
        v = goles.get(nombre)
        if v is None or not 0.05 <= v <= 6:
            out.append(f"{nombre}={v}")
    for bloque in ("goals", "corners", "cards"):
        curva = (pred.get(bloque) or {}).get("total_over")
        if not curva:
            out.append(f"{bloque} sin total_over")
            continue
        puntos = sorted((float(k), v) for k, v in curva.items())
        if any(v is None or (isinstance(v, float) and math.isnan(v)) or not 0 <= v <= 1 for _, v in puntos):
            out.append(f"{bloque} con probabilidad invalida")
        elif any(b[1] > a[1] + 1e-9 for a, b in zip(puntos, puntos[1:])):
            out.append(f"{bloque} P(Over) no decrece con la linea")
    return out


def comparar_con_anterior(hallazgos: list[Hallazgo], ids_anteriores: set[str]) -> list[str]:
    """Marca cada hallazgo como nuevo/persistente; devuelve los ids resueltos."""
    actuales = set()
    for h in hallazgos:
        actuales.add(h.id)
        h.estado = "persistente" if h.id in ids_anteriores else "nuevo"
    return sorted(ids_anteriores - actuales)


def aplicar_conocidos(hallazgos: list[Hallazgo], conocidos: dict, hoy: date) -> list[str]:
    """Marca como aceptados los hallazgos justificados y vigentes. Sin fecha de
    revision o ya vencida, el hallazgo vuelve a contar: aceptar algo no debe
    silenciarlo para siempre. Devuelve las entradas vencidas."""
    vencidos = []
    for h in hallazgos:
        c = conocidos.get(h.id)
        if not c:
            continue
        revisar = c.get("revisar_el")
        if not revisar or date.fromisoformat(revisar) < hoy:
            vencidos.append(h.id)
            continue
        h.estado = "aceptado"
        h.motivo_aceptado = f"{c.get('motivo', '')} (revisar el {revisar})"
    return vencidos


# ---------------------------------------------------------------------------
# Datos
# ---------------------------------------------------------------------------

def chequear_frescura(ctx: Ctx, ligas: set[int]) -> None:
    area = "datos"
    ligas_sql = ",".join(map(str, sorted(ligas)))
    ultimo_final = ctx.q(f"SELECT max(starting_at) FROM fixtures WHERE state_short_name IN {FINAL_SQL}")[0][0]
    atraso = (ctx.ahora - ultimo_final).total_seconds() / 3600 if ultimo_final else None
    ctx.ok(area, "ultimo partido finalizado en la base", f"{ultimo_final} ({atraso:.0f} h)" if atraso is not None else "ninguno")
    if atraso is None or atraso > 72:
        ctx.add("datos.sync_detenido", "ALTO", area, "Hace mas de 3 dias que no entra un resultado",
                f"Ultimo partido finalizado: {ultimo_final}.", accion="Correr scripts.sync_fixture_results.")

    vencidos = ctx.q(
        f"""SELECT fixture_id, league_id, starting_at, state_short_name FROM fixtures
            WHERE state_short_name NOT IN {FINAL_SQL} AND state_short_name <> 'POST'
              AND starting_at < ? AND starting_at >= ? AND league_id IN ({ligas_sql})
            ORDER BY starting_at""",
        [ctx.ahora - timedelta(hours=6), ctx.ahora - timedelta(days=60)],
    )
    if vencidos:
        viejos = [r for r in vencidos if r[2] < ctx.ahora - timedelta(hours=36)]
        ctx.add("datos.partidos_sin_resultado", "ALTO" if viejos else "MEDIO", area,
                f"{len(vencidos)} partidos de produccion ya jugados siguen sin resultado ({len(viejos)} con mas de 36 h)",
                "Quedan fuera del entrenamiento, de la forma reciente y de la comparacion de liquidacion.",
                [[r[0], r[1], str(r[2]), r[3]] for r in muestra(vencidos)],
                "Correr scripts.sync_fixture_results para esas fechas.")
    else:
        ctx.ok(area, "partidos de produccion jugados con resultado", "0 pendientes")


def chequear_marcadores(ctx: Ctx) -> None:
    area = "datos"
    desde = ctx.ahora - timedelta(days=120)
    sin_goles = ctx.q(
        f"SELECT fixture_id, league_id, starting_at, state_short_name FROM fixtures "
        f"WHERE state_short_name IN {FINAL_SQL} AND (home_goals IS NULL OR away_goals IS NULL) AND starting_at >= ? ORDER BY 3 DESC",
        [desde],
    )
    if sin_goles:
        ctx.add("datos.final_sin_goles", "ALTO", area, f"{len(sin_goles)} partidos finalizados sin marcador (120 dias)",
                "", [[r[0], r[1], str(r[2]), r[3]] for r in muestra(sin_goles)], "Reparar con sync_fixture_results.")
    else:
        ctx.ok(area, "finalizados con marcador", "0 sin goles en 120 dias")

    raros = ctx.q(
        f"""SELECT fixture_id, league_id, starting_at, state_short_name, home_goals, away_goals FROM fixtures
            WHERE (home_goals < 0 OR away_goals < 0 OR home_goals + away_goals >= 13 OR home_team_id = away_team_id
                   OR (state_short_name NOT IN {FINAL_SQL} AND (home_goals > 0 OR away_goals > 0))
                   OR (state_short_name IN {FINAL_SQL} AND starting_at > ?))
              AND starting_at >= ? ORDER BY 3 DESC""",
        [ctx.ahora, ctx.ahora - timedelta(days=365)],
    )
    if raros:
        ctx.add("datos.marcadores_imposibles", "ALTO", area, f"{len(raros)} partidos con marcador o estado imposible (365 dias)",
                "Goles negativos, 13 o mas goles, equipo contra si mismo, goles sin estar finalizado, o finalizado en el futuro.",
                [[r[0], r[1], str(r[2]), r[3], r[4], r[5]] for r in muestra(raros)])
    else:
        ctx.ok(area, "marcadores posibles", "365 dias")

    # Cruce de dos fuentes: el marcador contra la estadistica GOALS. Es lo que
    # habria delatado los goles inflados el primer dia. AET y FTP quedan fuera
    # porque la estadistica puede incluir la prorroga.
    cruce = ctx.q(
        f"""WITH g AS (
              SELECT fixture_id,
                     max(value) FILTER (WHERE location='home') gh, max(value) FILTER (WHERE location='away') ga
              FROM fixture_statistics WHERE type_id = {GOALS_TYPE_ID} AND value_source='explicit' GROUP BY 1)
            SELECT f.fixture_id, f.league_id, f.starting_at, f.home_goals, f.away_goals, g.gh, g.ga
            FROM fixtures f JOIN g USING (fixture_id)
            WHERE f.state_short_name = 'FT' AND f.starting_at >= ?
              AND (f.home_goals <> g.gh OR f.away_goals <> g.ga) ORDER BY 3 DESC""",
        [desde],
    )
    total = ctx.q(
        f"""SELECT count(DISTINCT f.fixture_id) FROM fixtures f JOIN fixture_statistics s USING (fixture_id)
            WHERE s.type_id = {GOALS_TYPE_ID} AND s.value_source='explicit' AND f.state_short_name='FT' AND f.starting_at >= ?""",
        [desde],
    )[0][0]
    if cruce:
        sobran = sum(1 for r in cruce if None not in r[3:] and r[3] + r[4] > r[5] + r[6])
        ctx.add("datos.goles_vs_estadistica", "CRITICO" if len(cruce) >= 5 else "ALTO", area,
                f"Marcador distinto de la estadistica GOALS en {len(cruce)} de {total} partidos (120 dias)",
                f"En {sobran} el marcador guardado tiene mas goles que la estadistica. Los goles alimentan Dixon-Coles, Elo y la liquidacion de 1X2.",
                [[r[0], r[1], str(r[2]), f"marcador {r[3]}-{r[4]}", f"stat {r[5]}-{r[6]}"] for r in muestra(cruce)],
                "Verificar una muestra contra la API y reparar con --repair-goals-since si se confirma.")
    else:
        ctx.ok(area, "marcador vs estadistica GOALS", f"{total} partidos sin diferencias")

    # Goles del mes contra lo esperado para esa mezcla de ligas: compara cada
    # partido con la media de su liga en los 3 anios previos, asi una jornada de
    # ligas goleadoras no se confunde con datos inflados.
    filas = ctx.q(
        f"""WITH base AS (
              SELECT league_id, avg(home_goals + away_goals) media FROM fixtures
              WHERE state_short_name IN {FINAL_SQL} AND starting_at BETWEEN ? AND ? GROUP BY 1 HAVING count(*) >= 100),
            mes AS (
              SELECT strftime(f.starting_at, '%Y-%m') m, f.home_goals + f.away_goals goles, b.media
              FROM fixtures f JOIN base b USING (league_id)
              WHERE f.state_short_name IN {FINAL_SQL} AND f.home_goals IS NOT NULL AND f.starting_at >= ?)
            SELECT m, count(*), avg(goles), avg(media), var_samp(goles) FROM mes GROUP BY 1 ORDER BY 1""",
        [ctx.ahora - timedelta(days=365 * 3 + 150), ctx.ahora - timedelta(days=150), ctx.ahora - timedelta(days=150)],
    )
    raros = []
    for m, n, obs, esp, var in filas:
        if n < 50:
            continue
        z = (obs - esp) / math.sqrt((var or 2.9) / n)
        if z > 3.5:
            raros.append({"mes": m, "n": n, "goles_por_partido": round(obs, 2), "esperado_por_liga": round(esp, 2), "z": round(z, 1)})
    if raros:
        ctx.add("datos.goles_altos_para_la_liga", "ALTO" if len(cruce) >= 5 else "MEDIO", area, f"Goles por partido muy sobre lo esperado en {len(raros)} mes(es)",
                "Controla por liga. Con el marcador coincidiendo con la estadistica GOALS apunta a una racha real o a que falta parte de los partidos del mes, no a goles inflados.", raros,
                "Comparar contra la API una muestra de ese mes (--api).")
    else:
        ctx.ok(area, "goles por partido vs media de la liga", f"{len(filas)} meses")


def chequear_cobertura(ctx: Ctx, ligas: set[int]) -> None:
    """Cobertura mensual por fuente. Mirar el % y no solo si hay filas: tiros
    llego a 0/410 con corners sano, y nadie lo noto por dos meses."""
    area = "datos"
    ligas_sql = ",".join(map(str, sorted(ligas)))
    desde = (ctx.ahora - timedelta(days=330)).replace(day=1)
    meses = ctx.q(
        f"""SELECT strftime(starting_at,'%Y-%m'), count(*), avg((referee_id IS NOT NULL)::INT) FROM fixtures
            WHERE state_short_name IN {FINAL_SQL} AND league_id IN ({ligas_sql}) AND starting_at >= ? GROUP BY 1""",
        [desde],
    )
    tabla: dict[str, dict] = {m: {"n": n, "arbitro": ref} for m, n, ref in meses}

    def medir(nombre: str, sql: str) -> None:
        for m, cubiertos in ctx.q(sql, [desde]):
            if m in tabla:
                tabla[m][nombre] = cubiertos / tabla[m]["n"]

    base = f"FROM fixtures f JOIN {{}} USING (fixture_id) WHERE f.state_short_name IN {FINAL_SQL} AND f.league_id IN ({ligas_sql}) AND f.starting_at >= ?"
    mes = "strftime(f.starting_at,'%Y-%m')"
    for nombre, tipo in (("corners", CORNERS_TYPE_ID), ("amarillas", YELLOWCARDS_TYPE_ID), ("tiros", SHOTS_TOTAL_TYPE_ID), ("posesion", POSSESSION_TYPE_ID)):
        medir(nombre, f"SELECT {mes}, count(DISTINCT f.fixture_id) {base.format('fixture_statistics s')} AND s.type_id={tipo} AND s.value_source='explicit' GROUP BY 1")
    medir("eventos", f"SELECT {mes}, count(DISTINCT f.fixture_id) {base.format('events e')} GROUP BY 1")
    medir("alineaciones", f"SELECT {mes}, count(DISTINCT f.fixture_id) {base.format('lineups l')} GROUP BY 1")
    for nombre, market in (("cuotas_1x2", 1), ("cuotas_corners", 67), ("cuotas_tarjetas", 255)):
        medir(nombre, f"SELECT {mes}, count(DISTINCT f.fixture_id) {base.format('odds o')} AND o.market_id={market} GROUP BY 1")

    fuentes = ["arbitro", "corners", "amarillas", "tiros", "posesion", "eventos", "alineaciones", "cuotas_1x2", "cuotas_corners", "cuotas_tarjetas"]
    orden = sorted(m for m in tabla if tabla[m]["n"] >= 30)
    if len(orden) < 5:
        ctx.add("datos.cobertura_sin_base", "MEDIO", area, "Muy pocos meses para medir cobertura", f"Meses utiles: {orden}")
        return
    recientes, previos = orden[-3:], orden[:-3]
    caidas = []
    for fuente in fuentes:
        ref = sum(tabla[m].get(fuente, 0.0) for m in previos) / len(previos)
        for m in recientes:
            actual = tabla[m].get(fuente, 0.0)
            if ref >= 0.3 and actual <= ref - 0.2:
                caidas.append({"fuente": fuente, "mes": m, "partidos": tabla[m]["n"], "cobertura": round(actual, 3), "referencia": round(ref, 3)})
    if caidas:
        fuentes_caidas = sorted({c["fuente"] for c in caidas})
        ctx.add("datos.cobertura_caida", "ALTO", area, f"Cobertura caida en: {', '.join(fuentes_caidas)}",
                f"Comparado con el promedio de {previos[0]} a {previos[-1]}. Una feature sin datos recientes cae a su valor por defecto sin dar error.",
                caidas, "Ver si la feature se usa en produccion y si el pipeline dejo de guardar esa fuente.")
    else:
        ctx.ok(area, "cobertura mensual por fuente", f"{len(fuentes)} fuentes, {len(orden)} meses")
    ctx.ok(area, "tabla de cobertura", json.dumps({m: {k: round(v, 2) if isinstance(v, float) else v for k, v in tabla[m].items()} for m in orden[-4:]}))


def chequear_estadisticas(ctx: Ctx) -> None:
    area = "datos"
    desde = ctx.ahora - timedelta(days=120)
    dup = ctx.q("SELECT count(*) FROM (SELECT 1 FROM fixture_statistics GROUP BY fixture_id, type_id, location HAVING count(*) > 1)")[0][0]
    if dup:
        ctx.add("datos.estadisticas_duplicadas", "ALTO", area, f"{dup} estadisticas duplicadas (mismo partido, tipo y lado)",
                "Sumar por partido contaria doble corners o tarjetas.")
    else:
        ctx.ok(area, "estadisticas sin duplicados", "tabla completa")

    absurdos = ctx.q(
        f"""SELECT s.fixture_id, s.type_id, s.location, s.value FROM fixture_statistics s JOIN fixtures f USING (fixture_id)
            WHERE f.starting_at >= ? AND (s.value < 0 OR (s.type_id={CORNERS_TYPE_ID} AND s.value > 30)
                  OR (s.type_id={YELLOWCARDS_TYPE_ID} AND s.value > 12) OR (s.type_id={REDCARDS_TYPE_ID} AND s.value > 5)
                  OR (s.type_id={SHOTS_TOTAL_TYPE_ID} AND s.value > 60))""",
        [desde],
    )
    posesion = ctx.q(
        f"""SELECT s.fixture_id, sum(s.value) FROM fixture_statistics s JOIN fixtures f USING (fixture_id)
            WHERE f.starting_at >= ? AND s.type_id={POSSESSION_TYPE_ID} AND s.value_source='explicit'
            GROUP BY 1 HAVING count(*) = 2 AND abs(sum(s.value) - 100) > 3""",
        [desde],
    )
    if absurdos or posesion:
        ctx.add("datos.estadisticas_absurdas", "MEDIO", area, f"{len(absurdos)} estadisticas fuera de rango y {len(posesion)} posesiones que no suman 100 (120 dias)",
                "", {"fuera_de_rango": [list(r) for r in muestra(absurdos)], "posesion": [list(r) for r in muestra(posesion)]})
    else:
        ctx.ok(area, "estadisticas en rango", "120 dias")

    duplicados = ctx.q(
        """SELECT a.fixture_id, b.fixture_id, a.league_id, b.league_id, a.starting_at, b.starting_at
           FROM fixtures a JOIN fixtures b ON a.home_team_id = b.home_team_id AND a.away_team_id = b.away_team_id
             AND a.fixture_id < b.fixture_id AND abs(date_diff('hour', a.starting_at, b.starting_at)) < 48
           WHERE a.starting_at >= ?""",
        [ctx.ahora - timedelta(days=365)],
    )
    if duplicados:
        ctx.add("datos.partidos_duplicados", "MEDIO", area, f"{len(duplicados)} pares de partidos con los mismos equipos y local en menos de 48 h (365 dias)",
                "Pueden ser reprogramaciones, otra competicion o duplicados reales. Un duplicado cuenta doble en la forma reciente y en Elo.",
                [[r[0], r[1], r[2], r[3], str(r[4]), str(r[5])] for r in muestra(duplicados)])
    else:
        ctx.ok(area, "partidos sin duplicar", "365 dias")

    huerfanos = ctx.q(
        """SELECT count(*) FILTER (WHERE h.team_id IS NULL OR a.team_id IS NULL), count(*) FILTER (WHERE l.league_id IS NULL)
           FROM fixtures f LEFT JOIN teams h ON f.home_team_id = h.team_id LEFT JOIN teams a ON f.away_team_id = a.team_id
           LEFT JOIN leagues l ON f.league_id = l.league_id WHERE f.starting_at >= ?""",
        [ctx.ahora - timedelta(days=365)],
    )[0]
    if any(huerfanos):
        ctx.add("datos.referencias_rotas", "MEDIO", area, f"Partidos sin equipo ({huerfanos[0]}) o sin liga ({huerfanos[1]}) en sus tablas (365 dias)",
                "Afecta a los nombres de los reportes y a los joins por equipo.")
    else:
        ctx.ok(area, "equipos y ligas referenciados", "365 dias")


def chequear_cuotas(ctx: Ctx, ligas: set[int], bookmaker_id: int | None) -> None:
    area = "cuotas"
    desde = ctx.ahora - timedelta(days=30)
    ligas_sql = ",".join(map(str, sorted(ligas)))
    malas = ctx.q(
        """SELECT o.bookmaker_id, o.market_id, count(*), min(o.value), max(o.value), any_value(o.fixture_id)
           FROM odds o JOIN fixtures f USING (fixture_id)
           WHERE f.starting_at >= ? AND (o.value <= 1.0 OR o.value > 1000 OR o.value IS NULL) GROUP BY 1, 2 ORDER BY 3 DESC""",
        [desde],
    )
    usadas = sum(r[2] for r in malas if r[1] in (1, 67, 255))
    if malas:
        ctx.add("cuotas.imposibles", "ALTO" if usadas else "MEDIO", area, f"{sum(r[2] for r in malas)} cuotas imposibles en 30 dias ({usadas} en mercados de produccion)",
                "Cuota <= 1, > 1000 o nula. Entran al promedio entre casas (`avg(value)`) y pueden sesgar n_bookmakers.",
                [{"bookmaker": r[0], "market": r[1], "n": r[2], "min": r[3], "max": r[4], "ejemplo": r[5]} for r in muestra(malas)])
    else:
        ctx.ok(area, "cuotas en rango", "30 dias")

    lookahead = ctx.q(
        """SELECT o.market_id, count(*), count(DISTINCT o.fixture_id), any_value(o.fixture_id)
           FROM odds o JOIN fixtures f USING (fixture_id)
           WHERE f.starting_at >= ? AND o.market_id IN (1, 67, 255) AND o.latest_bookmaker_update >= f.starting_at GROUP BY 1""",
        [desde],
    )
    if lookahead:
        ctx.add("cuotas.posteriores_al_inicio", "ALTO", area,
                f"Cuotas actualizadas despues del inicio en {sum(r[2] for r in lookahead)} partido-mercado (30 dias)",
                "Producen fuga si un backtest o feature no filtra por `latest_bookmaker_update < starting_at`, y picks jugados a precio en vivo.",
                [{"market": r[0], "cuotas": r[1], "partidos": r[2], "ejemplo": r[3]} for r in lookahead])
    else:
        ctx.ok(area, "sin cuotas posteriores al inicio", "30 dias, mercados 1/67/255")

    margen = ctx.q(
        f"""WITH m AS (
              SELECT o.fixture_id, o.bookmaker_id, sum(1.0 / o.value) sobre, count(*) n
              FROM odds o JOIN fixtures f USING (fixture_id)
              WHERE f.starting_at >= ? AND f.league_id IN ({ligas_sql}) AND o.market_id = 1 AND o.label IN ('Home','Draw','Away') AND o.value > 1
              GROUP BY 1, 2 HAVING count(*) = 3)
            SELECT bookmaker_id, count(*), count(*) FILTER (WHERE sobre < 0.99 OR sobre > 1.30), any_value(fixture_id) FILTER (WHERE sobre < 0.99 OR sobre > 1.30)
            FROM m GROUP BY 1 HAVING count(*) >= 20 ORDER BY 3 DESC""",
        [desde],
    )
    raros = [r for r in margen if r[2] / r[1] > 0.1]
    if raros:
        ctx.add("cuotas.margen_raro", "MEDIO", area, f"{len(raros)} casas con margen 1X2 fuera de 0.99-1.30 en mas del 10% de partidos",
                "Suele indicar cuotas de distintos momentos mezcladas o etiquetas cambiadas.",
                [{"bookmaker": r[0], "partidos": r[1], "fuera_de_rango": r[2], "ejemplo": r[3]} for r in muestra(raros)])
    else:
        ctx.ok(area, "margen 1X2 por casa", f"{len(margen)} casas")

    if bookmaker_id is not None:
        cobertura = ctx.q(
            f"""SELECT o.market_id, count(DISTINCT o.fixture_id), count(DISTINCT o.fixture_id) FILTER (WHERE o.bookmaker_id = ?)
                FROM odds o JOIN fixtures f USING (fixture_id)
                WHERE f.starting_at >= ? AND f.league_id IN ({ligas_sql}) AND o.market_id IN (67, 255) GROUP BY 1""",
            [bookmaker_id, desde],
        )
        bajas = [r for r in cobertura if r[1] >= 20 and r[2] / r[1] < 0.5]
        if bajas:
            ctx.add("cuotas.casa_de_produccion_sin_cubrir", "MEDIO", area, f"La casa de produccion ({bookmaker_id}) cotiza menos de la mitad de los partidos con cuota",
                    "Menos picks de los que el modelo encontraria.", [{"market": r[0], "partidos": r[1], "con_casa": r[2]} for r in bajas])
        else:
            ctx.ok(area, f"cobertura de la casa {bookmaker_id}", str([(r[0], r[2], r[1]) for r in cobertura]))


# ---------------------------------------------------------------------------
# Liquidacion y picks
# ---------------------------------------------------------------------------

def cargar_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def fechas_de(patron: str) -> dict[str, Path]:
    salida = {}
    for p in PICKS_LOG_DIR.glob(patron):
        m = re.fullmatch(patron.replace("*", r"(\d{4}-\d{2}-\d{2})"), p.name)
        if m:
            salida[m.group(1)] = p
    return dict(sorted(salida.items()))


def resultados_db(ctx: Ctx, fixture_ids: set[int]) -> dict[int, dict]:
    if not fixture_ids:
        return {}
    ctx.conn.execute("CREATE OR REPLACE TEMP TABLE _ids (fixture_id BIGINT)")
    ctx.conn.executemany("INSERT INTO _ids VALUES (?)", [[i] for i in fixture_ids])
    filas = ctx.q(
        f"""SELECT f.fixture_id, f.league_id, f.starting_at, f.state_short_name, f.home_goals, f.away_goals,
                   sum(s.value) FILTER (WHERE s.type_id={CORNERS_TYPE_ID} AND s.location='home'),
                   sum(s.value) FILTER (WHERE s.type_id={CORNERS_TYPE_ID} AND s.location='away'),
                   sum(s.value) FILTER (WHERE s.type_id IN ({REDCARDS_TYPE_ID},{YELLOWCARDS_TYPE_ID}) AND s.location='home'),
                   sum(s.value) FILTER (WHERE s.type_id IN ({REDCARDS_TYPE_ID},{YELLOWCARDS_TYPE_ID}) AND s.location='away')
            FROM _ids JOIN fixtures f USING (fixture_id)
            LEFT JOIN fixture_statistics s ON s.fixture_id = f.fixture_id AND s.type_id IN ({CORNERS_TYPE_ID},{REDCARDS_TYPE_ID},{YELLOWCARDS_TYPE_ID})
            GROUP BY 1,2,3,4,5,6"""
    )
    return {
        r[0]: {"league_id": r[1], "starting_at": r[2], "state": r[3], "home_goals": r[4], "away_goals": r[5],
               "corners_home": r[6], "corners_away": r[7], "cards_home": r[8], "cards_away": r[9]}
        for r in filas
    }


def chequear_liquidacion(ctx: Ctx) -> None:
    area = "liquidacion"
    picks_f, settle_f = fechas_de("picks_*.json"), fechas_de("settlement_*.json")
    hoy = ctx.ahora.date()

    sin_liquidar = [d for d in picks_f if d not in settle_f and date.fromisoformat(d) < hoy - timedelta(days=1)]
    if sin_liquidar:
        ctx.add("liquidacion.fechas_sin_liquidar", "ALTO", area, f"{len(sin_liquidar)} fechas con picks y sin liquidacion", "", sin_liquidar,
                "Correr scripts.settle_picks --date para cada fecha.")
    sin_picks = [d for d in settle_f if d not in picks_f]
    if sin_picks:
        ctx.add("liquidacion.liquidacion_sin_picks", "INFO", area, f"{len(sin_picks)} liquidaciones sin archivo de picks", "No se puede comparar lo apostado contra lo liquidado en esas fechas.", sin_picks)

    settlements = {d: cargar_json(p) for d, p in settle_f.items()}
    ids = {sp["fixture_id"] for s in settlements.values() for sp in s.get("settled_picks", [])}
    ids |= {i for s in settlements.values() for i in (s.get("pending_fixtures") or []) if isinstance(i, int)}
    db = resultados_db(ctx, ids)

    mal_gano, mal_profit, vs_db, no_final, resumen_mal, pendientes_viejos, sin_fixture = [], [], [], [], [], [], []
    total_picks = 0
    for d, s in settlements.items():
        settled = s.get("settled_picks", [])
        total_picks += len(settled)
        wins = sum(1 for sp in settled if sp.get("gano"))
        profit = sum(sp.get("profit", 0) for sp in settled)
        if s.get("n_settled") != len(settled) or s.get("n_wins") != wins or abs((s.get("total_profit") or 0) - profit) > 1e-6:
            resumen_mal.append({"fecha": d, "n_settled": s.get("n_settled"), "reales": len(settled), "n_wins": s.get("n_wins"), "wins": wins,
                                "total_profit": s.get("total_profit"), "profit": round(profit, 4)})
        # Un POST pendiente esta bien: no se jugo y no debe liquidarse.
        pendientes = [i for i in (s.get("pending_fixtures") or []) if (db.get(i) or {}).get("state") != "POST"]
        if pendientes and date.fromisoformat(d) < hoy - timedelta(days=2):
            pendientes_viejos.append({"fecha": d, "pendientes": muestra(pendientes, 6)})
        for sp in settled:
            fid = sp["fixture_id"]
            guardado = sp.get("resultado_real") or {}
            ganaria = pick_gana(sp, guardado)
            if ganaria is not None and ganaria != sp.get("gano"):
                mal_gano.append([d, fid, sp.get("market"), sp.get("seleccion"), sp.get("gano")])
            esperado = (sp["cuota"] - 1.0) if sp.get("gano") else -1.0
            if abs(sp.get("profit", 0) - esperado * sp.get("stake", 1.0)) > 1e-6:
                mal_profit.append([d, fid, sp.get("profit"), esperado])
            fila = db.get(fid)
            if fila is None:
                sin_fixture.append([d, fid])
                continue
            if fila["state"] not in FINAL_STATES:
                # NS reciente: la liquidacion leyo la API y la base aun no sincroniza
                # (eso ya lo reporta datos.partidos_sin_resultado).
                reciente = fila["starting_at"] >= ctx.ahora - timedelta(hours=72)
                if fila["state"] != "NS" or not reciente:
                    no_final.append([d, fid, fila["state"], sp.get("market"), sp.get("gano")])
                continue
            difiere = [c for c in ("home_goals", "away_goals", "corners_home", "corners_away", "cards_home", "cards_away")
                       if guardado.get(c) is not None and fila[c] is not None and guardado[c] != fila[c]]
            if difiere:
                cambia = pick_gana(sp, fila) != sp.get("gano") and pick_gana(sp, fila) is not None
                vs_db.append({"fecha": d, "fixture_id": fid, "mercado": sp.get("market"), "campos": {c: [guardado[c], fila[c]] for c in difiere}, "cambia_resultado": cambia})

    if mal_gano:
        ctx.add("liquidacion.gano_incorrecto", "CRITICO", area, f"{len(mal_gano)} picks con 'gano' que no coincide con su propio resultado", "", muestra(mal_gano), "Revisar settle_picks y reliquidar esas fechas.")
    if mal_profit:
        ctx.add("liquidacion.profit_incorrecto", "CRITICO", area, f"{len(mal_profit)} picks con profit que no cuadra con la cuota", "", muestra(mal_profit))
    if no_final:
        ctx.add("liquidacion.partido_no_finalizado", "CRITICO", area, f"{len(no_final)} picks liquidados sobre partidos que la base no tiene como finalizados",
                "Es el patron del POST 0-0 liquidado como derrota, o la base esta atrasada frente a la liquidacion.", muestra(no_final),
                "Comparar el estado contra la API; si no termino, reliquidar. Si termino, sincronizar la base.")
    if resumen_mal:
        ctx.add("liquidacion.resumen_descuadrado", "ALTO", area, f"{len(resumen_mal)} liquidaciones con totales que no cuadran con sus picks", "", muestra(resumen_mal))
    if pendientes_viejos:
        ctx.add("liquidacion.pendientes_viejos", "MEDIO", area, f"{len(pendientes_viejos)} fechas con partidos pendientes hace mas de 2 dias",
                "Suspendidos o resultado no disponible: quedan fuera del ROI.", muestra(pendientes_viejos), "Reintentar settle_picks o confirmar que no se jugaron.")
    if sin_fixture:
        ctx.add("liquidacion.partido_fuera_de_la_base", "MEDIO", area, f"{len(sin_fixture)} picks liquidados sobre partidos que no estan en fixtures", "", muestra(sin_fixture))
    if vs_db:
        cambian = [v for v in vs_db if v["cambia_resultado"]]
        ctx.add("liquidacion.distinto_a_la_base", "CRITICO" if cambian else "MEDIO", area,
                f"{len(vs_db)} de {total_picks} picks liquidados con un resultado distinto al de la base ({len(cambian)} cambiarian ganado/perdido)",
                "La API y la base no coinciden: una de las dos alimenta mal el ROI o el entrenamiento.", muestra(cambian or vs_db), "Decidir cual es la correcta con la API antes de reliquidar.")
    if not any((mal_gano, mal_profit, no_final, vs_db)):
        ctx.ok(area, "picks liquidados recalculados y cruzados con la base", f"{total_picks} picks")

    # Resumen de rendimiento: si queda atrasado se decide con un ROI viejo.
    resumen_path = PICKS_LOG_DIR / "performance_summary.json"
    if resumen_path.exists():
        resumen = cargar_json(resumen_path)
        faltan = sorted(set(settle_f) - set(resumen.get("dates", [])))
        n_real = sum(len(s.get("settled_picks", [])) for d, s in settlements.items() if d in resumen.get("dates", []))
        n_resumen = (resumen.get("overall") or {}).get("n")
        if faltan or n_real != n_resumen:
            ctx.add("liquidacion.resumen_atrasado", "MEDIO", area, f"performance_summary.json atrasado: faltan {len(faltan)} fechas; {n_resumen} picks en el resumen y {n_real} en sus fechas",
                    "", faltan, "Correr scripts.analyze_settlement_history.")
        else:
            ctx.ok(area, "performance_summary al dia", f"{n_resumen} picks")
    else:
        ctx.add("liquidacion.sin_resumen", "MEDIO", area, "No existe picks_log/performance_summary.json")

    ultimo = max(picks_f) if picks_f else None
    if ultimo and date.fromisoformat(ultimo) < hoy - timedelta(days=2):
        ctx.add("picks.sin_picks_recientes", "MEDIO", "picks", f"El ultimo archivo de picks es de {ultimo}", "El pipeline diario puede estar parado.")
    if picks_f:
        inicio = date.fromisoformat(min(picks_f))
        huecos = [str(inicio + timedelta(days=i)) for i in range((hoy - inicio).days) if str(inicio + timedelta(days=i)) not in picks_f]
        if huecos:
            ctx.add("picks.dias_sin_archivo", "INFO", "picks", f"{len(huecos)} dias sin archivo de picks desde {inicio}", "Puede ser un dia sin partidos o una corrida que no se hizo.", huecos)


def chequear_calibracion(ctx: Ctx) -> None:
    """Aciertos reales contra los esperados por el modelo. Elegir picks con EV>0
    ya infla un poco p_modelo, por eso el umbral es exigente."""
    grupos: dict[str, list[tuple[float, bool, float]]] = defaultdict(list)
    for d, p in fechas_de("settlement_*.json").items():
        for sp in cargar_json(p).get("settled_picks", []):
            if sp.get("p_modelo") is not None:
                fila = (sp["p_modelo"], bool(sp.get("gano")), 1 / sp["cuota"])
                grupos[sp["market"]].append(fila)
                grupos["TOTAL"].append(fila)
    filas = []
    for market, items in grupos.items():
        esperado = sum(x[0] for x in items)
        var = sum(x[0] * (1 - x[0]) for x in items)
        real = sum(x[1] for x in items)
        z = (real - esperado) / math.sqrt(var) if var else 0.0
        filas.append({"mercado": market, "n": len(items), "aciertos": real, "esperados": round(esperado, 1),
                      "implicitos_cuota": round(sum(x[2] for x in items), 1), "z": round(z, 2)})
    malas = [f for f in filas if f["n"] >= 30 and f["z"] < -3]
    if malas:
        ctx.add("picks.calibracion_rota", "ALTO", "picks", f"Aciertos muy por debajo de lo esperado en {len(malas)} mercado(s)",
                "z < -3 entre aciertos reales y la suma de p_modelo. Parte es sesgo de seleccion, pero una caida asi merece revisar el modelo.", malas)
    ctx.ok("picks", "aciertos reales vs p_modelo", json.dumps(filas, ensure_ascii=False))


def chequear_picks(ctx: Ctx, overrides: dict | None, disable_1x2: bool) -> None:
    area = "picks"
    picks_f = fechas_de("picks_*.json")
    hoy = ctx.ahora.date()
    recientes = {d: p for d, p in picks_f.items() if date.fromisoformat(d) >= hoy - timedelta(days=7)}
    ev_mal, valores_mal, reglas_mal, despues_inicio, repetidos = [], [], [], [], []
    # Un pick anterior al ultimo cambio de reglas no las viola: se genero con otras.
    reglas_desde = datetime.fromtimestamp((REPO_ROOT / "scripts" / "generate_picks_per_league.py").stat().st_mtime)
    desfase = datetime.now().astimezone().utcoffset() or timedelta()
    n = 0
    archivos = {d: cargar_json(p) for d, p in recientes.items()}
    ids = {pk["fixture_id"] for a in archivos.values() for pk in a.get("picks", [])}
    db = resultados_db(ctx, ids)
    for d, a in archivos.items():
        generado = datetime.fromisoformat(a["generated_at"]) - desfase if a.get("generated_at") else None
        vistos = Counter()
        for pk in a.get("picks", []):
            n += 1
            fid = pk["fixture_id"]
            p, cuota, ev = pk.get("p_modelo"), pk.get("cuota"), pk.get("ev")
            if p is None or cuota is None or not 0 < p < 1 or cuota <= 1:
                valores_mal.append([d, fid, p, cuota])
            elif ev is None or abs(p * cuota - 1 - ev) > 1e-6 or ev <= 0:
                ev_mal.append([d, fid, pk.get("seleccion"), ev])
            vistos[(fid, pk.get("market"), pk.get("seleccion"))] += 1
            fila = db.get(fid)
            if fila and overrides is not None and a.get("generated_at") and datetime.fromisoformat(a["generated_at"]) >= reglas_desde:
                motivo = viola_reglas(pk, fila["league_id"], overrides, disable_1x2)
                if motivo:
                    reglas_mal.append([d, fid, pk.get("market"), pk.get("seleccion"), motivo])
            if fila and generado and fila["starting_at"] and generado >= fila["starting_at"]:
                despues_inicio.append([d, fid, str(generado)[:16], str(fila["starting_at"])[:16]])
        repetidos += [[d, *k] for k, c in vistos.items() if c > 1]
    if despues_inicio:
        ctx.add("picks.generado_tras_inicio", "ALTO", area, f"{len(despues_inicio)} picks generados despues del inicio del partido (7 dias)",
                "No son apostables y la cuota puede tener informacion del partido. Horas en UTC.", muestra(despues_inicio),
                "Excluirlos del ROI y revisar a que hora corre generate_picks.")
    if valores_mal:
        ctx.add("picks.valores_invalidos", "CRITICO", area, f"{len(valores_mal)} picks con probabilidad o cuota invalida (7 dias)", "", muestra(valores_mal))
    if ev_mal:
        ctx.add("picks.ev_incorrecto", "ALTO", area, f"{len(ev_mal)} picks con EV incoherente o no positivo (7 dias)", "", muestra(ev_mal))
    if reglas_mal:
        ctx.add("picks.fuera_de_reglas", "ALTO", area, f"{len(reglas_mal)} picks recientes que las reglas actuales de produccion no permiten",
                "Se generaron despues del ultimo cambio de reglas, asi que la seleccion no se esta aplicando.", muestra(reglas_mal))
    if repetidos:
        ctx.add("picks.repetidos", "MEDIO", area, f"{len(repetidos)} picks repetidos en un mismo archivo", "Cuentan doble en el ROI.", muestra(repetidos))
    if not any((despues_inicio, valores_mal, ev_mal, reglas_mal, repetidos)):
        ctx.ok(area, "picks recientes coherentes", f"{n} picks en 7 dias")

    pred_f = fechas_de("predictions_*.json")
    malas, total, sin_arbitro, huellas = [], 0, 0, Counter()
    for d, p in pred_f.items():
        if date.fromisoformat(d) < hoy - timedelta(days=7):
            continue
        for fila in cargar_json(p):
            pred = fila.get("pred")
            if not pred:
                continue
            total += 1
            sin_arbitro += fila.get("referee_id") is None
            problemas = problemas_prediccion(pred)
            if problemas:
                malas.append([d, fila.get("fixture_id"), problemas])
            g = pred.get("goals") or {}
            huellas[(fila.get("home_name"), fila.get("away_name"), d, g.get("lambda_home"))] += 1
            huellas[("lambda", g.get("lambda_home"), g.get("lambda_away"))] += 1
    if malas:
        ctx.add("modelos.predicciones_imposibles", "ALTO", "modelos", f"{len(malas)} predicciones con probabilidades imposibles de {total} (7 dias)", "", muestra(malas))
    elif total:
        ctx.ok("modelos", "predicciones coherentes", f"{total} predicciones en 7 dias")
    iguales = [k for k, c in huellas.items() if k[0] == "lambda" and k[1] is not None and c > 1]
    if iguales:
        ctx.add("modelos.predicciones_identicas", "MEDIO", "modelos", f"{len(iguales)} valores de lambda identicos entre predicciones distintas (7 dias)",
                "Puede ser el mismo partido en dos archivos, o un valor por defecto cuando falta historia.", [list(k[1:]) for k in muestra(iguales)])
    if total and sin_arbitro / total > 0.4:
        ctx.add("datos.sin_arbitro_en_vivo", "MEDIO", "datos", f"{sin_arbitro} de {total} predicciones recientes sin arbitro",
                "El modelo de tarjetas usa el valor por defecto en esos partidos.", accion="Reingestar cerca del inicio del partido.")


def chequear_voletas(ctx: Ctx) -> None:
    area = "voletas"
    voletas, liquidadas = fechas_de("voletas_*.json"), fechas_de("voletas_liquidacion_*.json")
    hoy = ctx.ahora.date()
    faltan = [d for d in voletas if d not in liquidadas and date.fromisoformat(d) < hoy - timedelta(days=1)]
    if faltan:
        ctx.add("voletas.sin_liquidar", "MEDIO", area, f"{len(faltan)} fechas de voletas sin liquidar", "", faltan, "Correr scripts.settle_voletas --date.")
    rend_path = PICKS_LOG_DIR / "voletas_rendimiento.json"
    if rend_path.exists():
        rend = cargar_json(rend_path)
        sin_rend = sorted(set(liquidadas) - set(rend.get("por_fecha", {})))
        if sin_rend:
            ctx.add("voletas.rendimiento_atrasado", "MEDIO", area, f"{len(sin_rend)} liquidaciones de voletas fuera del rendimiento", "", sin_rend)
        sin_cuota = [d for d, v in rend.get("por_fecha", {}).items() if (v.get("final") or {}).get("liquidadas") and not (v.get("final") or {}).get("stake")]
        if sin_cuota:
            ctx.add("voletas.sin_cuota_registrada", "MEDIO", area, f"{len(sin_cuota)} fechas de voletas sin cuota jugada ni profit",
                    "Cuentan aciertos pero no ROI, y mezcladas en el acumulado hacen que voletas y stake no se refieran a lo mismo.", sin_cuota,
                    "Registrar la cuota jugada por pata al armar la voleta.")
    ctx.ok(area, "voletas revisadas", f"{len(voletas)} fechas, {len(liquidadas)} liquidadas. No se recalcula cada pata contra la base.")


# ---------------------------------------------------------------------------
# Modelos y repo
# ---------------------------------------------------------------------------

def chequear_artefactos(ctx: Ctx, registry: dict | None, overrides: dict | None) -> None:
    area = "modelos"
    if registry is None:
        ctx.add("modelos.registro_no_carga", "CRITICO", area, "No se pudo importar LEAGUE_REGISTRY", accion="Sin registro no se generan picks: revisar el error de import.")
        return
    faltan, vacios, viejos, entrenados_antes = [], [], [], []
    for league_id, cfg in registry.items():
        prefix = cfg["prefix"]
        manifest = ARTIFACTS_DIR / f"{prefix}_manifest.json"
        if not manifest.exists():
            faltan.append([league_id, manifest.name])
            continue
        data = cargar_json(manifest)
        for market, bloque in data.get("markets", {}).items():
            for clave in ("artifact", "meta"):
                nombre = bloque.get(clave)
                if not nombre:
                    continue
                ruta = ARTIFACTS_DIR / nombre
                if not ruta.exists():
                    faltan.append([league_id, nombre])
                elif ruta.stat().st_size == 0:
                    vacios.append([league_id, nombre])
                else:
                    fecha = datetime.fromtimestamp(ruta.stat().st_mtime)
                    if fecha < datetime.now() - timedelta(days=120):
                        viejos.append([league_id, nombre, str(fecha)[:10]])
                    for reparacion, (motivo, mercado, prefijos) in REPARACIONES_DATOS.items():
                        afecta = mercado is None or market == mercado or any(pre in x for pre in prefijos for x in bloque.get("feature_names") or [])
                        if clave == "artifact" and fecha < reparacion and afecta:
                            entrenados_antes.append([league_id, market, str(fecha)[:16], motivo])
    if faltan or vacios:
        ctx.add("modelos.artefactos_faltantes", "CRITICO", area, f"{len(faltan)} artefactos faltantes y {len(vacios)} vacios", "", muestra(faltan + vacios))
    else:
        ctx.ok(area, "artefactos de produccion presentes", f"{len(registry)} ligas")
    if entrenados_antes:
        goles = [r for r in entrenados_antes if r[1] == "goals"]
        ctx.add("modelos.entrenados_con_datos_malos", "ALTO", area,
                f"{len(entrenados_antes)} modelos entrenados antes de una reparacion de datos ({len(goles)} de goles)",
                "Se entrenaron con los datos sin reparar, y siguen en produccion.", muestra(entrenados_antes), "Reentrenar esas ligas.")
    else:
        ctx.ok(area, "modelos posteriores a las reparaciones de datos", "todas las ligas")
    if viejos:
        ctx.add("modelos.artefactos_viejos", "INFO", area, f"{len(viejos)} artefactos con mas de 120 dias", "", muestra(viejos))
    if overrides is not None:
        sobran = sorted(set(overrides) - set(registry))
        if sobran:
            ctx.add("modelos.reglas_sin_liga", "MEDIO", area, f"Reglas de seleccion para ligas que no estan en LEAGUE_REGISTRY: {sobran}",
                    "Esa liga no genera picks aunque tenga reglas validadas, o la regla es un resto.")


def chequear_features_sin_datos(ctx: Ctx, registry: dict | None) -> None:
    """Cruza la cobertura con lo que cada modelo de produccion usa de verdad: una
    fuente caida solo importa donde es feature. Faltar no da error, el modelo
    recibe el valor por defecto y sigue prediciendo."""
    if registry is None:
        return
    area = "modelos"
    desde = ctx.ahora - timedelta(days=45)
    cobertura = {
        r[0]: {"n": r[1], "xi": r[2] / r[1], "referee": r[3] / r[1]}
        for r in ctx.q(
            f"""SELECT league_id, count(*), count(*) FILTER (WHERE fixture_id IN (SELECT fixture_id FROM lineups)), count(referee_id)
                FROM fixtures WHERE state_short_name IN {FINAL_SQL} AND starting_at >= ? GROUP BY 1""",
            [desde],
        )
    }
    afectados = []
    for league_id, cfg in registry.items():
        manifest = ARTIFACTS_DIR / f"{cfg['prefix']}_manifest.json"
        cob = cobertura.get(league_id)
        if not manifest.exists() or not cob or cob["n"] < 8:
            continue
        for market, bloque in cargar_json(manifest).get("markets", {}).items():
            nombres = bloque.get("feature_names") or []
            for fuente, prefijo in (("xi", "xi_"), ("referee", "referee_")):
                if any(prefijo in x for x in nombres) and cob[fuente] < 0.5:
                    afectados.append({"liga": league_id, "mercado": market, "fuente": fuente, "partidos": cob["n"], "cobertura": round(cob[fuente], 2)})
    if afectados:
        xi = [a for a in afectados if a["fuente"] == "xi"]
        ctx.add("modelos.features_sin_datos", "ALTO", area, f"{len(afectados)} modelos usan una fuente con menos del 50% de cobertura reciente ({len(xi)} de alineaciones)",
                "Ultimos 45 dias. Esa historia reciente falta al calcular la feature y al reentrenar.", sorted(afectados, key=lambda a: a["cobertura"])[:30],
                "Traer esa fuente al sincronizar resultados y reentrenar las ligas afectadas.")
    else:
        ctx.ok(area, "features de modelos con datos recientes", "alineaciones y arbitro")


def correr(cmd: list[str], timeout: int = 120) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)


def modelos_expuestos_a_crlf(autocrlf: str, atributo_text: str) -> bool:
    """LightGBM guarda el tamano en bytes de cada arbol: un checkout que pase
    LF a CRLF deja el modelo sin cargar y mata el proceso, sin traceback."""
    return autocrlf.strip().lower() == "true" and not atributo_text.strip().endswith("unset")


def chequear_repo(ctx: Ctx) -> None:
    area = "repo"
    modelo = next(iter(sorted(ARTIFACTS_DIR.glob("*_model.txt"))), None)
    if modelo is not None:
        autocrlf = correr(["git", "config", "--get", "core.autocrlf"]).stdout
        atributo = correr(["git", "check-attr", "text", "--", str(modelo.relative_to(REPO_ROOT))]).stdout
        if modelos_expuestos_a_crlf(autocrlf, atributo):
            ctx.add("repo.modelos_expuestos_a_crlf", "ALTO", area, "git puede romper los modelos al restaurarlos o clonarlos",
                    "core.autocrlf=true sin -text en artifacts: git restore, checkout o clone pasan los .txt a CRLF y LightGBM ya no los carga.",
                    accion="Agregar 'artifacts/*.txt -text' a .gitattributes.")
    estado = correr(["git", "status", "--porcelain", "--untracked-files=normal"]).stdout.splitlines()
    modificados = [l[3:] for l in estado if not l.startswith("??")]
    sin_seguir = [l[3:].strip('"') for l in estado if l.startswith("??")]
    if modificados:
        ctx.add("repo.sin_commit", "MEDIO", area, f"{len(modificados)} archivos con cambios sin commit", "Se pierden si se trabaja desde la otra PC.", muestra(modificados))
    adelante = correr(["git", "log", "origin/main..HEAD", "--oneline"]).stdout.splitlines()
    if adelante:
        ctx.add("repo.sin_push", "MEDIO", area, f"{len(adelante)} commits sin subir a GitHub", "", muestra(adelante))
    grandes = []
    for nombre in sin_seguir:
        ruta = REPO_ROOT / nombre
        if ruta.is_file() and ruta.stat().st_size > 50_000_000:
            grandes.append([nombre, f"{ruta.stat().st_size / 1e9:.2f} GB"])
    if grandes:
        ctx.add("repo.archivo_grande_sin_ignorar", "ALTO", area, f"{len(grandes)} archivos enormes que un `git add -A` subiria",
                "GitHub rechaza el push y sacarlo del historial cuesta trabajo.", grandes, "Agregar el patron a .gitignore.")

    env_seguido = correr(["git", "ls-files", ".env"]).stdout.strip()
    secretos = correr(["git", "grep", "-lE", r"(api_token=[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})"]).stdout.splitlines()
    if env_seguido or secretos:
        ctx.add("repo.secretos", "CRITICO", area, "Posibles credenciales dentro del repo", "Solo se listan archivos, nunca el valor.", {"env": env_seguido, "archivos": muestra(secretos)}, "Revocar el token y limpiar el historial.")
    else:
        ctx.ok(area, "sin credenciales en archivos versionados")

    # Imports rotos: un script de produccion que apunta a un modulo inexistente
    # solo falla cuando alguien lo corre.
    paquetes = {"scripts", "features", "models", "ingest", "backtest"}
    rotos, no_compilan = [], []
    for carpeta in paquetes:
        for ruta in (REPO_ROOT / carpeta).rglob("*.py"):
            try:
                arbol = ast.parse(ruta.read_text(encoding="utf-8"))
            except (SyntaxError, UnicodeDecodeError) as e:
                no_compilan.append([str(ruta.relative_to(REPO_ROOT)), str(e)[:80]])
                continue
            for nodo in ast.walk(arbol):
                modulos = []
                if isinstance(nodo, ast.Import):
                    modulos = [a.name for a in nodo.names]
                elif isinstance(nodo, ast.ImportFrom) and nodo.module and nodo.level == 0:
                    modulos = [nodo.module]
                for m in modulos:
                    partes = m.split(".")
                    if partes[0] not in paquetes or len(partes) < 2:
                        continue
                    base = REPO_ROOT.joinpath(*partes)
                    if not (base.with_suffix(".py").exists() or base.is_dir()):
                        rotos.append([str(ruta.relative_to(REPO_ROOT)), m])
    if no_compilan:
        ctx.add("repo.no_compila", "ALTO", area, f"{len(no_compilan)} archivos con error de sintaxis", "", muestra(no_compilan))
    if rotos:
        ctx.add("repo.imports_rotos", "MEDIO", area, f"{len(rotos)} imports a modulos que no existen", "", muestra(rotos))
    if not no_compilan and not rotos:
        ctx.ok(area, "codigo compila e imports locales resuelven")

    libre = shutil.disk_usage(REPO_ROOT).free / 1e9
    respaldos = [p for p in (REPO_ROOT / "data").glob("*.bak*") if p.is_file()]
    ocupado = sum(p.stat().st_size for p in respaldos) / 1e9
    if respaldos:
        ctx.add("repo.respaldos_en_data", "INFO", area, f"{len(respaldos)} respaldos de la base ocupan {ocupado:.1f} GB", f"Disco libre: {libre:.0f} GB. Decidir si se conservan.", [p.name for p in respaldos])
    if libre < 15:
        ctx.add("repo.disco_lleno", "ALTO", area, f"Quedan {libre:.0f} GB libres", "DuckDB puede fallar a media escritura.")


def chequear_tests(ctx: Ctx) -> None:
    area = "repo"
    try:
        r = correr([sys.executable, "-m", "pytest", "-q", "--tb=no", "-p", "no:cacheprovider"], timeout=900)
    except subprocess.TimeoutExpired:
        ctx.add("repo.tests_timeout", "MEDIO", area, "pytest no termino en 15 minutos")
        return
    lineas = r.stdout.strip().splitlines()
    resumen = lineas[-1] if lineas else r.stderr[-200:]
    fallos = [l.split(" - ")[0] for l in lineas if l.startswith(("FAILED", "ERROR"))]
    deuda = [f for f in fallos if any(t in f for t in TESTS_CON_DEUDA)]
    nuevos = [f for f in fallos if f not in deuda]
    if nuevos:
        ctx.add("repo.tests_fallan", "ALTO", area, f"{len(nuevos)} tests fallan fuera de la deuda conocida ({resumen})", "", nuevos[:40])
    else:
        ctx.ok(area, "pytest", resumen)
    if deuda:
        ctx.add("repo.tests_deuda_conocida", "INFO", area, f"{len(deuda)} tests no corren por falta de reports/66_expansion_decision.json",
                "Deuda anterior a la migracion a GitHub.", sorted(TESTS_CON_DEUDA))


def chequear_api(ctx: Ctx, n: int) -> None:
    """Muestra contra SportMonks. Detecta cambios de formato y base desfasada.
    El token nunca se imprime: los errores de httpx traen la URL con el token."""
    area = "api"
    import httpx

    from features.targets import regulation_goals
    from ingest.config import load_settings

    settings = load_settings(REPO_ROOT / ".env")
    recientes = ctx.q(
        f"""SELECT fixture_id, home_goals, away_goals, state_short_name FROM fixtures
            WHERE state_short_name IN {FINAL_SQL} AND starting_at >= ? ORDER BY random() LIMIT ?""",
        [ctx.ahora - timedelta(days=45), n],
    )
    atrasados = ctx.q(
        f"""SELECT fixture_id, home_goals, away_goals, state_short_name FROM fixtures
            WHERE state_short_name NOT IN {FINAL_SQL} AND starting_at < ? AND starting_at >= ? ORDER BY starting_at LIMIT ?""",
        [ctx.ahora - timedelta(hours=6), ctx.ahora - timedelta(days=45), max(5, n // 3)],
    )
    goles_mal, estado_mal, descripciones, errores = [], [], Counter(), Counter()
    stats_por_partido = []
    for fid, hg, ag, estado in [*recientes, *atrasados]:
        try:
            resp = httpx.get(settings.base_url + f"football/fixtures/{fid}", params={"api_token": settings.api_token, "include": "state;scores;statistics"}, timeout=30)
            resp.raise_for_status()
            data = resp.json().get("data") or {}
        except httpx.HTTPStatusError as e:
            errores[f"HTTP {e.response.status_code}"] += 1
            continue
        except (httpx.HTTPError, ValueError) as e:
            errores[type(e).__name__] += 1
            continue
        estado_api = (data.get("state") or {}).get("short_name")
        if estado_api != estado:
            estado_mal.append([fid, f"base {estado}", f"api {estado_api}"])
        scores = data.get("scores") or []
        descripciones.update(s.get("description") for s in scores)
        # Sin marcador en la base no es una diferencia: lo reporta datos.final_sin_goles.
        if estado_api in FINAL_STATES and estado in FINAL_STATES and hg is not None:
            h, a = regulation_goals(scores, "home"), regulation_goals(scores, "away")
            if h is not None and (h, a) != (hg, ag):
                goles_mal.append([fid, f"base {hg}-{ag}", f"api {h}-{a}"])
            stats_por_partido.append(len(data.get("statistics") or []))
    consultados = len(recientes) + len(atrasados)
    if errores:
        ctx.add("api.errores", "MEDIO", area, f"Errores consultando la API: {dict(errores)}", f"De {consultados} consultas. La comparacion quedo incompleta.")
    if goles_mal:
        ctx.add("api.goles_distintos", "CRITICO", area, f"{len(goles_mal)} de {len(recientes)} partidos con goles distintos a la API", "", muestra(goles_mal), "Reparar con --repair-goals-since y revisar regulation_goals.")
    atrasada = [e for e in estado_mal if e[1] == "base NS" and e[2] in {f"api {s}" for s in FINAL_STATES}]
    contradiccion = [e for e in estado_mal if e not in atrasada]
    if atrasada:
        ctx.add("api.base_atrasada", "MEDIO", area, f"{len(atrasada)} partidos jugados segun la API y en NS en la base", "Muestra, incluye ligas fuera de produccion.", muestra(atrasada), "Correr scripts.sync_fixture_results.")
    if contradiccion:
        ctx.add("api.estado_distinto", "ALTO", area, f"{len(contradiccion)} partidos con estado contradictorio frente a la API", "", muestra(contradiccion))
    desconocidas = sorted(d for d in descripciones if d and d not in SCORE_DESCRIPTIONS_CONOCIDAS)
    if desconocidas:
        ctx.add("api.formato_scores_nuevo", "ALTO", area, f"Descripciones de `scores` nunca vistas: {desconocidas}", "Asi empezo el bug de los goles inflados.", accion="Revisar features.targets.regulation_goals.")
    ctx.ok(area, "comparacion contra SportMonks", f"{consultados} partidos; estadisticas por partido: {min(stats_por_partido, default=0)}-{max(stats_por_partido, default=0)}; scores: {sorted(d for d in descripciones if d)}")


def partidos_ausentes(api_rows: list[dict], en_base: set[int], ligas: set[int], hasta: datetime) -> list[dict]:
    """Partidos terminados segun la API, antes de `hasta`, que la base no tiene.
    Un abandonado o suspendido no cuenta: tampoco se usa para entrenar."""
    corte = hasta.strftime("%Y-%m-%d %H:%M:%S")
    return [
        fx for fx in api_rows
        if fx.get("league_id") in ligas and fx["id"] not in en_base and fx.get("starting_at", "") < corte
        and (fx.get("state") or {}).get("short_name") in FINAL_STATES
    ]


def chequear_partidos_ausentes(ctx: Ctx, dias: int = DIAS_PARTIDOS_AUSENTES) -> None:
    """Calendario de la API contra la base. Sin esto, 1,076 partidos jugados
    faltaron durante dos meses sin dar error, porque un partido que nunca entro
    no aparece como NS ni como marcador raro. El token nunca se imprime."""
    area = "api"
    import httpx

    from ingest.config import load_settings
    from scripts.predict_per_league import SYNCED_LEAGUE_IDS

    settings = load_settings(REPO_ROOT / ".env")
    ligas = set(SYNCED_LEAGUE_IDS)
    hasta = ctx.ahora - timedelta(days=1)  # un partido de hoy puede no haberse cargado todavia
    inicio = ctx.ahora - timedelta(days=dias)
    filas, tramo = [], inicio.date()
    while tramo <= hasta.date():
        fin_tramo = min(tramo + timedelta(days=29), hasta.date())
        pagina = 1
        while True:
            try:
                resp = httpx.get(
                    settings.base_url + f"football/fixtures/between/{tramo}/{fin_tramo}",
                    params={"api_token": settings.api_token, "include": "state", "per_page": 50, "page": pagina,
                            "filters": "fixtureLeagues:" + ",".join(map(str, sorted(ligas)))},
                    timeout=60,
                )
                resp.raise_for_status()
                payload = resp.json()
            except httpx.HTTPStatusError as e:
                ctx.add("api.calendario_no_disponible", "ALTO", area, f"No se pudo comparar el calendario: HTTP {e.response.status_code}", f"Tramo desde {tramo}.")
                return
            except (httpx.HTTPError, ValueError) as e:
                ctx.add("api.calendario_no_disponible", "ALTO", area, f"No se pudo comparar el calendario: {type(e).__name__}", f"Tramo desde {tramo}.")
                return
            filas += payload.get("data") or []
            if not (payload.get("pagination") or {}).get("has_more"):
                break
            pagina += 1
        tramo = fin_tramo + timedelta(days=1)

    en_base = {r[0] for r in ctx.q("SELECT fixture_id FROM fixtures WHERE starting_at >= ?", [inicio - timedelta(days=1)])}
    ausentes = partidos_ausentes(filas, en_base, ligas, hasta)
    if ausentes:
        por_liga = Counter(fx["league_id"] for fx in ausentes)
        fechas = sorted(fx["starting_at"][:10] for fx in ausentes)
        evidencia = {"por_liga": dict(por_liga.most_common()), "primera_fecha": fechas[0], "ultima_fecha": fechas[-1],
                     "muestra": [f"{fx['id']} {fx['starting_at'][:10]} {fx.get('name', '')}" for fx in muestra(ausentes)]}
        ctx.add("api.partidos_ausentes", "CRITICO" if len(ausentes) >= UMBRAL_PARTIDOS_AUSENTES_CRITICO else "ALTO", area,
                f"{len(ausentes)} partidos terminados en la API no estan en la base",
                "Los modelos no los ven: las predicciones salen con datos incompletos, sin ningun error.", evidencia,
                "Respaldar la base, cargarlos con sus estadisticas y detalles, y reentrenar las ligas afectadas sin filas NS.")
    else:
        ctx.ok(area, "calendario de la API contra la base", f"{len(filas)} partidos en {dias} dias, ninguno terminado falta")


# ---------------------------------------------------------------------------
# Reporte
# ---------------------------------------------------------------------------

def render_md(fecha: str, hallazgos: list[Hallazgo], resueltos: list[str], revisado: list[dict], vencidos: list[str]) -> str:
    activos = [h for h in hallazgos if h.estado != "aceptado"]
    conteo = Counter(h.severidad for h in activos)
    lineas = [f"# Salud del proyecto {fecha}", "", " | ".join(f"{s}: {conteo.get(s, 0)}" for s in SEVERIDADES), ""]
    if resueltos:
        lineas += ["**Resueltos desde la corrida anterior:** " + ", ".join(f"`{r}`" for r in resueltos), ""]
    if vencidos:
        lineas += ["**Aceptados vencidos, vuelven a contar:** " + ", ".join(f"`{v}`" for v in vencidos), ""]
    for sev in SEVERIDADES:
        grupo = [h for h in activos if h.severidad == sev]
        if not grupo:
            continue
        lineas.append(f"## {sev}")
        for h in sorted(grupo, key=lambda x: x.estado != "nuevo"):
            marca = "NUEVO " if h.estado == "nuevo" else ""
            lineas.append(f"- **{marca}{h.titulo}** `{h.id}`")
            if h.detalle:
                lineas.append(f"  - {h.detalle}")
            if h.accion:
                lineas.append(f"  - Accion: {h.accion}")
            if h.evidencia:
                lineas.append(f"  - Evidencia: `{json.dumps(h.evidencia, ensure_ascii=False, default=str)[:700]}`")
        lineas.append("")
    aceptados = [h for h in hallazgos if h.estado == "aceptado"]
    if aceptados:
        lineas.append("## Aceptados")
        lineas += [f"- `{h.id}`: {h.titulo}. {h.motivo_aceptado}" for h in aceptados]
        lineas.append("")
    lineas.append("## Revisado sin problemas")
    lineas += [f"- [{r['area']}] {r['chequeo']}: {r['metrica']}" for r in revisado]
    return "\n".join(lineas) + "\n"


def ids_ultima_corrida(fecha: str) -> set[str]:
    anteriores = sorted(p for p in PICKS_LOG_DIR.glob("SALUD_*.json") if p.stem.removeprefix("SALUD_") < fecha)
    if not anteriores:
        return set()
    return {h["id"] for h in cargar_json(anteriores[-1]).get("hallazgos", [])}


def main() -> None:
    parser = argparse.ArgumentParser(description="Auditoria de salud del proyecto (solo lectura).")
    parser.add_argument("--api", action="store_true", help="Compara una muestra contra SportMonks.")
    parser.add_argument("--api-n", type=int, default=20, help="Partidos finalizados a comparar con --api.")
    parser.add_argument("--tests", action="store_true", help="Corre tambien pytest.")
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    ahora = datetime.now(timezone.utc).replace(tzinfo=None)
    fecha = str(datetime.now().date())
    try:
        conn = duckdb.connect(str(DB_PATH), read_only=True)
    except duckdb.Error as e:
        print(f"No se pudo abrir la base en solo lectura: {e}\nCierra el proceso que la este escribiendo y vuelve a correr.")
        sys.exit(2)
    ctx = Ctx(conn, ahora)

    registry, overrides, disable_1x2, bookmaker_id = None, None, True, None
    try:
        import scripts.generate_picks_per_league as gp
        from scripts.predict_per_league import LEAGUE_REGISTRY

        registry, overrides, disable_1x2, bookmaker_id = LEAGUE_REGISTRY, gp.LEAGUE_SELECTION_OVERRIDES, gp.DISABLE_1X2, gp.PREFERRED_BOOKMAKER_ID
    except Exception as e:  # noqa: BLE001 -- un import roto ES un hallazgo
        ctx.add("modelos.import_produccion", "CRITICO", "modelos", "No importan los modulos de produccion", f"{type(e).__name__}: {str(e)[:200]}")
    ligas = set(registry) if registry else {r[0] for r in ctx.q("SELECT DISTINCT league_id FROM fixtures")}

    chequeos = [
        ("frescura", lambda: chequear_frescura(ctx, ligas)),
        ("marcadores", lambda: chequear_marcadores(ctx)),
        ("cobertura", lambda: chequear_cobertura(ctx, ligas)),
        ("estadisticas", lambda: chequear_estadisticas(ctx)),
        ("cuotas", lambda: chequear_cuotas(ctx, ligas, bookmaker_id)),
        ("liquidacion", lambda: chequear_liquidacion(ctx)),
        ("calibracion", lambda: chequear_calibracion(ctx)),
        ("picks", lambda: chequear_picks(ctx, overrides, disable_1x2)),
        ("voletas", lambda: chequear_voletas(ctx)),
        ("artefactos", lambda: chequear_artefactos(ctx, registry, overrides)),
        ("features", lambda: chequear_features_sin_datos(ctx, registry)),
        ("repo", lambda: chequear_repo(ctx)),
    ]
    if args.api:
        chequeos.append(("api", lambda: chequear_api(ctx, args.api_n)))
        chequeos.append(("partidos_ausentes", lambda: chequear_partidos_ausentes(ctx)))
    if args.tests:
        chequeos.append(("tests", lambda: chequear_tests(ctx)))
    for nombre, fn in chequeos:
        try:
            fn()
        except Exception as e:  # noqa: BLE001 -- un chequeo roto no debe tapar a los demas
            ctx.add(f"auditoria.fallo_{nombre}", "ALTO", "auditoria", f"El chequeo '{nombre}' fallo y no se reviso", f"{type(e).__name__}: {str(e)[:300]}", accion="Arreglar scripts/auditar_salud.py.")

    resueltos = comparar_con_anterior(ctx.hallazgos, ids_ultima_corrida(fecha))
    conocidos = cargar_json(CONOCIDOS_PATH) if CONOCIDOS_PATH.exists() else {}
    vencidos = aplicar_conocidos(ctx.hallazgos, conocidos, datetime.now().date())

    orden = {s: i for i, s in enumerate(SEVERIDADES)}
    ctx.hallazgos.sort(key=lambda h: (orden[h.severidad], h.id))
    salida = {"fecha": fecha, "generado_utc": str(ahora), "api": args.api, "tests": args.tests,
              "hallazgos": [asdict(h) for h in ctx.hallazgos], "resueltos": resueltos, "aceptados_vencidos": vencidos, "revisado": ctx.revisado}
    json_path = PICKS_LOG_DIR / f"SALUD_{fecha}.json"
    md_path = PICKS_LOG_DIR / f"SALUD_{fecha}.md"
    json_path.write_text(json.dumps(salida, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    md_path.write_text(render_md(fecha, ctx.hallazgos, resueltos, ctx.revisado, vencidos), encoding="utf-8")

    for h in ctx.hallazgos:
        print(f"[{h.severidad:7}] [{h.estado:11}] {h.id}: {h.titulo}")
    print(f"\n{len(ctx.revisado)} chequeos sin problemas. Resueltos: {resueltos or 'ninguno'}")
    print(f"Reporte: {md_path}")


if __name__ == "__main__":
    main()
