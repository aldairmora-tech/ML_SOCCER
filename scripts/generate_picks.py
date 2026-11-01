"""Genera 'picks' (candidatos de apuesta) para fixtures FUTUROS ya
ingeridos con cuotas reales (`scripts/ingest_upcoming_odds.py`).

Mismo criterio de seleccion que el backtest de EV/ROI ya publicado
(`scripts/phase5_goals.py` ROI, `scripts/phase5b_cards_ev_roi.py`): apostar
al lado con mayor EV positivo (`p_modelo * cuota_cruda - 1`), sobre cuota
REAL de cierre/actual (nunca des-vigorizada). Los 3 mercados con
metodologia ya validada son los unicos que se generan aca: 1X2 (goles,
`market_id=1`), Corners Over/Under (`market_id=67`), Cards Over/Under
(`market_id=255`) -- no se inventa EV para mercados sin backtest.

ADVERTENCIA OBLIGATORIA, no cosmetica (PROMPT~1.MD linea 150, reports/21,
reports/25): la MISMA regla de seleccion (EV>0 sobre cuota cruda) mostro
ROI NEGATIVO en backtest para los 3 mercados -- goles -12.61%, corners
-4.91%, tarjetas -2.99%/-2.49% (full/clean, CI de bootstrap enteramente
bajo cero, reports/25). Un "pick" de este script es "el modelo cree que
tiene ventaja aca", NO "esto es rentable" -- la evidencia de este mismo
proyecto dice que, en promedio, no lo es. Este script imprime esa
advertencia siempre, no la esconde.

Higiene de bookmaker (Fase 6+, reports/28/29/30): reports/29 midio que NI
un minimo de bookmakers NI relajar el match de `market_description`
revierte el ROI negativo de arriba -- son higiene de datos, no un arreglo.
Aun asi se activan aca por prudencia (reports/28: 55% de los picks previos
dependian de <=2 casas): corners/tarjetas leen la cuota con el MISMO
criterio amplio que 1X2 (`relaxed=True` en
`features.count_market.build_over_under_market_lines` -- cualquier
`market_description`, `label` normalizado en varios idiomas, NUNCA
hardcodeado, ver `normalize_over_under_label`), y `--min-bookmakers`
(default 3) descarta picks sostenidos por muy pocas casas. Mismo lector
(`features/build_market_features.py`, `features/count_market.py`) que usa
el backtest de sensibilidad (`scripts/reaudit29_bookmaker_sensitivity.py`)
-- ver `tests/test_shared_odds_reader_usage.py`, que falla si alguno de
los dos deja de importarlo.

Uso:
    uv run python scripts/generate_picks.py --fixture-ids 19735173 19729083
    uv run python scripts/generate_picks.py --date-window 14
    uv run python scripts/generate_picks.py --date 2026-09-16 --report
    uv run python scripts/generate_picks.py --date-window 14 --min-bookmakers 3
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import duckdb

from features.build_market_features import build_market_features
from features.count_market import build_over_under_market_lines
from scripts.league_config import SERVED_MARKETS_BY_LEAGUE, SUPPORTED_LEAGUE_IDS as CONFIG_SUPPORTED_LEAGUE_IDS
from scripts.predict import (
    DB_PATH,
    FixtureNotFoundError,
    _build_feature_bundle,
    _load_artifacts,
    predict_fixture,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
SUPPORTED_LEAGUE_IDS = list(CONFIG_SUPPORTED_LEAGUE_IDS)

CORNERS_TOTAL_LINES = [6.5, 7.5, 8.5, 9.5, 10.5, 11.5, 12.5, 13.5]
CARDS_TOTAL_LINES = [1.5, 2.5, 3.5, 4.5, 5.5, 6.5]

BACKTEST_ROI_NOTE = {
    "1X2 (goles)": "-12.61% ROI a staking plano (reports/21, n=26,191 apuestas)",
    "Corners Over/Under": "-4.91% ROI a staking plano (reports/21, n=10,604 partidos)",
    "Cards Over/Under": "-2.99% (full) / -2.49% (clean) ROI, CI 95% bootstrap ENTERAMENTE negativo (reports/25, n=11,500 apuestas pooled)",
}


def picks_1x2(fixture_id: int, pred: dict, market_row) -> list[dict]:
    """Candidatos EV>0 para 1X2 -- SIN filtrar por `--min-bookmakers` todavia
    (eso lo hace el caller, sobre `n_bookmakers`, para poder contar cuantos
    caen). 1X2 nunca tuvo Variante B (`build_market_features` ya promedia
    sobre cualquier `market_description`), asi que `n_bookmakers` aca es
    directo, no hay lectura "exacta" alternativa que comparar."""
    if market_row is None or not (pred.get("goals") or {}).get("1x2"):
        return []
    probs = {"home": pred["goals"]["1x2"]["home"], "draw": pred["goals"]["1x2"]["draw"], "away": pred["goals"]["1x2"]["away"]}
    odds = {"home": market_row.home_odds, "draw": market_row.draw_odds, "away": market_row.away_odds}
    out = []
    for side in ("home", "draw", "away"):
        ev = probs[side] * odds[side] - 1.0
        if ev > 0:
            out.append({
                "fixture_id": fixture_id, "market": "1X2 (goles)", "seleccion": side,
                "linea": None, "p_modelo": probs[side], "cuota": odds[side], "ev": ev,
                "stake": 1.0, "n_bookmakers": market_row.n_bookmakers, "n_bookmakers_match_exacto": None,
            })
    return out


def picks_over_under(
    fixture_id: int, pred_block: dict, market_name: str, lines_map, lines: list[float], exact_lines_map=None,
) -> list[dict]:
    """Candidatos EV>0 para corners/tarjetas. `lines_map` viene de la
    lectura con match relajado (`relaxed=True` -- mismo criterio amplio que
    1X2); `exact_lines_map` (opcional) es la lectura con match exacto
    historico, solo para poder reportar cuantos picks "se salvan" gracias
    al match relajado (n bajo match exacto < `--min-bookmakers` o la linea
    no existia en absoluto bajo match exacto)."""
    exact_lines_map = exact_lines_map or {}
    out = []
    for line in lines:
        m = lines_map.get((fixture_id, line))
        if m is None:
            continue
        exact_m = exact_lines_map.get((fixture_id, line))
        n_exacto = exact_m.n_bookmakers if exact_m is not None else 0
        p_over = pred_block["total_over"][str(line)]
        ev_over = p_over * m.over_odds - 1.0
        ev_under = (1.0 - p_over) * m.under_odds - 1.0
        if ev_over > 0:
            out.append({
                "fixture_id": fixture_id, "market": market_name, "seleccion": f"Over {line}",
                "linea": line, "p_modelo": p_over, "cuota": m.over_odds, "ev": ev_over,
                "stake": 1.0, "n_bookmakers": m.n_bookmakers, "n_bookmakers_match_exacto": n_exacto,
            })
        if ev_under > 0:
            out.append({
                "fixture_id": fixture_id, "market": market_name, "seleccion": f"Under {line}",
                "linea": line, "p_modelo": 1.0 - p_over, "cuota": m.under_odds, "ev": ev_under,
                "stake": 1.0, "n_bookmakers": m.n_bookmakers, "n_bookmakers_match_exacto": n_exacto,
            })
    return out


def apply_min_bookmakers_filter(candidates: list[dict], min_bookmakers: int) -> dict:
    """Aplica `--min-bookmakers` sobre `n_bookmakers` (conteo real de casas
    tras el match relajado, NUNCA un promedio/derivado) y arma el desglose
    por mercado que pide reports/30: picks finales, caidos por el filtro, y
    -- solo corners/tarjetas -- salvados por el match multi-idioma (picks
    que hoy pasan el filtro pero que bajo el match EXACTO historico tenian
    `n_bookmakers_match_exacto < min_bookmakers`, incluida la linea sin
    ninguna cotizacion bajo match exacto)."""
    kept = [c for c in candidates if c["n_bookmakers"] >= min_bookmakers]
    dropped = [c for c in candidates if c["n_bookmakers"] < min_bookmakers]
    saved_by_relaxed_match = [
        c for c in kept
        if c["n_bookmakers_match_exacto"] is not None and c["n_bookmakers_match_exacto"] < min_bookmakers
    ]

    by_market: dict[str, dict] = {}
    for market in sorted({c["market"] for c in candidates}):
        by_market[market] = {
            "candidatos_ev_positivo": sum(1 for c in candidates if c["market"] == market),
            "picks_finales": sum(1 for c in kept if c["market"] == market),
            "caidos_por_min_bookmakers": sum(1 for c in dropped if c["market"] == market),
            "salvados_por_match_relajado": sum(1 for c in saved_by_relaxed_match if c["market"] == market),
        }
    return {"kept": kept, "dropped": dropped, "saved_by_relaxed_match": saved_by_relaxed_match, "by_market": by_market}


def _print_bookmaker_hygiene(breakdown: dict, min_bookmakers: int) -> None:
    print(f"Higiene de bookmaker (--min-bookmakers {min_bookmakers}, match multi-idioma en corners/tarjetas):")
    for market, stats in breakdown["by_market"].items():
        print(
            f"  - {market}: {stats['candidatos_ev_positivo']} candidatos EV>0 -> {stats['picks_finales']} picks "
            f"finales ({stats['caidos_por_min_bookmakers']} caidos por n<{min_bookmakers}, "
            f"{stats['salvados_por_match_relajado']} salvados por match relajado)"
        )
    print()


def _select_fixture_ids_by_range(conn, start: datetime, end: datetime) -> list[int]:
    """Fixtures NS en [start, end), restringidos a las ligas con modelo
    entrenado y a los que ya tienen odds verificadas (`fixtures_with_verified_odds`,
    presencia real de filas en `odds` -- nunca el flag `has_odds` de la API,
    mismo criterio que `features/build_market_features.py`). Pedir un fixture
    sin odds no rompe nada (las funciones de pick ya lo saltean si no hay
    market_row), pero filtrar aca evita reconstruir features para partidos
    que de entrada no pueden generar ningun pick."""
    rows = conn.execute(
        """
        SELECT DISTINCT fixture_id FROM fixtures_with_verified_odds
        WHERE state_short_name = 'NS' AND has_verified_odds
          AND starting_at >= ? AND starting_at < ?
          AND league_id = ANY(?)
        """,
        [start, end, SUPPORTED_LEAGUE_IDS],
    ).fetchall()
    return [r[0] for r in rows]


def _resolve_date_range(args) -> tuple[datetime, datetime]:
    """`--date-window`: [ahora, ahora+N dias). `--date`: el dia calendario
    completo, salvo que ya haya arrancado -- el piso nunca es anterior a
    'ahora' (mismo criterio que `ingest_upcoming_odds.py`: nunca tratar como
    NS-por-pedir un fixture cuyo kickoff ya paso solo porque el estado en la
    base este desactualizado, no hay sync en vivo en este proyecto)."""
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    if args.date is not None:
        try:
            day = datetime.strptime(args.date, "%Y-%m-%d").date()
        except ValueError:
            print(f"Fecha invalida: {args.date} (formato esperado YYYY-MM-DD)", file=sys.stderr)
            sys.exit(1)
        day_start = datetime.combine(day, datetime.min.time())
        day_end = day_start + timedelta(days=1)
        return max(now, day_start), day_end
    return now, now + timedelta(days=args.date_window)


def _print_warning() -> None:
    print("=" * 78)
    print("ADVERTENCIA (leer antes de las filas): la MISMA regla de seleccion (EV>0")
    print("sobre cuota cruda de cierre) tuvo ROI NEGATIVO en el backtest de este")
    print("proyecto, mercado por mercado:")
    for market, note in BACKTEST_ROI_NOTE.items():
        print(f"  - {market}: {note}")
    print("Un pick de abajo es 'el modelo cree tener ventaja', NO 'esto es rentable'.")
    print("Backtest, no evidencia de rentabilidad futura (PROMPT~1.MD linea 150).")
    print("=" * 78)
    print()


def correlation_group_key(pick: dict) -> tuple | None:
    """Agrupa picks que apuestan a la MISMA tesis sobre el mismo partido.

    Varias lineas Over/Under del mismo fixture, mismo mercado y misma
    direccion (todas Over o todas Under) NO son ventajas independientes: son
    una sola lectura del partido expresada en varios puntos de corte -- si la
    lectura falla, fallan todas juntas. Agruparlas no cambia el stake de cada
    pick; solo deja de ocultar que la exposicion real a esa tesis es la suma,
    no 1u.

    1X2 no se agrupa: home/draw/away son mutuamente excluyentes entre si, no
    correlacionados positivamente.
    """
    if pick["linea"] is None:
        return None
    direction = pick["seleccion"].split()[0].lower()  # "over" / "under"
    if direction not in {"over", "under"}:
        return None
    return (pick["fixture_id"], pick["market"], direction)


def annotate_correlation_groups(all_picks: list[dict]) -> dict[tuple, dict]:
    """Marca cada pick con su grupo de correlacion y devuelve el resumen de
    exposicion agregada por grupo (solo grupos de 2+ picks)."""
    by_key: dict[tuple, list[dict]] = {}
    for pick in all_picks:
        key = correlation_group_key(pick)
        if key is None:
            pick["correlation_group"] = None
            continue
        by_key.setdefault(key, []).append(pick)

    groups: dict[tuple, dict] = {}
    for key, picks in by_key.items():
        if len(picks) < 2:
            for pick in picks:
                pick["correlation_group"] = None
            continue
        fixture_id, market, direction = key
        label = f"{fixture_id}/{market}/{direction}"
        for pick in picks:
            pick["correlation_group"] = label
        groups[key] = {
            "group": label,
            "fixture_id": fixture_id,
            "market": market,
            "direction": direction,
            "n_picks": len(picks),
            "stake_total": sum(p["stake"] for p in picks),
            "lineas": sorted(p["linea"] for p in picks),
        }
    return groups


def _print_correlation_warning(groups: dict[tuple, dict]) -> None:
    if not groups:
        return
    print("Picks CORRELACIONADOS (misma tesis, mismo partido -- NO son ventajas independientes):")
    for g in sorted(groups.values(), key=lambda x: -x["stake_total"]):
        lineas = ", ".join(f"{x:g}" for x in g["lineas"])
        print(
            f"  [{g['group']}] {g['n_picks']} picks en lineas {lineas} -> exposicion real "
            f"{g['stake_total']:.1f}u a UNA sola lectura del partido, no {g['n_picks']} apuestas independientes de 1u."
        )
    print()


def _print_table(all_picks: list[dict]) -> None:
    if not all_picks:
        print("Ningun candidato con EV>0 en los fixtures pedidos.")
        return
    header = (
        f"{'fixture':>10} {'mercado':>20} {'linea':>6} {'lado':>12} "
        f"{'p_modelo':>9} {'cuota':>7} {'EV':>8} {'stake':>6} {'corr':>5}"
    )
    print(header)
    for p in all_picks:
        linea = "-" if p["linea"] is None else f"{p['linea']:g}"
        corr = "-" if not p.get("correlation_group") else "SI"
        print(
            f"{p['fixture_id']:>10} {p['market']:>20} {linea:>6} {p['seleccion']:>12} "
            f"{p['p_modelo']*100:>8.1f}% {p['cuota']:>7.2f} {p['ev']*100:>+7.1f}% {p['stake']:>5.1f}u {corr:>5}"
        )


def _write_report(
    all_picks: list[dict], run_date: date, selection_slug: str, selection_label: str, fixture_ids: list[int],
    min_bookmakers: int, breakdown: dict,
) -> Path:
    # El nombre incluye el modo de seleccion (no solo la fecha de la corrida):
    # dos corridas el mismo dia con --date vs --date-window apuntan a
    # conjuntos de fixtures distintos y NO deben pisarse el archivo. Prefijo
    # 30 (no 27): esta corrida ya tiene la higiene de bookmaker activa
    # (--min-bookmakers + match relajado), reports/27_* queda como estaba
    # (pre-higiene) para no mezclar ambas generaciones en el mismo nombre.
    path = REPO_ROOT / "reports" / f"30_picks_{run_date.isoformat()}_{selection_slug}.md"
    lines = [
        f"# Picks generados -- {run_date.isoformat()}",
        "",
        f"Seleccion: {selection_label} -- {len(fixture_ids)} fixture(s) evaluados.",
        "",
        "## ADVERTENCIA -- backtest con ROI negativo en los 3 mercados",
        "",
        "La MISMA regla de seleccion usada aca (EV>0 sobre cuota cruda de cierre) "
        "tuvo ROI NEGATIVO en el backtest walk-forward de este proyecto:",
        "",
    ]
    for market, note in BACKTEST_ROI_NOTE.items():
        lines.append(f"- **{market}**: {note}")
    lines += [
        "",
        "Un pick de la tabla es \"el modelo cree tener ventaja aca\", NO \"esto es "
        "rentable\" -- backtest, no evidencia de rentabilidad futura "
        "(PROMPT~1.MD linea 150).",
        "",
        "## Higiene de bookmaker (reports/28, reports/29)",
        "",
        f"`--min-bookmakers {min_bookmakers}` (conteo real de casas tras el match multi-idioma "
        "en corners/tarjetas -- mismo criterio amplio que 1X2, nunca un promedio/derivado). "
        "reports/29 midio que esta higiene NO revierte el ROI negativo de arriba (sigue siendo "
        "estructural) -- se aplica igual por prudencia, no como intento de arreglo.",
        "",
        "| mercado | candidatos EV>0 | picks finales | caidos por n<min | salvados por match relajado |",
        "|---|---|---|---|---|",
    ]
    for market, stats in breakdown["by_market"].items():
        lines.append(
            f"| {market} | {stats['candidatos_ev_positivo']} | {stats['picks_finales']} | "
            f"{stats['caidos_por_min_bookmakers']} | {stats['salvados_por_match_relajado']} |"
        )
    lines += [
        "",
        "## Picks",
        "",
    ]
    if not all_picks:
        lines.append("Ningun candidato con EV>0 en los fixtures evaluados.")
    else:
        lines.append("| fixture | mercado | linea | lado | p_modelo | cuota | EV | n_bookmakers | stake |")
        lines.append("|---|---|---|---|---|---|---|---|---|")
        for p in all_picks:
            linea = "-" if p["linea"] is None else f"{p['linea']:g}"
            lines.append(
                f"| {p['fixture_id']} | {p['market']} | {linea} | {p['seleccion']} | "
                f"{p['p_modelo']*100:.1f}% | {p['cuota']:.2f} | {p['ev']*100:+.1f}% | {p['n_bookmakers']} | {p['stake']:.1f}u |"
            )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def main() -> None:
    parser = argparse.ArgumentParser(description="Genera picks (candidatos EV>0) para fixtures futuros con cuotas ya ingeridas.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--fixture-ids", type=int, nargs="+", help="IDs de fixture puntuales.")
    group.add_argument("--date-window", type=float, help="En vez de --fixture-ids: todos los NS con odds verificadas dentro de N dias.")
    group.add_argument("--date", type=str, help="En vez de --fixture-ids: todos los NS con odds verificadas de esa fecha (YYYY-MM-DD).")
    parser.add_argument("--json-only", action="store_true", help="Solo imprime el JSON (con la advertencia adentro), sin la tabla legible.")
    parser.add_argument("--predictions-json", type=Path,
                        help="Snapshot de predicciones ya calculado; evita reentrenar/reconstruir features y usa exactamente ese corte.")
    parser.add_argument("--report", action="store_true", help="Ademas escribe reports/30_picks_<fecha>.md con la misma advertencia y tabla.")
    parser.add_argument(
        "--min-bookmakers", type=int, default=3,
        help="Minimo de casas cotizando esa linea/lado (conteo real tras el match relajado, no un promedio) "
             "para emitir el pick (default 3, reports/28/29). 0 desactiva el filtro.",
    )
    args = parser.parse_args()
    if args.min_bookmakers < 0:
        print("--min-bookmakers no puede ser negativo", file=sys.stderr)
        sys.exit(1)

    saved_predictions = None
    if args.predictions_json is not None:
        saved_predictions = {item["fixture_id"]: item for item in json.loads(
            args.predictions_json.read_text(encoding="utf-8-sig"))}
    models = None if saved_predictions is not None else _load_artifacts()
    conn = duckdb.connect(str(DB_PATH), read_only=True)
    conn.execute("PRAGMA disable_progress_bar")

    if args.fixture_ids:
        fixture_ids = args.fixture_ids
        selection_label = f"fixture-ids explicitos ({len(fixture_ids)})"
        selection_slug = "fixtures"
    else:
        start, end = _resolve_date_range(args)
        fixture_ids = _select_fixture_ids_by_range(conn, start, end)
        if args.date is not None:
            selection_label = f"fecha {args.date}"
            selection_slug = f"date-{args.date}"
        else:
            selection_label = f"+{args.date_window} dias"
            selection_slug = f"window{args.date_window:g}d"
        print(f"Fixtures NS con odds verificadas ({selection_label}): {len(fixture_ids)}")

    bundle = None if saved_predictions is not None else _build_feature_bundle(conn, query_fixture_ids=fixture_ids)

    # Cuota con el MISMO criterio amplio que 1X2 (relaxed=True: sin filtro de
    # `market_description`, label normalizado en varios idiomas -- reports/29,
    # `features/count_market.normalize_over_under_label`). Tambien se lee la
    # version con match EXACTO historico (relaxed=False) solo para poder
    # reportar cuantos picks "se salvan" gracias al match relajado.
    market_1x2 = {m.fixture_id: m for m in build_market_features(conn) if m.fixture_id in fixture_ids}
    corners_lines = {
        (m.fixture_id, m.line): m
        for m in build_over_under_market_lines(conn, market_id=67, standard_lines=CORNERS_TOTAL_LINES, relaxed=True)
        if m.fixture_id in fixture_ids
    }
    cards_lines = {
        (m.fixture_id, m.line): m
        for m in build_over_under_market_lines(conn, market_id=255, standard_lines=CARDS_TOTAL_LINES, relaxed=True)
        if m.fixture_id in fixture_ids
    }
    corners_lines_exact = {
        (m.fixture_id, m.line): m
        for m in build_over_under_market_lines(conn, market_id=67, market_description="Corners Over Under", standard_lines=CORNERS_TOTAL_LINES, relaxed=False)
        if m.fixture_id in fixture_ids
    }
    cards_lines_exact = {
        (m.fixture_id, m.line): m
        for m in build_over_under_market_lines(conn, market_id=255, market_description="Cards Over/Under", standard_lines=CARDS_TOTAL_LINES, relaxed=False)
        if m.fixture_id in fixture_ids
    }
    conn.close()

    all_candidates = []
    for fid in fixture_ids:
        if saved_predictions is not None:
            pred = saved_predictions.get(fid)
            if pred is None:
                print(f"[fixture {fid}] no está en el snapshot proporcionado", file=sys.stderr)
                continue
        else:
            try:
                pred = predict_fixture(fid, bundle, models)
            except FixtureNotFoundError as exc:
                print(f"[fixture {fid}] {exc}", file=sys.stderr)
                continue
        all_candidates += picks_1x2(fid, pred, market_1x2.get(fid))
        served_markets = SERVED_MARKETS_BY_LEAGUE.get(pred["league_id"], frozenset())
        if "corners" in served_markets and pred["corners"].get("available", True):
            all_candidates += picks_over_under(fid, pred["corners"], "Corners Over/Under", corners_lines, CORNERS_TOTAL_LINES, corners_lines_exact)
        if "cards" in served_markets and pred["cards"].get("available", True):
            all_candidates += picks_over_under(fid, pred["cards"], "Cards Over/Under", cards_lines, CARDS_TOTAL_LINES, cards_lines_exact)

    breakdown = apply_min_bookmakers_filter(all_candidates, args.min_bookmakers)
    all_picks = breakdown["kept"]
    all_picks.sort(key=lambda p: -p["ev"])
    correlation_groups = annotate_correlation_groups(all_picks)

    if not args.json_only:
        _print_warning()
        _print_bookmaker_hygiene(breakdown, args.min_bookmakers)
        _print_correlation_warning(correlation_groups)
        _print_table(all_picks)
        print()

    output = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "date_window": args.date_window,
        "date": args.date,
        "fixtures_evaluated": fixture_ids,
        "warning": {
            "text": (
                "La MISMA regla de seleccion (EV>0 sobre cuota cruda de cierre) tuvo ROI "
                "NEGATIVO en el backtest de este proyecto -- un pick es 'el modelo cree tener "
                "ventaja', NO 'esto es rentable' (PROMPT~1.MD linea 150)."
            ),
            "backtest_roi_by_market": BACKTEST_ROI_NOTE,
        },
        "bookmaker_hygiene": {
            "min_bookmakers": args.min_bookmakers,
            "nota": (
                "reports/29 midio que este filtro y el match multi-idioma NO revierten el ROI "
                "negativo de arriba -- es higiene de datos, no un arreglo del resultado."
            ),
            "by_market": breakdown["by_market"],
        },
        "correlation": {
            "nota": (
                "Varias lineas Over/Under del mismo fixture, mercado y direccion son UNA sola "
                "lectura del partido expresada en varios puntos de corte, no ventajas "
                "independientes: si la lectura falla, fallan todas juntas. El stake por pick NO "
                "se modifica; se expone la exposicion agregada para que no quede oculta."
            ),
            "grupos": sorted(correlation_groups.values(), key=lambda g: -g["stake_total"]),
        },
        "picks": all_picks,
    }
    print(json.dumps(output, indent=2, ensure_ascii=False))

    if args.report:
        path = _write_report(all_picks, date.today(), selection_slug, selection_label, fixture_ids, args.min_bookmakers, breakdown)
        print(f"\nReporte escrito en {path}", file=sys.stderr)


if __name__ == "__main__":
    main()
