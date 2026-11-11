"""Dossier por liga para /voletas: reune todo lo que tenemos de cada partido antes de investigar en la web.

Por liga: tabla con zonas, ronda, medias de la temporada frente a la anterior, y perfil historico por familia de mercado.
Por partido: modelo y mercado en todas las lineas, probabilidad realista, forma general y como local o visitante, estadisticas
(tiros, corners, tarjetas, faltas), descanso y siguiente partido, cara a cara, tecnicos, arbitro, bajas con su peso en el equipo,
XI publicado, clima y titulares de prensa local.

Son datos para decidir, no reglas validadas. El modelo ya ve forma, arbitro y parte de la tabla: no se suman otra vez a su probabilidad.

Solo lee la base y consulta APIs. Escribe picks_log/dossiers/<fecha>/<liga>.json y .md.

Uso:
    python -m scripts.dossier_voletas --date 2026-11-07
    python -m scripts.dossier_voletas --date 2026-11-07 --league-ids 8 564 --sin-noticias
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import duckdb
import httpx

from ingest.config import load_settings
from scripts.build_voletas import (
    DB_PATH, ODDS_CACHE_DIR, PICKS_LOG_DIR, SINGLE_BOOK_MARKETS, aggregate, fetch_extra_odds, leg_text, load_db_odds, market_prob, match_matrices,
    model_params, model_prob, normalize_quotes, respaldo,
)
from scripts.fetch_team_news import fetch_team_news
from scripts.previa_datos import referee_summary
from scripts.probabilidad_realista import cargar_perfil, probabilidad_realista, FAMILIA
from scripts.revisar_patas_voleta import historial_tecnicos, tecnico_nuevo

LIMA = timedelta(hours=5)
MIN_CASAS = 2
ESTADISTICAS = {42: "tiros", 86: "al_arco", 34: "corners", 56: "faltas", 84: "amarillas", 83: "rojas", 45: "posesion", 44: "ataques_peligrosos"}
INCLUDES = "sidelined.sideline.type;sidelined.player;round;stage;metadata.type;weatherReport;lineups;coaches;venue"


def api(settings, path: str, **params) -> dict:
    try:
        r = httpx.get(settings.base_url + "football/" + path, params={"api_token": settings.api_token, **params}, timeout=40)
        r.raise_for_status()
        return r.json()
    except httpx.HTTPError as e:
        # sin str(e): la URL lleva el token
        return {"data": None, "error": type(e).__name__}


def tabla_mercados(fx: dict, conn, perfil_liga: dict, perfil: dict, args) -> list[dict]:
    fid, lid = fx["fixture_id"], fx["league_id"]
    if fx.get("_uefa"):  # sin artefactos en el registro de ligas; sus probabilidades estan en el entregable UEFA
        return []
    matrices = match_matrices(fx["pred"], model_params(lid))
    rows = load_db_odds(conn, fid)
    extra = fetch_extra_odds(fid, args.odds_max_age_hours) if args.fetch_odds else None
    if extra is None and (ODDS_CACHE_DIR / f"{fid}.json").exists():
        extra = json.loads((ODDS_CACHE_DIR / f"{fid}.json").read_text(encoding="utf-8"))["data"]
    if extra:
        rows = [r for r in rows if r["market_id"] not in {x["market_id"] for x in extra}] + extra
    agg = {k: a for k, q in normalize_quotes(rows).items() if (a := aggregate(q, 1 if k[0] in SINGLE_BOOK_MARKETS else MIN_CASAS))}
    filas = []
    for key, a in agg.items():
        mk, sel, line = key
        if mk not in ("goals_total", "corners_total", "cards_total", "btts", "1x2", "dc"):
            continue
        p_mod = model_prob(matrices, mk, sel, line)
        p_mkt, exacta = market_prob(key, agg)
        fam = FAMILIA.get((mk, sel))
        filas.append({
            "mercado": mk, "seleccion": sel, "linea": line, "texto": leg_text(mk, sel, line, fx["home_name"], fx["away_name"]),
            "p_modelo": round(p_mod, 3), "p_mercado": round(p_mkt, 3), "p_mercado_exacta": exacta,
            "p_realista": probabilidad_realista(mk, sel, p_mod, p_mkt, perfil), "cuota_mediana": round(a["mediana"], 2), "cuota_mejor": round(a["mejor"], 2), "casa_mejor": a["casa_mejor"],
            "n_casas": a["n_casas"], "respaldo": respaldo(lid, mk, sel, line), "familia": fam,
            "perfil_liga": perfil_liga.get(fam, {}).get("etiqueta") if fam else None,
        })
    return sorted(filas, key=lambda f: -(f["p_realista"] or f["p_modelo"]))


def medias_liga(conn, league_id: int, season_id: int, kickoff: datetime) -> dict:
    temporadas = conn.execute("SELECT season_id, name FROM seasons WHERE league_id = ? AND starting_at <= ? ORDER BY starting_at DESC LIMIT 2", [league_id, kickoff]).fetchall()
    salida = {}
    for sid, nombre in temporadas:
        r = conn.execute(
            """WITH p AS (SELECT fixture_id, home_goals h, away_goals a FROM fixtures WHERE season_id = ? AND home_goals IS NOT NULL AND starting_at < ?),
                    s AS (SELECT fixture_id, SUM(CASE WHEN type_id = 34 THEN value END) c, SUM(CASE WHEN type_id IN (83, 84) THEN value END) t
                          FROM fixture_statistics WHERE type_id IN (34, 83, 84) AND fixture_id IN (SELECT fixture_id FROM p) GROUP BY 1)
               SELECT COUNT(*), AVG(h + a), AVG((h + a < 2.5)::INT), AVG((h + a < 3.5)::INT), AVG((h > 0 AND a > 0)::INT), AVG((h > a)::INT), AVG((h = a)::INT), AVG(c), AVG(t)
               FROM p LEFT JOIN s USING (fixture_id)""", [sid, kickoff]).fetchone()
        if r[0]:
            salida[nombre] = {"partidos": r[0], "goles": _r(r[1]), "under_2_5": _r(r[2]), "under_3_5": _r(r[3]), "ambos_marcan": _r(r[4]), "gana_local": _r(r[5]),
                              "empate": _r(r[6]), "corners": _r(r[7]), "tarjetas": _r(r[8])}
    return salida


def _r(x, n=2):
    return round(float(x), n) if x is not None else None


def tabla(settings, season_id: int, stage_id: int | None) -> dict:
    """Tabla de la etapa del partido. Una temporada con Apertura y Clausura trae una fila por etapa para cada equipo."""
    data = api(settings, f"standings/seasons/{season_id}", include="rule.type;participant;details.type").get("data") or []
    if stage_id is not None and any(x.get("stage_id") == stage_id for x in data):
        data = [x for x in data if x.get("stage_id") == stage_id]
    filas = {}
    for x in data:
        det = {(d.get("type") or {}).get("developer_name"): d.get("value") for d in x.get("details") or []}
        filas[x["participant_id"]] = {
            "posicion": x["position"], "puntos": x["points"], "equipo": (x.get("participant") or {}).get("name"), "grupo": x.get("group_id"),
            "zona": ((x.get("rule") or {}).get("type") or {}).get("name"), "pj": det.get("OVERALL_MATCHES"),
            "gf": det.get("OVERALL_SCORED"), "gc": det.get("OVERALL_CONCEDED"),
        }
    return filas


def contexto_tabla(filas: dict, team_id: int) -> dict | None:
    yo = filas.get(team_id)
    if not yo:
        return None
    grupo = [f for f in filas.values() if f["grupo"] == yo["grupo"]]
    zonas = {}
    for f in grupo:
        if f["zona"] and f["zona"] != yo["zona"]:
            zonas.setdefault(f["zona"], []).append(f)
    distancias = {}
    for zona, fs in zonas.items():
        cerca = min(fs, key=lambda f: abs(f["posicion"] - yo["posicion"]))
        distancias[zona] = {"puntos": yo["puntos"] - cerca["puntos"], "posicion_limite": cerca["posicion"]}
    return {**yo, "distancia_a_zonas": distancias, "equipos": len(grupo)}


def forma(conn, team_id: int, kickoff: datetime, condicion: str | None, n: int) -> dict:
    """Ultimos n partidos del equipo, en general o solo como local o visitante, con estadisticas propias y del rival."""
    filtro = {"L": "f.home_team_id = ?", "V": "f.away_team_id = ?", None: "(f.home_team_id = ? OR f.away_team_id = ?)"}[condicion]
    params = [team_id] if condicion else [team_id, team_id]
    rows = conn.execute(
        f"""SELECT f.fixture_id, f.starting_at, f.home_team_id = {int(team_id)} es_local, f.home_goals, f.away_goals, th.name, ta.name
            FROM fixtures f LEFT JOIN teams th ON th.team_id = f.home_team_id LEFT JOIN teams ta ON ta.team_id = f.away_team_id
            WHERE {filtro} AND f.starting_at < ? AND f.home_goals IS NOT NULL ORDER BY f.starting_at DESC LIMIT ?""", [*params, kickoff, n]).fetchall()
    if not rows:
        return {"partidos": 0}
    ids = ",".join(str(r[0]) for r in rows)
    stats: dict = {}
    for fid, tid, loc, val in conn.execute(f"SELECT fixture_id, type_id, location, value FROM fixture_statistics WHERE fixture_id IN ({ids}) AND type_id IN ({','.join(map(str, ESTADISTICAS))})").fetchall():
        stats.setdefault(fid, {}).setdefault(tid, {})[loc] = val
    juegos, sumas, cuentas = [], {}, {}
    for r in rows:
        gf, gc = (r[3], r[4]) if r[2] else (r[4], r[3])
        juegos.append({"fecha": str(r[1])[:10], "rival": r[6] if r[2] else r[5], "c": "L" if r[2] else "V", "marcador": f"{gf}-{gc}", "res": "G" if gf > gc else ("E" if gf == gc else "P")})
        for tid, nombre in ESTADISTICAS.items():
            v = stats.get(r[0], {}).get(tid, {})
            propio, rival = (v.get("home"), v.get("away")) if r[2] else (v.get("away"), v.get("home"))
            for suf, val in (("favor", propio), ("contra", rival)):
                if val is not None:
                    k = f"{nombre}_{suf}"
                    sumas[k], cuentas[k] = sumas.get(k, 0) + val, cuentas.get(k, 0) + 1
    gf = [int(j["marcador"].split("-")[0]) for j in juegos]
    gc = [int(j["marcador"].split("-")[1]) for j in juegos]
    return {
        "partidos": len(juegos), "racha": "".join(j["res"] for j in juegos), "goles_favor": _r(sum(gf) / len(gf)), "goles_contra": _r(sum(gc) / len(gc)),
        "under_2_5": sum(a + b < 2.5 for a, b in zip(gf, gc)), "under_3_5": sum(a + b < 3.5 for a, b in zip(gf, gc)), "ambos_marcan": sum(a > 0 and b > 0 for a, b in zip(gf, gc)),
        "sin_marcar": sum(a == 0 for a in gf), "valla_invicta": sum(b == 0 for b in gc),
        "medias": {k: _r(sumas[k] / cuentas[k], 1) for k in sorted(sumas)}, "detalle": juegos[:6],
    }


def cara_a_cara(conn, a: int, b: int, kickoff: datetime, n: int = 8) -> list[dict]:
    rows = conn.execute(
        """SELECT f.starting_at, th.name, ta.name, f.home_goals, f.away_goals,
                  (SELECT SUM(value) FROM fixture_statistics s WHERE s.fixture_id = f.fixture_id AND s.type_id = 34),
                  (SELECT SUM(value) FROM fixture_statistics s WHERE s.fixture_id = f.fixture_id AND s.type_id IN (83, 84))
           FROM fixtures f LEFT JOIN teams th ON th.team_id = f.home_team_id LEFT JOIN teams ta ON ta.team_id = f.away_team_id
           WHERE ((f.home_team_id = ? AND f.away_team_id = ?) OR (f.home_team_id = ? AND f.away_team_id = ?)) AND f.starting_at < ? AND f.home_goals IS NOT NULL
           ORDER BY f.starting_at DESC LIMIT ?""", [a, b, b, a, kickoff, n]).fetchall()
    return [{"fecha": str(r[0])[:10], "partido": f"{r[1]} {r[3]}-{r[4]} {r[2]}", "corners": r[5], "tarjetas": r[6]} for r in rows]


def peso_jugador(conn, team_id: int, player_id: int, kickoff: datetime) -> dict:
    """Cuanto jugaba el ausente en los ultimos 10 partidos del equipo con alineacion. Dice si la baja es nueva o el equipo ya juega sin el."""
    ultimos = conn.execute(
        """SELECT DISTINCT f.fixture_id, f.starting_at FROM fixtures f JOIN lineups l USING (fixture_id)
           WHERE l.team_id = ? AND f.starting_at < ? AND f.home_goals IS NOT NULL ORDER BY f.starting_at DESC LIMIT 10""", [team_id, kickoff]).fetchall()
    if not ultimos:
        return {"titular_de_10": None, "titular_de_ultimos_3": None, "goles_300_dias": None}
    ids = [r[0] for r in ultimos]
    lista = ",".join(map(str, ids))
    titular = {r[0] for r in conn.execute(f"SELECT fixture_id FROM lineups WHERE player_id = ? AND team_id = ? AND type_id = 11 AND fixture_id IN ({lista})", [player_id, team_id]).fetchall()}
    desde = kickoff - timedelta(days=300)
    nombre_goles = conn.execute(
        """SELECT COUNT(*) FROM events e JOIN fixtures f USING (fixture_id) JOIN lineups l ON l.fixture_id = e.fixture_id AND l.player_id = ? AND l.player_name = e.player_name
           WHERE e.type_id IN (14, 16) AND e.participant_id = ? AND f.starting_at BETWEEN ? AND ?""", [player_id, team_id, desde, kickoff]).fetchone()[0]
    return {"titular_de_10": len(titular), "titular_de_ultimos_3": len(titular & set(ids[:3])), "goles_300_dias": nombre_goles}


def bajas(conn, fixture: dict, kickoff: datetime) -> dict[int, list[dict]]:
    salida: dict[int, list[dict]] = {}
    for s in fixture.get("sidelined") or []:
        det = s.get("sideline") or {}
        if det.get("completed"):
            continue
        jugador = s.get("player") or {}
        peso = peso_jugador(conn, s["participant_id"], s["player_id"], kickoff)
        salida.setdefault(s["participant_id"], []).append({
            "jugador": jugador.get("display_name") or jugador.get("name"), "motivo": (det.get("type") or {}).get("name"), "categoria": det.get("category"),
            "desde": det.get("start_date"), "hasta": det.get("end_date"), "partidos_perdidos": det.get("games_missed"), **peso,
        })
    for lista in salida.values():
        lista.sort(key=lambda x: -(x.get("titular_de_10") or 0))
    return salida


def calendario(settings, conn, team_id: int, kickoff: datetime, fixture_id: int) -> dict:
    """Partido anterior y siguiente en todas las competiciones que cubre la suscripcion. Una copa fuera de la suscripcion no aparece."""
    desde, hasta = kickoff - timedelta(days=45), kickoff + timedelta(days=21)
    data = api(settings, f"fixtures/between/{desde:%Y-%m-%d}/{hasta:%Y-%m-%d}/{team_id}", include="league;state", per_page=50).get("data")
    if data is None:
        return {"error": "sin respuesta de la API"}
    filas = sorted(((datetime.fromisoformat(x["starting_at"]), x) for x in data if x["id"] != fixture_id), key=lambda t: t[0])
    previos = [t for t in filas if t[0] < kickoff]
    sig = [t for t in filas if t[0] > kickoff]
    final = {"FT", "AET", "FTP"}
    terminados = [x["id"] for _, x in previos if (x.get("state") or {}).get("short_name") in final]
    faltan = []
    if terminados:
        en_base = {r[0] for r in conn.execute(f"SELECT fixture_id FROM fixtures WHERE home_goals IS NOT NULL AND fixture_id IN ({','.join(map(str, terminados))})").fetchall()}
        ligas = {r[0] for r in conn.execute("SELECT league_id FROM leagues").fetchall()}
        faltan = [x["name"] for _, x in previos if x["id"] in terminados and x["id"] not in en_base and x.get("league_id") in ligas]
    def resumen(t):
        return {"fecha": str(t[0])[:16], "competicion": (t[1].get("league") or {}).get("name"), "partido": t[1].get("name"), "dias": abs((t[0] - kickoff).days)}
    return {"anterior": resumen(previos[-1]) if previos else None, "siguiente": resumen(sig[0]) if sig else None, "partidos_ultimos_14_dias": sum(1 for t in previos if (kickoff - t[0]).days <= 14),
            "partidos_jugados_que_faltan_en_base": faltan}


def xi_publicado(fixture: dict) -> dict:
    meta = {(m.get("type") or {}).get("developer_name"): m.get("values") for m in fixture.get("metadata") or []}
    equipos: dict[int, list[str]] = {}
    for l in fixture.get("lineups") or []:
        if l.get("type_id") == 11:
            equipos.setdefault(l["team_id"], []).append(l.get("player_name"))
    return {"confirmado": bool((meta.get("LINEUP_CONFIRMED") or {}).get("confirmed")), "formacion": meta.get("FORMATION"), "jugadores": equipos}


def clima(fixture: dict) -> dict | None:
    w = fixture.get("weatherreport") or fixture.get("weatherReport")
    if not w:
        return None
    return {"descripcion": w.get("description"), "temperatura": (w.get("temperature") or {}).get("day"), "viento": (w.get("wind") or {}).get("speed"), "humedad": w.get("humidity"), "tipo": w.get("type")}


def avisos(p: dict) -> list[str]:
    salida = []
    for lado in ("local", "visitante"):
        e = p[lado]
        if e["tecnico_nuevo"]:
            salida.append(f"TECNICO-NUEVO {e['nombre']}")
        if e["calendario"].get("partidos_jugados_que_faltan_en_base"):
            salida.append(f"DATOS {e['nombre']}: faltan {len(e['calendario']['partidos_jugados_que_faltan_en_base'])} partidos en la base")
        sig = e["calendario"].get("siguiente")
        if sig and sig["dias"] <= 4:
            salida.append(f"CALENDARIO {e['nombre']}: juega {sig['competicion']} en {sig['dias']} dias")
        ant = e["calendario"].get("anterior")
        if ant and ant["dias"] <= 3:
            salida.append(f"DESCANSO {e['nombre']}: {ant['dias']} dias desde {ant['competicion']}")
        nuevas = [b for b in e["bajas"] if (b.get("titular_de_ultimos_3") or 0) >= 2]
        if nuevas:
            salida.append(f"BAJA-RECIENTE {e['nombre']}: " + ", ".join(b["jugador"] or "?" for b in nuevas))
        zonas = ((e.get("tabla") or {}).get("distancia_a_zonas") or {})
        if zonas:
            zona, d = min(zonas.items(), key=lambda z: abs(z[1]["puntos"]))
            if abs(d["puntos"]) <= 2:
                salida.append(f"TABLA {e['nombre']}: a {abs(d['puntos'])} puntos de {zona}")
    a = p["arbitro"]
    if a.get("arbitro_alto"):
        salida.append("ARBITRO-ALTO")
    if not a.get("anunciado"):
        salida.append("ARBITRO sin anunciar")
    return salida


def cargar_predicciones(fecha: str) -> list[dict]:
    salida, vistos = [], set()
    for path in [PICKS_LOG_DIR / f"predictions_{fecha}.json", *sorted(PICKS_LOG_DIR.glob(f"predictions_uefa_*_{fecha}.json"))]:
        if path.exists():
            for fx in json.loads(path.read_text(encoding="utf-8")):
                if fx["fixture_id"] not in vistos:
                    vistos.add(fx["fixture_id"])
                    fx["_uefa"] = "uefa" in path.name
                    salida.append(fx)
    return salida


def noticias_equipo(cache: dict, equipo: str, pais: str, client: httpx.Client, kickoff: datetime) -> dict:
    """Quita lo publicado despues del inicio: si se rehace un dossier, no debe filtrarse el resultado."""
    if equipo not in cache:
        r = fetch_team_news(equipo, pais or "", client=client)
        limite = kickoff.isoformat()
        previas = [n for n in r["noticias"] if not n.get("publicado") or str(n["publicado"])[:19].replace(" ", "T") < limite]
        cache[equipo] = {"n_relevantes": r["n_relevantes"], "errores": r["errores"], "diarios": r["diarios"], "quitadas_posteriores": len(r["noticias"]) - len(previas),
                         "noticias": [{k: n.get(k) for k in ("titulo", "fuente", "publicado", "claves", "url_original")} for n in previas]}
    return cache[equipo]


def construir_liga(lid: int, partidos: list[dict], conn, settings, perfil: dict, args, nombres: dict, cache_noticias: dict, client) -> dict:
    perfil_liga = perfil.get("ligas", {}).get(str(lid), {}).get("familias", {})
    pais = nombres.get(lid, {}).get("pais")
    ligas_tablas: dict = {}
    salida = []
    medias = None
    primera_ronda = None
    for fx in sorted(partidos, key=lambda x: x["starting_at"]):
        fid = fx["fixture_id"]
        kickoff = datetime.fromisoformat(str(fx["starting_at"]))
        fila = conn.execute("SELECT season_id, home_team_id, away_team_id, referee_id, state_short_name FROM fixtures WHERE fixture_id = ?", [fid]).fetchone()
        if not fila:
            continue
        season, home, away, referee, estado = fila
        api_fx = api(settings, f"fixtures/{fid}", include=INCLUDES).get("data") or {}
        clave_tabla = (season, api_fx.get("stage_id"))
        if clave_tabla not in ligas_tablas:
            ligas_tablas[clave_tabla] = tabla(settings, season, api_fx.get("stage_id"))
        if medias is None:
            medias = medias_liga(conn, lid, season, kickoff)
        ronda = api_fx.get("round") or {}
        etapa = api_fx.get("stage") or {}
        primera_ronda = primera_ronda or {"ronda": ronda.get("name"), "etapa": etapa.get("name"), "fin_etapa": etapa.get("ending_at")}
        tecnicos = {c["meta"]["participant_id"]: c for c in api_fx.get("coaches") or [] if (c.get("meta") or {}).get("participant_id")}
        mercados = tabla_mercados(fx, conn, perfil_liga, perfil, args)
        xi = xi_publicado(api_fx)
        b = bajas(conn, api_fx, kickoff)
        def equipo(tid, nombre, condicion):
            actual = (tecnicos.get(tid) or {}).get("id")
            return {
                "team_id": tid, "nombre": nombre, "tabla": contexto_tabla(ligas_tablas[clave_tabla], tid), "forma_10": forma(conn, tid, kickoff, None, 10),
                "forma_condicion_6": forma(conn, tid, kickoff, condicion, 6), "tecnico": (tecnicos.get(tid) or {}).get("name"),
                "tecnico_nuevo": tecnico_nuevo(historial_tecnicos(conn, tid, kickoff), actual), "calendario": calendario(settings, conn, tid, kickoff, fid),
                "bajas": b.get(tid, []), "xi": xi["jugadores"].get(tid, []),
                "prensa": noticias_equipo(cache_noticias, nombre, pais, client, kickoff) if client else None,
            }
        lineas_t = sorted({m["linea"] for m in mercados if m["mercado"] == "cards_total"})
        g, c, k = fx["pred"]["goals"], fx["pred"]["corners"], fx["pred"]["cards"]
        p = {
            "fixture_id": fid, "partido": f"{fx['home_name']} vs {fx['away_name']}", "inicio_lima": str(kickoff - LIMA)[:16], "estado": estado,
            "sede": (api_fx.get("venue") or {}).get("name"), "clima": clima(api_fx), "xi_confirmado": xi["confirmado"], "formacion": xi["formacion"],
            "modelo": {"goles_esperados": [_r(g["lambda_home"]), _r(g["lambda_away"])], "p_1x2": [_r(g["p_home_win"], 3), _r(g["p_draw"], 3), _r(g["p_away_win"], 3)],
                       "corners_esperados": [_r(c["mu_home"]), _r(c["mu_away"])], "tarjetas_esperadas": [_r(k["mu_home"]), _r(k["mu_away"])]},
            "local": equipo(home, fx["home_name"], "L"), "visitante": equipo(away, fx["away_name"], "V"), "cara_a_cara": cara_a_cara(conn, home, away, kickoff),
            "arbitro": referee_summary(conn, fx.get("referee_id") or referee, lid, kickoff, lineas_t), "mercados": mercados,
        }
        p["avisos"] = avisos(p)
        salida.append(p)
        print(f"  [{lid}] {p['partido']}: {len(mercados)} mercados, {len(p['local']['bajas'])}+{len(p['visitante']['bajas'])} bajas, avisos {len(p['avisos'])}", flush=True)
    return {"league_id": lid, "liga": nombres.get(lid, {}).get("nombre"), "pais": pais, "fecha": args.date, "generado": datetime.now().isoformat(timespec="seconds"),
            "uefa_sin_validar": any(x.get("_uefa") for x in partidos), "ronda": primera_ronda, "medias": medias, "perfil": perfil_liga, "metodo_probabilidad": perfil.get("metodo_probabilidad"),
            "partidos": salida}


# ---------------------------------------------------------------- vista para leer


def _pct(x):
    return f"{x:.0%}" if x is not None else "-"


def markdown(d: dict) -> str:
    o = [f"# {d['liga']} ({d['pais']}) - {d['fecha']}", f"Ronda {(d['ronda'] or {}).get('ronda')}, {(d['ronda'] or {}).get('etapa')}. {len(d['partidos'])} partidos."]
    if d["uefa_sin_validar"]:
        o.append("**Modelo UEFA exploratorio, sin validar.**")
    o += ["", "## Medias", "| Temporada | PJ | Goles | U2.5 | U3.5 | Ambos | Local | Empate | Corners | Tarjetas |", "|---|---|---|---|---|---|---|---|---|---|"]
    for t, m in (d["medias"] or {}).items():
        o.append(f"| {t} | {m['partidos']} | {m['goles']} | {_pct(m['under_2_5'])} | {_pct(m['under_3_5'])} | {_pct(m['ambos_marcan'])} | {_pct(m['gana_local'])} | {_pct(m['empate'])} | {m['corners']} | {m['tarjetas']} |")
    o += ["", "## Perfil historico (descriptivo)", "| Familia | n | Acierto | Mercado | Modelo | ROI | Etiqueta |", "|---|---|---|---|---|---|---|"]
    for f, x in d["perfil"].items():
        o.append(f"| {f} | {x['n']} | {_pct(x['acierto'])} | {_pct(x['mercado'])} | {_pct(x['modelo'])} | {x['roi']:+.1%} | {x['etiqueta']} |")
    for p in d["partidos"]:
        o += ["", f"## {p['partido']} ({p['inicio_lima']} Lima) `{p['fixture_id']}`"]
        if p["avisos"]:
            o.append("**Avisos:** " + "; ".join(p["avisos"]))
        m = p["modelo"]
        o.append(f"Modelo: goles {m['goles_esperados']}, 1X2 {m['p_1x2']}, corners {m['corners_esperados']}, tarjetas {m['tarjetas_esperadas']}.")
        if p["clima"]:
            o.append(f"Clima: {p['clima']['descripcion']}, {p['clima']['temperatura']} C, viento {p['clima']['viento']}. Sede: {p['sede']}.")
        a = p["arbitro"]
        o.append(f"Arbitro: {a.get('nombre') or 'sin anunciar'}; media {a.get('media')} vs liga {a.get('media_liga')} (n={a.get('n')}).")
        for lado in ("local", "visitante"):
            e = p[lado]
            t = e["tabla"] or {}
            f10, fc = e["forma_10"], e["forma_condicion_6"]
            o.append(f"\n**{e['nombre']}**: {t.get('posicion')}o, {t.get('puntos')} pts ({t.get('zona') or 'sin zona'}). DT {e['tecnico']}.")
            o.append(f"- Forma 10: {f10.get('racha')}; GF {f10.get('goles_favor')} GC {f10.get('goles_contra')}; U2.5 {f10.get('under_2_5')}, U3.5 {f10.get('under_3_5')}, ambos {f10.get('ambos_marcan')}. {_medias(f10)}")
            o.append(f"- {'Local' if lado == 'local' else 'Visitante'} 6: {fc.get('racha')}; GF {fc.get('goles_favor')} GC {fc.get('goles_contra')}. {_medias(fc)}")
            cal = e["calendario"]
            o.append(f"- Calendario: anterior {(cal.get('anterior') or {}).get('dias')} dias; siguiente {(cal.get('siguiente') or {}).get('dias')} dias ({(cal.get('siguiente') or {}).get('competicion')}).")
            if e["bajas"]:
                o.append("- Bajas: " + "; ".join(f"{b['jugador']} ({b['motivo']}, titular {b.get('titular_de_10')}/10)" for b in e["bajas"][:8]))
            for n in ((e["prensa"] or {}).get("noticias") or [])[:6]:
                o.append(f"- Prensa: {n['titulo']} ({n.get('fuente')}, {str(n.get('publicado'))[:10]}) {n.get('url_original') or ''}")
        if p["cara_a_cara"]:
            o.append("\nCara a cara: " + "; ".join(f"{x['partido']} ({x['fecha'][:4]})" for x in p["cara_a_cara"][:5]))
        o += ["", "| Pata | Modelo | Mercado | Realista | Cuota | Mejor | Respaldo | Perfil |", "|---|---|---|---|---|---|---|---|"]
        for x in p["mercados"]:
            if 0.55 <= (x["p_realista"] or x["p_modelo"]) <= 0.90:
                o.append(f"| {x['texto']} | {_pct(x['p_modelo'])} | {_pct(x['p_mercado'])} | {_pct(x['p_realista'])} | {x['cuota_mediana']} | {x['cuota_mejor']} | {x['respaldo']} | {x['perfil_liga'] or '-'} |")
    return "\n".join(o) + "\n"


def _medias(f: dict) -> str:
    m = f.get("medias") or {}
    return f"Tiros {m.get('tiros_favor')}/{m.get('tiros_contra')}, corners {m.get('corners_favor')}/{m.get('corners_contra')}, amarillas {m.get('amarillas_favor')}/{m.get('amarillas_contra')}, faltas {m.get('faltas_favor')}."


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", required=True)
    parser.add_argument("--league-ids", type=int, nargs="*")
    parser.add_argument("--sin-noticias", action="store_true")
    parser.add_argument("--refrescar-noticias", action="store_true", help="vuelve a buscar la prensa aunque el dossier de esa fecha ya la tenga")
    parser.add_argument("--fetch-odds", action="store_true", help="trae cuotas frescas en vez de usar la cache de build_voletas")
    parser.add_argument("--odds-max-age-hours", type=float, default=6.0)
    args = parser.parse_args()

    predicciones = cargar_predicciones(args.date)
    if args.league_ids:
        predicciones = [p for p in predicciones if p["league_id"] in set(args.league_ids)]
    if not predicciones:
        sys.exit(f"Sin predicciones de {args.date}: corre primero python -m scripts.generate_full_predictions --date {args.date}")
    conn = duckdb.connect(str(DB_PATH), read_only=True)
    settings = load_settings()
    perfil = cargar_perfil()
    if not perfil:
        print("Aviso: falta perfil_ligas_voleta.json; corre scripts.experiment_combinadas_liga")
    nombres = {r[0]: {"nombre": r[1], "pais": r[2]} for r in conn.execute("SELECT league_id, name, country FROM leagues").fetchall()}
    salida = PICKS_LOG_DIR / "dossiers" / args.date
    salida.mkdir(parents=True, exist_ok=True)
    por_liga: dict[int, list[dict]] = {}
    for p in predicciones:
        por_liga.setdefault(p["league_id"], []).append(p)
    cache: dict = {}
    if not args.refrescar_noticias:
        for previo in salida.glob("[0-9]*.json"):
            for pp in json.loads(previo.read_text(encoding="utf-8")).get("partidos", []):
                for lado in ("local", "visitante"):
                    if pp[lado].get("prensa"):
                        cache[pp[lado]["nombre"]] = pp[lado]["prensa"]
    indice = []
    client = None if args.sin_noticias else httpx.Client(headers={"User-Agent": "Mozilla/5.0"}, follow_redirects=True)
    for lid, partidos in sorted(por_liga.items()):
        print(f"{nombres.get(lid, {}).get('nombre')} ({len(partidos)} partidos)", flush=True)
        d = construir_liga(lid, partidos, conn, settings, perfil, args, nombres, cache, client)
        (salida / f"{lid}.json").write_text(json.dumps(d, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
        (salida / f"{lid}.md").write_text(markdown(d), encoding="utf-8")
        indice.append({"league_id": lid, "liga": d["liga"], "partidos": len(d["partidos"]), "avisos": sum(len(p["avisos"]) for p in d["partidos"])})
    if client:
        client.close()
    (salida / "indice.json").write_text(json.dumps(indice, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n{len(indice)} ligas, {sum(i['partidos'] for i in indice)} partidos. Carpeta: {salida}")


if __name__ == "__main__":
    main()
