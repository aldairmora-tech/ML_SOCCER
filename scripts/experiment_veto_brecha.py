"""Experimento: ¿el descarte "mercado" de /voletas (modelo 9 pts o mas sobre el mercado) mejora el ROI en todas las familias?

Motivo: en vivo (02-09 nov 2026) las patas quitadas por categoria "mercado" rindieron -14.7% a cierre (n=140) y las que quedaron
+15% (n=51). El 2026-11-05 el mismo veto se probo solo en goles (24,041 patas): sin cambio de ROI, IC95 [-2.3, +1.8] pp.
Los descartes "cuota" (cuota bajo la minima) ya son la regla base R0, asi que no hay nada nuevo que probar ahi.

Criterio escrito antes de correr (mismo marco que scripts/experiment_seleccion_mercado.py, sin cambiar umbrales):
  R0 actual: p modelo 0.62-0.85 y cuota >= 1/p.
  V9 veto: R0 y ademas p modelo - p mercado sin margen < 0.09.
Familias: goles_under, goles_over, ambos_no, tarjetas_under, corners_over, corners_under. Una pata por partido y familia.
Metrica: ROI por pata a cuota mediana, 1u, delta V9 - R0 dentro de cada liga. Ventanas de prueba 2023-07/2024-06, 2024-07/2025-06,
2025-07/2026-06 (tarjetas: 2024-07 a hoy). Se aprueba una familia solo si: n>=300 y >=50 por ventana, delta > 0 en las 3 ventanas,
IC95 del bootstrap excluye el cero, Benjamini-Hochberg q<=0.10 entre las 6 familias, y delta > 0 en >=60% de las ligas con n>=20.

Uso:
    python -m scripts.experiment_veto_brecha
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import duckdb
import pandas as pd

import scripts.experiment_seleccion_mercado as base
from scripts.experiment_factores_voleta import DB, DIR, FAMILIAS, cuotas

OUT = base.REPO_ROOT / "picks_log" / "experiment_veto_brecha.json"
BRECHA = 0.09
_elegir_base = base.elegir


def elegir(c: pd.DataFrame, regla: str) -> pd.DataFrame:
    if regla == "V9_veto":
        return _elegir_base(c[(c.p - c.mk) < BRECHA], "R0")
    return _elegir_base(c, regla)


def main() -> None:
    base.elegir = elegir
    conn = duckdb.connect(str(DB), read_only=True)
    pred = pd.concat([pd.DataFrame(json.loads(p.read_text(encoding="utf-8"))) for p in sorted(DIR.glob("*.json"))], ignore_index=True)
    pred["starting_at"] = pd.to_datetime(pred.starting_at)
    pred["corners"] = pred.corners.where(pred.corners.notna(), None)
    pred["tarjetas"] = pred.tarjetas.where(pred.tarjetas.notna(), None)
    c = base.candidatas(pred, cuotas(conn, ",".join(map(str, sorted(pred.league_id.unique())))))
    celdas = [base.evaluar(c, "V9_veto", f, seed=900 + j) for j, f in enumerate(FAMILIAS)]
    con = sorted([x for x in celdas if x["tiene_muestra"] and x["p"] is not None], key=lambda x: x["p"])
    corte = max([i for i, x in enumerate(con, 1) if x["p"] <= 0.10 * i / len(con)], default=0)
    for i, x in enumerate(con, 1):
        x["bh"] = i <= corte
    for x in celdas:
        x["aprobada"] = bool(x.get("bh") and x.get("c_signo") and x.get("c_ic") and x.get("c_ligas"))
    # cuanto saca el veto y como rinden las patas que saca (descriptivo)
    r0 = _elegir_base(c, "R0")
    r0["brecha"] = r0.p - r0.mk
    sacadas = r0[r0.brecha >= BRECHA]
    desc = {f: {"r0": len(g), "sacadas": int((g.brecha >= BRECHA).sum()),
                "roi_sacadas": float(g[g.brecha >= BRECHA].roi.mean()) if (g.brecha >= BRECHA).any() else None,
                "roi_quedan": float(g[g.brecha < BRECHA].roi.mean()) if (g.brecha < BRECHA).any() else None}
            for f, g in r0[r0.starting_at >= "2023-07-01"].groupby("familia")}
    OUT.write_text(json.dumps({"criterio": "ver docstring", "brecha": BRECHA, "descriptivo_desde_2023_07": desc, "celdas": celdas},
                              ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    print(f"celdas con muestra {len(con)} de {len(celdas)}; aprobadas {sum(x['aprobada'] for x in celdas)}; pasan BH {corte}")
    for x in celdas:
        if x["delta"] is None:
            print(x["familia"], "sin datos")
            continue
        v = " ".join(f"{w['delta']:+.3f}({w['n']})" if w["delta"] is not None else "-" for w in x["ventanas"])
        print(f"{x['familia']:15} | {v} | delta {x['delta']:+.3f} ic [{x['ic95'][0]:+.3f},{x['ic95'][1]:+.3f}] p {x['p']:.4f} n {x['n']}/{x['n_r0']} "
              f"ligas {x['ligas_mejor']}/{x['ligas']} hit {x['acierto']:.3f}/{x['acierto_r0']:.3f}"
              + (" MUESTRA" if x["tiene_muestra"] else "") + (" APROBADA" if x["aprobada"] else ""))
    print("\nDesde 2023-07, patas R0 que saca el veto:")
    for f, d in desc.items():
        print(f"  {f:15} R0 {d['r0']:6} sacadas {d['sacadas']:5}  roi sacadas {d['roi_sacadas']}  roi quedan {d['roi_quedan']}")


if __name__ == "__main__":
    main()
