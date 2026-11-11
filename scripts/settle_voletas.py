"""Liquida las voletas de una fecha contra el resultado real (API, misma
lectura de 90' que scripts/settle_picks.py) y compara las dos versiones:

  - FINAL (picks_log/voletas_<fecha>.json): las que salieron tras la capa
    cualitativa del skill /voletas;
  - PRELIMINAR (picks_log/voletas_candidatos_<fecha>.json): las que armo el
    script solo con modelo + mercado.

Si con el tiempo la FINAL no le gana a la PRELIMINAR, la capa cualitativa no
aporta y hay que decirlo (regla de oro: nada se da por bueno sin varias
ventanas). El acumulado queda en picks_log/voletas_rendimiento.json.

Las dos versiones se comparan tambien a cuota de cierre, porque la FINAL se liquida con la cuota real y la
PRELIMINAR con una de referencia: solo el cierre pone a ambas sobre la misma base y cubre las voletas sin cuota real.
Cada pata quitada o agregada se mide por categoria de motivo, a 1u plana y a cuota de cierre.

Uso:
    python -m scripts.settle_voletas --date 2026-11-02
    python -m scripts.settle_voletas --date 2026-11-06 --verificar   # antes de publicar, sin consultar la API
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ingest.config import load_settings
from scripts.build_voletas import aggregate, fetch_extra_odds, normalize_quotes
from scripts.settle_picks import fetch_result

REPO_ROOT = Path(__file__).resolve().parents[1]
PICKS_LOG_DIR = REPO_ROOT / "picks_log"
SUMMARY_PATH = PICKS_LOG_DIR / "voletas_rendimiento.json"

CATEGORIAS = {"bajas", "momento", "calendario", "estilo", "tecnicos", "condiciones", "arbitro",
              "mercado", "datos", "cuota", "regla_riesgo", "fecha", "otro"}


def cuota_cierre_pata(leg: dict, rows: list[dict]) -> dict:
    """Mediana de cierre de la pata (2 casas o mas) y cuanto mejor o peor fue la cuota jugada."""
    quotes = normalize_quotes(rows).get((leg["mercado"], leg["seleccion"], leg.get("linea")))
    agg = aggregate(quotes, 2) if quotes else None
    if not agg:
        return {"cierre": None, "clv": None}
    jugada = leg.get("cuota_jugada")
    return {"cierre": agg["mediana"], "clv": round(jugada / agg["mediana"] - 1, 4) if jugada else None}


def agregar_cierres(voletas: list[dict], descartes: list[dict], results: dict[int, dict | None], odds_cache: dict[int, list] | None = None) -> dict:
    """Solo con el partido terminado: el endpoint pre-match devuelve la ultima cuota previa al inicio."""
    clvs = []
    odds_cache = {} if odds_cache is None else odds_cache
    for leg in [p for v in voletas for p in v["patas"]] + descartes:
        fid = leg.get("fixture_id")
        if not leg.get("mercado") or results.get(fid) is None:
            continue  # los descartes antiguos solo traen texto, sin mercado ni partido
        if fid not in odds_cache:
            odds_cache[fid] = fetch_extra_odds(fid, 0.0) or []
        leg.update(cuota_cierre_pata(leg, odds_cache[fid]))
        if leg.get("clv") is not None:
            clvs.append(leg["clv"])
    return {"patas_jugadas_con_cierre": len(clvs), "clv_medio": round(sum(clvs) / len(clvs), 4) if clvs else None,
            "patas_mejor_que_cierre": sum(c > 0 for c in clvs)}


def settle_leg(leg: dict, r: dict) -> bool | None:
    mk, sel, line = leg["mercado"], leg["seleccion"], leg["linea"]
    family = "goals" if mk in ("1x2", "dc", "btts") or mk.startswith("goals") else mk.split("_")[0]
    h, a = {"goals": (r["home_goals"], r["away_goals"]),
            "corners": (r["corners_home"], r["corners_away"]),
            "cards": (r["cards_home"], r["cards_away"])}[family]
    if h is None or a is None:
        return None
    if mk in ("1x2", "corners_1x2"):
        return {"home": h > a, "draw": h == a, "away": h < a}[sel]
    if mk == "dc":
        return {"1X": h >= a, "X2": h <= a, "12": h != a}[sel]
    if mk == "btts":
        return (h > 0 and a > 0) == (sel == "yes")
    if mk.endswith("_total"):
        return (h + a > line) == (sel == "over")
    if mk.endswith("_team_home"):
        return (h > line) == (sel == "over")
    if mk.endswith("_team_away"):
        return (a > line) == (sel == "over")
    if mk.endswith("_ah"):
        return (h - a + line > 0) == (sel == "home")
    raise ValueError(mk)


def settle_voletas(voletas: list[dict], legs_lookup, results: dict[int, dict | None]) -> tuple[list[dict], dict]:
    settled, stake_sum, profit_sum, won, pending = [], 0.0, 0.0, 0, 0
    for v in voletas:
        legs = [legs_lookup(x) for x in v["patas"]]
        outcomes = []
        for leg in legs:
            r = results.get(leg["fixture_id"])
            outcomes.append(None if r is None else settle_leg(leg, r))
        out = dict(v, resultado_patas=outcomes)
        if any(o is False for o in outcomes):
            out["gano"] = False
        elif all(o is True for o in outcomes):
            out["gano"] = True
        else:
            out["gano"] = None
            pending += 1
            settled.append(out)
            continue
        won += out["gano"]
        if v.get("cuota_total") is None or (v["patas"] and isinstance(v["patas"][0], dict) and not es_cuota_real(v)):
            # voleta sin la cuota real jugada: cuenta como acierto/fallo, no como profit. Las preliminares (patas por indice)
            # usan su cuota de referencia a proposito: es la comparacion solo-modelo, no ganancia real.
            out["profit"] = None
            settled.append(out)
            continue
        stake = float(v.get("stake", 1.0))
        cuota = float(v.get("cuota_total"))
        out["profit"] = stake * (cuota - 1) if out["gano"] else -stake
        stake_sum += stake
        profit_sum += out["profit"]
        settled.append(out)
    n = sum(1 for s in settled if s["gano"] is not None)
    return settled, {"liquidadas": n, "ganadas": won, "pendientes": pending, "stake": stake_sum,
                     "profit": round(profit_sum, 3), "roi": round(profit_sum / stake_sum, 4) if stake_sum else None}


def clave_pata(leg: dict) -> tuple:
    return leg.get("fixture_id"), leg.get("mercado"), leg.get("seleccion"), leg.get("linea")


def rendimiento_a_cierre(settled: list[dict], legs_lookup) -> dict:
    """ROI de cada voleta decidida, a 1u y al producto de los cierres de sus patas."""
    n, ganadas, profit, sin_cierre = 0, 0, 0.0, 0
    for v in settled:
        if v["gano"] is None:
            continue
        cierres = [legs_lookup(x).get("cierre") for x in v["patas"]]
        if not all(cierres):
            sin_cierre += 1
            continue
        n += 1
        ganadas += v["gano"]
        total = 1.0
        for c in cierres:
            total *= c
        profit += total - 1 if v["gano"] else -1.0
    return {"voletas": n, "ganadas": ganadas, "sin_cierre": sin_cierre, "profit": round(profit, 3), "roi": round(profit / n, 4) if n else None}


def _patas_control(cand: dict | None) -> dict:
    if not cand:
        return {}
    legs = (cand["patas"][i] for v in cand["voletas_preliminares"] for i in v["patas"])
    return {clave_pata(l): l for l in legs}


def _patas_final(final: dict) -> list[dict]:
    return [p for v in final["voletas"] for p in v["patas"]]


def faltantes_registro(cand: dict | None, final: dict) -> list[str]:
    """Lo que impediria medir la capa cualitativa de ese dia."""
    if not cand:
        return ["Falta voletas_candidatos de la fecha: no hay voleta solo del modelo para comparar."]
    control = _patas_control(cand)
    finales = {clave_pata(p) for p in _patas_final(final)}
    descartes = {clave_pata(d) for d in final.get("descartadas", [])}
    out = []
    for d in final.get("descartadas", []):
        if d.get("categoria") not in CATEGORIAS:
            out.append(f"Descarte sin categoria valida: {d.get('partido')} - {d.get('texto') or d.get('pata')} ({d.get('categoria')})")
    for k, leg in control.items():
        if k not in finales and k not in descartes:
            out.append(f"El modelo la eligio, no esta en la final ni en descartadas: {leg['partido']} - {leg['texto']}")
    for p in _patas_final(final):
        if clave_pata(p) not in control and p.get("categoria_cambio") not in CATEGORIAS:
            out.append(f"Pata agregada sin categoria_cambio valida: {p.get('partido')} - {p.get('texto')}")
    return out


# Factores que ya se midieron contra el mercado sin efecto: bajas y ausentes, XI y rotacion, motivacion y necesidad,
# fin de temporada, calendario y carga, tecnico nuevo, viaje y altura (experiment_voleta_previa, experiment_xi_jugadores,
# experiment_factores_voleta, experiment_fin_temporada, experiment_viaje_altitud). Van en la lectura como contexto, con
# impacto 0. Post-mortem 2026-11-09: las 21 patas a las que estos factores subieron la probabilidad acertaron 62%, contra
# 75% del resto (108 patas, 02-08/11); un equipo con bajas atras recibe mas goles, no menos.
FACTORES_SIN_PESO = ("baja", "ausen", "lesion", "sancion", "rotacion", "alinea", "xi", "once", "motivacion",
                     "necesidad", "descenso", "fin de temporada", "calendario", "carga", "descanso", "tecnico", "entrenador",
                     "viaje", "altitud", "altura")


def _normalizar(texto: str) -> str:
    import unicodedata
    plano = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode().lower()
    return " " + "".join(c if c.isalnum() else " " for c in plano) + " "


def _factor_sin_peso(nombre: str) -> bool:
    n = _normalizar(nombre)
    return any(f" {clave}" in n for clave in FACTORES_SIN_PESO)


def faltas_criterio(cand: dict | None, final: dict) -> list[str]:
    """Regla del post-mortem 2026-11-09 que la voleta final debe cumplir antes de publicar."""
    out = []
    for p in _patas_final(final):
        for f in p.get("factores") or []:
            if f.get("impacto") and _factor_sin_peso(f.get("factor", "")):
                out.append(f"Factor sin peso con impacto {f['impacto']:+}: {p.get('partido')} - {p.get('texto')} ({f.get('factor')}). "
                           "Ponlo en 0 y recalcula p_ajustada y cuota_minima.")
    return out


def _fila_cambio(accion: str, leg: dict, categoria: str, results: dict[int, dict | None]) -> dict:
    r = results.get(leg.get("fixture_id"))
    acierto = None
    if r is not None and leg.get("mercado"):
        try:
            acierto = settle_leg(leg, r)
        except (KeyError, ValueError):
            acierto = None
    cierre = leg.get("cierre")
    profit = None if acierto is None or not cierre else round(cierre - 1 if acierto else -1.0, 3)
    return {"accion": accion, "categoria": categoria, "partido": leg.get("partido"), "texto": leg.get("texto"),
            "motivo": leg.get("motivo"), "acierto": acierto, "cierre": cierre, "profit_a_cierre": profit}


def medir_cambios(cand: dict | None, final: dict, results: dict[int, dict | None]) -> list[dict]:
    """Patas que la capa cualitativa quito o agrego frente a la voleta del modelo."""
    control = _patas_control(cand)
    finales = {clave_pata(p) for p in _patas_final(final)}
    descartes = [d for d in final.get("descartadas", []) if d.get("fixture_id") and d.get("mercado")]
    rows = [_fila_cambio("quitada", d, d.get("categoria") or "sin_categoria", results) for d in descartes]
    vistos = {clave_pata(d) for d in descartes}
    rows += [_fila_cambio("quitada", l, "sin_motivo", results) for k, l in control.items() if k not in finales and k not in vistos]
    if cand:
        rows += [_fila_cambio("agregada", p, p.get("categoria_cambio") or "sin_categoria", results)
                 for p in _patas_final(final) if clave_pata(p) not in control]
    return rows


def roi_por_pata(pares: list[tuple[bool | None, float | None]]) -> float | None:
    """ROI medio a 1u y cuota de cierre de patas (acierto, cierre); ignora las que no tienen ambos."""
    profits = [(c - 1 if a else -1.0) for a, c in pares if a is not None and c]
    return round(sum(profits) / len(profits), 4) if profits else None


def patas_con_resultado(settled: list[dict], legs_lookup) -> list[tuple[bool | None, float | None]]:
    return [(o, legs_lookup(x).get("cierre")) for v in settled for x, o in zip(v["patas"], v["resultado_patas"])]


def resumir_cambios(rows: list[dict], base_quitadas: float | None = None, base_agregadas: float | None = None) -> dict:
    """Aporte de cada categoria contra una base del mismo dia, a 1u y cuota de cierre:
      - quitada: ROI medio de las patas que se jugaron (final) menos lo que dio la quitada;
      - agregada: lo que dio la agregada menos el ROI medio de las patas que proponia el modelo (preliminar).
    Si quitar o agregar no cambia nada, el aporte esperado es 0. aporte_vs_cero es la medida anterior (quitadas contra
    no apostar): sale positiva casi siempre porque toda pata a cierre pierde el margen, por eso ya no decide nada.
    Sin base del dia esa parte queda fuera y *_vs_base dice cuantas patas entraron.
    Solo mide las patas con cierre, y *_con_cierre dice cuantas son: la API no cotiza todas las lineas ni UEFA."""
    out: dict[str, dict] = {}
    for row in rows:
        cat = out.setdefault(row["categoria"], {"quitadas": 0, "quitadas_acertaron": 0, "quitadas_con_cierre": 0, "profit_quitadas": 0.0,
                                                "agregadas": 0, "agregadas_acertaron": 0, "agregadas_con_cierre": 0, "profit_agregadas": 0.0,
                                                "quitadas_vs_base": 0, "agregadas_vs_base": 0, "aporte": 0.0})
        tipo = "quitadas" if row["accion"] == "quitada" else "agregadas"
        if row["acierto"] is None:
            continue
        cat[tipo] += 1
        cat[f"{tipo}_acertaron"] += row["acierto"]
        profit = row["profit_a_cierre"]
        if profit is None:
            continue
        cat[f"{tipo}_con_cierre"] += 1
        cat[f"profit_{tipo}"] = round(cat[f"profit_{tipo}"] + profit, 3)
        base = base_quitadas if tipo == "quitadas" else base_agregadas
        if base is not None:
            cat[f"{tipo}_vs_base"] += 1
            cat["aporte"] = round(cat["aporte"] + (base - profit if tipo == "quitadas" else profit - base), 3)
    for cat in out.values():
        cat["aporte_vs_cero"] = round(cat["profit_agregadas"] - cat["profit_quitadas"], 3)
    return out


def acumular_cambios(por_fecha: dict) -> dict:
    total: dict[str, dict] = {}
    for dia in por_fecha.values():
        for name, cat in dia.get("cambios", {}).items():
            acc = total.setdefault(name, {})
            for k, v in cat.items():
                acc[k] = round(acc.get(k, 0) + v, 3)
    return total


def es_cuota_real(v: dict) -> bool:
    """La cuota_total la jugo el usuario: registrada con registrar_voleta (jugada=True) o con cuota_jugada en todas las patas.
    Las voletas del 2026-11-02 traen cuota_total de referencia del script (la de las 2 a.m.), no jugada: no cuentan."""
    if not v.get("cuota_total") or v.get("jugada") is False:
        return False
    patas = [p for p in v.get("patas", []) if isinstance(p, dict)]
    return v.get("jugada") is True or bool(patas) and all(p.get("cuota_jugada") for p in patas)


def clv_voleta(v: dict) -> float | None:
    """Cuota total registrada contra el producto de los cierres de sus patas. Positivo: se jugo mejor que el cierre."""
    cierres = [p.get("cierre") for p in v.get("patas", [])]
    if not es_cuota_real(v) or not cierres or not all(cierres):
        return None
    total = 1.0
    for c in cierres:
        total *= c
    return round(float(v["cuota_total"]) / total - 1, 4)


# Regla de parada, fijada el 2026-11-11 antes de ver mas datos (el usuario la pidio para no decidir por la ultima semana).
# Mide la voleta FINAL a cuota de cierre (la seleccion) y la cuota registrada contra el cierre (el precio).
AVISO_CLV_MIN = 50       # voletas con cuota real: si el CLV medio es <= 0, la cuota no le gana al cierre
REVISION_1 = 150         # voletas finales a cierre: ROI < 0 y CLV <= 0 o sin datos -> bajar la apuesta a la mitad
REVISION_2 = 300         # ROI < 0 -> dejar de apostar dinero real y seguir solo midiendo
NIVEL_IC = 0.90          # evidencia a favor: desde REVISION_1, IC90 del ROI por encima de 0 y CLV medio > 0


def semaforo(liquidaciones: list[dict], reps: int = 2000, seed: int = 7) -> dict:
    """Estado de la regla de parada con todas las liquidaciones guardadas."""
    import random
    profits, clvs = [], []
    for rep in liquidaciones:
        for v in (rep.get("final") or {}).get("voletas", []):
            if v.get("gano") is None:
                continue
            cierres = [p.get("cierre") for p in v.get("patas", [])]
            if cierres and all(cierres):
                total = 1.0
                for c in cierres:
                    total *= c
                profits.append(total - 1 if v["gano"] else -1.0)
            clv = clv_voleta(v)
            if clv is not None:
                clvs.append(clv)
    n, n_clv = len(profits), len(clvs)
    roi = sum(profits) / n if n else None
    clv_medio = sum(clvs) / n_clv if n_clv else None
    ic = None
    if n >= 2:
        rng = random.Random(seed)
        medias = sorted(sum(rng.choice(profits) for _ in range(n)) / n for _ in range(reps))
        a = (1 - NIVEL_IC) / 2
        ic = [round(medias[int(a * reps)], 4), round(medias[int((1 - a) * reps) - 1], 4)]
    avisos = []
    if n_clv >= AVISO_CLV_MIN and clv_medio <= 0:
        avisos.append(f"Con {n_clv} voletas con cuota real, la cuota jugada no le gana al cierre (CLV medio {clv_medio:+.1%}).")
    if n_clv < AVISO_CLV_MIN:
        avisos.append(f"Solo {n_clv} voletas con cuota real registrada; hacen falta {AVISO_CLV_MIN} para leer el CLV.")
    clv_ok = clv_medio is not None and n_clv >= AVISO_CLV_MIN and clv_medio > 0
    if n >= REVISION_2 and roi < 0:
        estado = "parar"
        accion = f"{n} voletas con ROI a cierre {roi:+.1%}: dejar de apostar dinero real y seguir solo midiendo."
    elif n >= REVISION_1 and roi < 0 and not clv_ok:
        estado = "bajar"
        accion = f"{n} voletas con ROI a cierre {roi:+.1%} y sin CLV positivo: bajar la apuesta a la mitad."
    elif n >= REVISION_1 and ic and ic[0] > 0 and clv_ok:
        estado = "a_favor"
        accion = f"{n} voletas, IC90 del ROI [{ic[0]:+.1%}, {ic[1]:+.1%}] sobre 0 y CLV {clv_medio:+.1%}: hay evidencia a favor."
    elif n >= REVISION_1:
        estado = "seguir"
        accion = f"{n} voletas, ROI a cierre {roi:+.1%}: sin motivo para cambiar la apuesta; sigue midiendo hasta {REVISION_2}."
    else:
        estado = "falta_muestra"
        accion = f"{n} de {REVISION_1} voletas finales a cierre: todavia no se decide nada."
    return {"estado": estado, "accion": accion, "voletas_a_cierre": n, "roi_a_cierre": None if roi is None else round(roi, 4),
            "ic90_roi": ic, "voletas_con_cuota_real": n_clv, "clv_medio": None if clv_medio is None else round(clv_medio, 4),
            "voletas_mejor_que_cierre": sum(c > 0 for c in clvs), "avisos": avisos,
            "regla": {"aviso_clv_min": AVISO_CLV_MIN, "revision_1": REVISION_1, "revision_2": REVISION_2, "nivel_ic": NIVEL_IC}}


def acumular_a_cierre(por_fecha: dict) -> dict:
    """Solo fechas con ambas versiones: comparar conjuntos de dias distintos no diria nada."""
    dias = [d for d in por_fecha.values() if d.get("preliminar_a_cierre") and d.get("final_a_cierre")]
    out = {"fechas_comparables": len(dias)}
    for k in ("preliminar", "final"):
        rows = [d[f"{k}_a_cierre"] for d in dias]
        n, profit = sum(r["voletas"] for r in rows), sum(r["profit"] for r in rows)
        out[k] = {"voletas": n, "ganadas": sum(r["ganadas"] for r in rows), "profit": round(profit, 3), "roi": round(profit / n, 4) if n else None}
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", required=True)
    parser.add_argument("--verificar", action="store_true", help="revisa que el dia se pueda medir, sin consultar la API")
    args = parser.parse_args()

    cand_path = PICKS_LOG_DIR / f"voletas_candidatos_{args.date}.json"
    final_path = PICKS_LOG_DIR / f"voletas_{args.date}.json"
    cand = json.loads(cand_path.read_text(encoding="utf-8")) if cand_path.exists() else None
    final = json.loads(final_path.read_text(encoding="utf-8")) if final_path.exists() else None
    if not cand and not final:
        sys.exit(f"No hay voletas para {args.date}")
    if args.verificar:
        if not final:
            sys.exit(f"Falta voletas_{args.date}.json")
        faltan = faltantes_registro(cand, final) + faltas_criterio(cand, final)
        for f in faltan:
            print(f"FALTA: {f}")
        if faltan:
            sys.exit(1)
        print(f"{args.date}: control y motivos completos.")
        return

    fixture_ids = set()
    if cand:
        fixture_ids |= {cand["patas"][i]["fixture_id"] for v in cand["voletas_preliminares"] for i in v["patas"]}
    if final:
        fixture_ids |= {p["fixture_id"] for v in final["voletas"] for p in v["patas"]}
        fixture_ids |= {p["fixture_id"] for p in final.get("descartadas", []) if p.get("fixture_id")}
    settings = load_settings()
    results = {fid: fetch_result(settings, fid) for fid in sorted(fixture_ids)}

    report = {"fecha": args.date}
    odds_cache: dict[int, list] = {}
    base_modelo = base_jugadas = None
    if cand:
        legs = [{"patas": [cand["patas"][i] for v in cand["voletas_preliminares"] for i in v["patas"]]}]
        agregar_cierres(legs, [], results, odds_cache)
        s, summary = settle_voletas(cand["voletas_preliminares"], lambda i: cand["patas"][i], results)
        report["preliminar"] = {"resumen": summary, "a_cierre": rendimiento_a_cierre(s, lambda i: cand["patas"][i]), "voletas": s}
        base_modelo = roi_por_pata(patas_con_resultado(s, lambda i: cand["patas"][i]))
    if final:
        descartes = final.get("descartadas", [])
        cierre = agregar_cierres(final["voletas"], descartes, results, odds_cache)
        s, summary = settle_voletas(final["voletas"], lambda p: p, results)
        report["final"] = {"resumen": summary | cierre, "a_cierre": rendimiento_a_cierre(s, lambda p: p), "voletas": s, "descartes_con_cierre": descartes}
        base_jugadas = roi_por_pata(patas_con_resultado(s, lambda p: p))
        cambios = medir_cambios(cand, final, results)
        report["cambios"] = {"detalle": cambios, "por_categoria": resumir_cambios(cambios, base_jugadas, base_modelo),
                             "base": {"roi_pata_jugadas": base_jugadas, "roi_pata_modelo": base_modelo},
                             "faltantes": faltantes_registro(cand, final)}

    (PICKS_LOG_DIR / f"voletas_liquidacion_{args.date}.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    history = json.loads(SUMMARY_PATH.read_text(encoding="utf-8")) if SUMMARY_PATH.exists() else {"por_fecha": {}}
    dia = {k: report[k]["resumen"] for k in ("preliminar", "final") if k in report}
    dia |= {f"{k}_a_cierre": report[k]["a_cierre"] for k in ("preliminar", "final") if k in report}
    if "cambios" in report:
        dia["cambios"] = report["cambios"]["por_categoria"]
    history["por_fecha"][args.date] = dia
    history["acumulado_a_cierre"] = acumular_a_cierre(history["por_fecha"])
    history["acumulado_cambios"] = acumular_cambios(history["por_fecha"])
    for k in ("preliminar", "final"):
        rows = [d[k] for d in history["por_fecha"].values() if k in d]
        stake = sum(r["stake"] for r in rows)
        profit = sum(r["profit"] for r in rows)
        history[f"acumulado_{k}"] = {
            "fechas": len(rows), "voletas": sum(r["liquidadas"] for r in rows), "ganadas": sum(r["ganadas"] for r in rows),
            "stake": stake, "profit": round(profit, 3), "roi": round(profit / stake, 4) if stake else None,
        }
    liquidaciones = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(PICKS_LOG_DIR.glob("voletas_liquidacion_*.json"))]
    history["semaforo"] = semaforo(liquidaciones)
    SUMMARY_PATH.write_text(json.dumps(history, indent=2, ensure_ascii=False), encoding="utf-8")

    for k in ("preliminar", "final"):
        if k in report:
            r = report[k]["resumen"]
            print(f"{k.upper():10s} {r['ganadas']}/{r['liquidadas']} ganadas, {r['pendientes']} pendientes, profit {r['profit']:+.2f}u, ROI {r['roi']}")
            if r.get("patas_jugadas_con_cierre"):
                print(f"  contra cierre: {r['patas_jugadas_con_cierre']} patas jugadas, media {r['clv_medio']:+.2%}, {r['patas_mejor_que_cierre']} mejor que el cierre")
            c = report[k]["a_cierre"]
            print(f"  a cuota de cierre: {c['ganadas']}/{c['voletas']} ganadas, {c['sin_cierre']} sin cierre, profit {c['profit']:+.2f}u, ROI {c['roi']}")
        if f"acumulado_{k}" in history:
            print(f"  acumulado: {history[f'acumulado_{k}']}")
    if "cambios" in report:
        b = report["cambios"]["base"]
        fmt = lambda x: "sin dato" if x is None else f"{x:+.1%}"
        print(f"  base del dia por pata a cierre: jugadas {fmt(b['roi_pata_jugadas'])}, modelo {fmt(b['roi_pata_modelo'])}")
        for name, cat in sorted(report["cambios"]["por_categoria"].items()):
            print(f"  {name}: quitadas {cat['quitadas_acertaron']}/{cat['quitadas']} acertaron ({cat['profit_quitadas']:+.2f}u en {cat['quitadas_con_cierre']} con cierre), "
                  f"agregadas {cat['agregadas_acertaron']}/{cat['agregadas']} ({cat['profit_agregadas']:+.2f}u en {cat['agregadas_con_cierre']}), "
                  f"aporte vs base {cat['aporte']:+.2f}u ({cat['quitadas_vs_base'] + cat['agregadas_vs_base']} patas)")
        for f in report["cambios"]["faltantes"]:
            print(f"  FALTA: {f}")
    if "final" in report:
        sin_cuota = sum(1 for v in report["final"]["voletas"] if v.get("cuota_total") is None)
        if sin_cuota:
            print(f"  {sin_cuota} voletas sin cuota real: no entran en el ROI real, solo en el de cierre.")
    print(f"  acumulado a cierre: {history['acumulado_a_cierre']}")
    sem = history["semaforo"]
    print(f"REGLA DE PARADA [{sem['estado']}]: {sem['accion']}")
    for a in sem["avisos"]:
        print(f"  {a}")
    if "final" in report:
        sin_registro = [v["id"] for v in report["final"]["voletas"] if v.get("jugada") is None and not v.get("cuota_total")]
        if sin_registro:
            print(f"  Sin registro: {', '.join(sin_registro)}. Pide la cuota total o si no se jugaron (registrar_voleta).")


if __name__ == "__main__":
    main()
