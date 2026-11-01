"""Experimento 2026-10-30, La Liga (564): re-entrenar CADA temporada +
barrido de half-life de Corners.

Los backtests anteriores entrenan el modelo una vez por bloque de 2 anios
(cortes 2021-10-24 / 2023-10-24 / 2025-10-24), asi que la segunda temporada
de cada bloque se predice con un modelo de 1-2 anios de antiguedad. Aca cada
temporada (2021-22 .. 2025-26) se predice con un modelo entrenado justo
antes de empezar, como si produccion re-entrenara una vez por anio.

Configs:
  - "prod": exactamente produccion (LEAGUE_REGISTRY[564], half-life 90).
  - "hl<N>": Corners con corners_form_half_life_days=N (todo lo demas igual).
    Nunca se habia barrido en La Liga (si en Uruguay, Dinamarca, Noruega...).

Cada corrida vuelca TODAS las combinaciones (min_ev=-1) a
picks_log/laliga_refit/<config>_<temporada>.json para analizar cualquier
regla de seleccion despues sin re-correr.

Sirve para cualquier liga con --league-id (default 564; las otras ligas
guardan en picks_log/annual_refit_<liga>/).

Uso:
    python -m scripts.experiment_la_liga_annual_refit --run [--configs prod,hl45]
    python -m scripts.experiment_la_liga_annual_refit --analyze
    python -m scripts.experiment_la_liga_annual_refit --league-id 770 --run --analyze --configs prod
"""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import duckdb

from scripts.backtest_double_chance import bootstrap_ci
from scripts.backtest_historical_roi_v1 import DB_PATH, backtest_league
from scripts.train_corners_single_league import CORNERS_FEATURE_NAMES, build_corners_rows

LEAGUE_ID = 564
PICKS_LOG_DIR = Path(__file__).resolve().parents[1] / "picks_log"
OUT_DIR = PICKS_LOG_DIR / "laliga_refit"


def set_league(league_id: int) -> None:
    global LEAGUE_ID, OUT_DIR
    LEAGUE_ID = league_id
    OUT_DIR = PICKS_LOG_DIR / ("laliga_refit" if league_id == 564 else f"annual_refit_{league_id}")
SEASONS = [
    # 2018-19 .. 2020-21 agregadas 2026-10-30 (1X2 con etiquetas "1/X/2" ya se
    # cargan); las ligas corridas antes solo tienen 2021-22 en adelante.
    ("2018-19", datetime(2018, 10, 24), datetime(2019, 10, 24)),
    ("2019-20", datetime(2019, 10, 24), datetime(2020, 10, 24)),
    ("2020-21", datetime(2020, 10, 24), datetime(2021, 10, 24)),
    ("2021-22", datetime(2021, 10, 24), datetime(2022, 10, 24)),
    ("2022-23", datetime(2022, 10, 24), datetime(2023, 10, 24)),
    ("2023-24", datetime(2023, 10, 24), datetime(2024, 10, 24)),
    ("2024-25", datetime(2024, 10, 24), datetime(2025, 10, 24)),
    ("2025-26", datetime(2025, 10, 24), datetime(2026, 10, 25)),
]
HALF_LIVES = [30.0, 45.0, 60.0, 120.0, 180.0, 250.0]
KEEP_FIELDS = ("fixture_id", "market", "seleccion", "linea", "p_modelo", "cuota", "ev", "n_bookmakers", "gano", "profit")


def corners_override(half_life: float):
    return (
        lambda conn, rows, lid, vr, _hl=half_life: build_corners_rows(conn, rows, lid, corners_form_half_life_days=_hl, virtual_row=vr),
        CORNERS_FEATURE_NAMES,
    )


def config_kwargs(name: str) -> dict:
    if name == "prod":
        return {}
    if name.startswith("hl"):
        return {"corners_override": corners_override(float(name[2:]))}
    raise ValueError(name)


def run(configs: list[str], from_season: str | None = None) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    conn = duckdb.connect(str(DB_PATH), read_only=True)
    as_of = datetime.now()
    for name in configs:
        for season, cutoff, test_end in SEASONS:
            path = OUT_DIR / f"{name}_{season}.json"
            if path.exists() or (from_season and season < from_season):
                continue
            picks, stats = backtest_league(conn, LEAGUE_ID, cutoff, test_end=test_end, min_ev=-1.0, as_of=as_of, **config_kwargs(name))
            path.write_text(json.dumps({"stats": stats, "picks": [{k: p.get(k) for k in KEEP_FIELDS} for p in picks]}), encoding="utf-8")
            print(f"  {name} {season}: train={stats['n_train']} test={stats['n_test']} combinaciones={len(picks)}", flush=True)


def load(name: str) -> dict[str, list[dict]]:
    out = {}
    for season, _, _ in SEASONS:
        path = OUT_DIR / f"{name}_{season}.json"
        if path.exists():
            out[season] = json.loads(path.read_text(encoding="utf-8"))["picks"]
    return out


def summarize_rule(by_season: dict[str, list[dict]], market: str, side: str, min_ev: float, lines=None) -> str:
    sel = {
        s: [p for p in ps if p["market"] == market and p["seleccion"].startswith(side) and p["ev"] > min_ev
            and (lines is None or p["linea"] in lines)]
        for s, ps in by_season.items()
    }
    pooled = [p for ps in sel.values() for p in ps]
    if not pooled:
        return "sin picks"
    roi = sum(p["profit"] for p in pooled) / len(pooled)
    lo, hi = bootstrap_ci(pooled)
    per = "  ".join(
        f"{s[2:]}:{sum(p['profit'] for p in ps) / len(ps) * 100:+6.1f}({len(ps)})" if ps else f"{s[2:]}:   -   "
        for s, ps in sel.items()
    )
    all_pos = all(sum(p["profit"] for p in ps) > 0 for ps in sel.values() if len(ps) >= 20)
    return f"n={len(pooled):>5} roi={roi * 100:+6.2f}% CI[{lo * 100:+.1f},{hi * 100:+.1f}]  {per}" + ("  <-- todas+" if all_pos else "")


def analyze(configs: list[str]) -> None:
    for name in configs:
        data = load(name)
        if not data:
            continue
        print(f"\n=== {name} ({len(data)} temporadas)")
        for market, side in (("Corners Over/Under", "Under"), ("Corners Over/Under", "Over"),
                             ("Cards Over/Under", "Under"), ("Cards Over/Under", "Over"),
                             ("1X2 (goles)", "home"), ("1X2 (goles)", "away")):
            for min_ev in (0.0, 0.05):
                print(f"  {market[:7]} {side:<5} EV>{min_ev:<4} {summarize_rule(data, market, side, min_ev)}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--league-id", type=int, default=564)
    parser.add_argument("--run", action="store_true")
    parser.add_argument("--from-season", default=None, help="Ej. 2021-22: no correr temporadas anteriores.")
    parser.add_argument("--analyze", action="store_true")
    parser.add_argument("--configs", default=",".join(["prod"] + [f"hl{int(h)}" for h in HALF_LIVES]))
    args = parser.parse_args()
    configs = args.configs.split(",")
    set_league(args.league_id)
    if args.run:
        run(configs, args.from_season)
    if args.analyze:
        analyze(configs)


if __name__ == "__main__":
    main()
