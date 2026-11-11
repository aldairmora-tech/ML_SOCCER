"""Experimento aparte: voletas por region (propuesto por el usuario el 2026-11-11).

NO es parte de /voletas ni lo cambia: solo LEE el grupo de control de ese dia (picks_log/voletas_candidatos_<fecha>.json,
que arma scripts/build_voletas.py) y escribe en su propia carpeta, picks_log/regionales/. No toca voletas_<fecha>.json,
voletas_liquidacion_*, voletas_rendimiento.json ni el simulador.

Reglas (decididas por el usuario):
  - regiones amplias (REGIONES); Brasil A y Brasil B van separadas;
  - si una region no llega a 2 patas de partidos distintos con cuota total en rango, ese dia no tiene voleta: sin mixta;
  - las patas son las candidatas del modelo + mercado del control, sin revision de noticias. Mide la agrupacion, no el criterio;
  - mismo armado que el control (build_voletas.build_league_voletas, sin modificar): 2-3 patas de partidos distintos, cuota
    total en el rango del control, hasta VOLETAS_POR_REGION voletas sin repetir partido.

Liquidacion: resultado real a 90' y, a 1u plana, ROI a la cuota de publicacion (1xbet, cuota_ref del control) y a la cuota
de cierre (mediana de casas). Un dia bueno no prueba nada: la regla de oro pide varias ventanas.

Uso:
    python -m scripts.voletas_regionales armar --date 2026-11-14
    python -m scripts.voletas_regionales liquidar --date 2026-11-14
    python -m scripts.voletas_regionales resumen
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.build_voletas import build_league_voletas

REPO_ROOT = Path(__file__).resolve().parents[1]
PICKS_LOG_DIR = REPO_ROOT / "picks_log"
OUT_DIR = PICKS_LOG_DIR / "regionales"

REGIONES: dict[str, tuple[int, ...]] = {
    "Brasil A": (648,),
    "Brasil B": (651,),
    "España": (564, 567),
    "Inglaterra": (8, 9),
    "Nórdicas": (444, 573, 271, 292, 345),
    "Europa": (384, 82, 301, 72, 208, 462),
    "Sudamérica": (636, 663, 672, 764, 770),
    "Norteamérica": (743, 779),
    "Asia": (968, 1034, 989, 944),
    "UEFA": (2, 5, 2286),
}
REGION_DE_LIGA = {lid: region for region, ligas in REGIONES.items() for lid in ligas}
VOLETAS_POR_REGION = 2
MAX_PATAS = 3


def armar(control: dict) -> list[dict]:
    """Voletas por region con las patas candidatas del control. Una region sin combinacion valida queda sin voleta."""
    params = control.get("parametros", {})
    total_min, total_max = params.get("total_min", 1.80), params.get("total_max", 3.00)
    por_region: dict[str, list[dict]] = {}
    for leg in control["patas"].values():
        region = REGION_DE_LIGA.get(leg["league_id"])
        if region:
            por_region.setdefault(region, []).append(leg)
    voletas = []
    for region in REGIONES:
        legs = por_region.get(region, [])
        for i, v in enumerate(build_league_voletas(legs, total_min, total_max, VOLETAS_POR_REGION, MAX_PATAS), 1):
            patas = [dict(control["patas"][leg_id]) for leg_id in v["patas"]]
            voletas.append({"id": f"{region}-{i}", "region": region, "cuota_total": v["cuota_total"],
                            "p_estimada": v["p_estimada"], "p_modelo": v["p_modelo"], "patas": patas})
    return voletas


def ruta(fecha: str) -> Path:
    return OUT_DIR / f"voletas_regionales_{fecha}.json"


def liquidar_voleta(v: dict, results: dict[int, dict | None]) -> dict:
    from scripts.settle_voletas import settle_leg
    outcomes = []
    for p in v["patas"]:
        r = results.get(p["fixture_id"])
        try:
            outcomes.append(None if r is None else settle_leg(p, r))
        except (KeyError, ValueError):
            outcomes.append(None)
    gano = False if any(o is False for o in outcomes) else True if all(o is True for o in outcomes) else None
    cierres = [p.get("cierre") for p in v["patas"]]
    cierre_total = math.prod(cierres) if cierres and all(cierres) else None
    out = dict(v, resultado_patas=outcomes, gano=gano, cuota_cierre=None if cierre_total is None else round(cierre_total, 3))
    if gano is not None:
        out["profit_publicacion"] = round(v["cuota_total"] - 1 if gano else -1.0, 3)
        out["profit_cierre"] = None if cierre_total is None else round(cierre_total - 1 if gano else -1.0, 3)
    return out


def resumir(liquidadas: list[dict]) -> dict:
    """Por region y total: voletas decididas, ganadas, ROI a publicacion y a cierre (solo las que tienen cierre)."""
    grupos: dict[str, list[dict]] = {}
    for v in liquidadas:
        if v.get("gano") is None:
            continue
        grupos.setdefault(v["region"], []).append(v)
        grupos.setdefault("TOTAL", []).append(v)
    out = {}
    for nombre, vs in grupos.items():
        con_cierre = [v for v in vs if v.get("profit_cierre") is not None]
        out[nombre] = {
            "voletas": len(vs), "ganadas": sum(v["gano"] for v in vs),
            "roi_publicacion": round(sum(v["profit_publicacion"] for v in vs) / len(vs), 4),
            "con_cierre": len(con_cierre),
            "roi_cierre": round(sum(v["profit_cierre"] for v in con_cierre) / len(con_cierre), 4) if con_cierre else None,
        }
    return out


def cmd_armar(fecha: str, force: bool) -> None:
    control_path = PICKS_LOG_DIR / f"voletas_candidatos_{fecha}.json"
    if not control_path.exists():
        sys.exit(f"Falta {control_path.name}: es el control de /voletas (python -m scripts.build_voletas --date {fecha}).")
    out = ruta(fecha)
    if out.exists() and not force:
        sys.exit(f"{out.name} ya existe: se arma antes de los partidos y no se rehace. Usa --force solo si esta mal.")
    control = json.loads(control_path.read_text(encoding="utf-8"))
    voletas = armar(control)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"fecha": fecha, "generado": datetime.now().isoformat(timespec="seconds"),
                               "control": control_path.name, "control_generado": control.get("generado"),
                               "regiones": {k: list(v) for k, v in REGIONES.items()}, "voletas": voletas},
                              ensure_ascii=False, indent=2), encoding="utf-8")
    regiones = sorted({v["region"] for v in voletas})
    print(f"{fecha}: {len(voletas)} voletas en {len(regiones)} regiones ({', '.join(regiones) or 'ninguna'})")
    for v in voletas:
        print(f"  {v['id']}: cuota {v['cuota_total']}, p {v['p_estimada']:.0%}")
        for p in v["patas"]:
            print(f"     {p['partido']}: {p['texto']} @ {p['cuota_ref']}")


def cmd_liquidar(fecha: str) -> None:
    from ingest.config import load_settings
    from scripts.build_voletas import fetch_extra_odds
    from scripts.settle_picks import fetch_result
    from scripts.settle_voletas import cuota_cierre_pata
    path = ruta(fecha)
    if not path.exists():
        sys.exit(f"Falta {path.name}: arma primero con  python -m scripts.voletas_regionales armar --date {fecha}")
    data = json.loads(path.read_text(encoding="utf-8"))
    settings = load_settings()
    fids = sorted({p["fixture_id"] for v in data["voletas"] for p in v["patas"]})
    results = {fid: fetch_result(settings, fid) for fid in fids}
    odds = {fid: fetch_extra_odds(fid, 0.0) or [] for fid in fids if results.get(fid) is not None}
    for v in data["voletas"]:
        for p in v["patas"]:
            if p["fixture_id"] in odds:
                p["cierre"] = cuota_cierre_pata(p, odds[p["fixture_id"]])["cierre"]
    liquidadas = [liquidar_voleta(v, results) for v in data["voletas"]]
    (OUT_DIR / f"liquidacion_regionales_{fecha}.json").write_text(
        json.dumps({"fecha": fecha, "voletas": liquidadas, "resumen": resumir(liquidadas)}, ensure_ascii=False, indent=2), encoding="utf-8")
    for v in liquidadas:
        estado = {True: "GANO", False: "perdio", None: "pendiente"}[v["gano"]]
        print(f"  {v['id']:16} {estado:9} publicacion {v['cuota_total']}  cierre {v['cuota_cierre']}")
    cmd_resumen()


def cmd_resumen() -> None:
    todas = []
    for p in sorted(OUT_DIR.glob("liquidacion_regionales_*.json")):
        todas += json.loads(p.read_text(encoding="utf-8"))["voletas"]
    res = resumir(todas)
    fechas = len(list(OUT_DIR.glob("liquidacion_regionales_*.json")))
    (OUT_DIR / "rendimiento_regionales.json").write_text(json.dumps({"fechas": fechas, "por_region": res}, ensure_ascii=False, indent=2),
                                                         encoding="utf-8")
    fmt = lambda x: "  -  " if x is None else f"{x:+.1%}"
    print(f"\nAcumulado regionales, {fechas} fechas (modelo + mercado, sin revision; poca muestra = ruido):")
    for nombre in [*REGIONES, "TOTAL"]:
        if nombre in res:
            r = res[nombre]
            print(f"  {nombre:13} {r['ganadas']:3}/{r['voletas']:<3} ROI publicacion {fmt(r['roi_publicacion'])}  "
                  f"cierre {fmt(r['roi_cierre'])} ({r['con_cierre']} con cierre)")


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("armar")
    a.add_argument("--date", required=True)
    a.add_argument("--force", action="store_true")
    liq = sub.add_parser("liquidar")
    liq.add_argument("--date", required=True)
    sub.add_parser("resumen")
    args = parser.parse_args()
    if args.cmd == "armar":
        cmd_armar(args.date, args.force)
    elif args.cmd == "liquidar":
        cmd_liquidar(args.date)
    else:
        cmd_resumen()


if __name__ == "__main__":
    main()
