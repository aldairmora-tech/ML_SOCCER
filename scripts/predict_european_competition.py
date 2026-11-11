"""Predicciones (SOLO probabilidades, sin EV ni picks) para los partidos de
HOY de una competicion UEFA (Champions/Europa/Conference) que todavia esta
en fase de evaluacion de calidad (ver scripts/evaluate_european_competitions_quality.py
y picks_log/DIAGNOSTICO_CHAMPIONS_2.md) -- la tabla `odds` no tiene filas
para estas ligas en este plan de API (confirmado en vivo, no es un bug),
asi que no se puede calcular EV ni generar picks reales todavia.

Reusa las MISMAS decisiones que la evaluacion de calidad: goles con
team_poisson (le gano a Dixon-Coles en las 3 ventanas), corners/tarjetas
con los builders genericos de una liga PERO sin `own_league_position` (la
posicion en fase de grupos/liga no representa la tabla domestica del
equipo). Entrena una sola vez sobre todo el historial de la competicion y
predice todos los partidos de hoy con ese mismo ajuste (no hay resultados
nuevos entre partidos del mismo dia que puedan filtrarse).

Uso:
    python scripts/predict_european_competition.py --league-id 2 --date 2026-11-03
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path

import duckdb

from features.build_elo_features import build_elo_features
from features.elo import EloConfig
from features.goals_target import GoalsTargetRow
from ingest.config import load_settings
from models.count_dispersion import estimate_alpha_method_of_moments
from models.count_lines import build_count_matrix, derive_count_lines_from_matrix
from models.count_model import CountFeatureRow, CountModel
from scripts.clean_league_data import load_clean_fixtures
from scripts.ingest_fixtures_for_date import fetch_fixtures_for_date
from scripts.lima_day import in_lima_day, utc_dates_for_lima_day
from scripts.train_cards_single_league import CARDS_FEATURE_NAMES as _CARDS_FULL_NAMES
from scripts.train_cards_single_league import build_cards_rows
from scripts.train_corners_single_league import CORNERS_FEATURE_NAMES as _CORNERS_FULL_NAMES
from scripts.train_corners_single_league import build_corners_rows
from scripts.train_goals_single_league import to_target_rows
from scripts.uefa_goals_model import build_goals_predictor, goals_model_name

REPO_ROOT = Path(__file__).resolve().parents[1]
DB_PATH = REPO_ROOT / "data" / "football.duckdb"
PICKS_LOG_DIR = REPO_ROOT / "picks_log"

CORNERS_TOTAL_LINES = [6.5, 7.5, 8.5, 9.5, 10.5, 11.5, 12.5, 13.5]
CARDS_TOTAL_LINES = [1.5, 2.5, 3.5, 4.5, 5.5, 6.5]

# Mismo criterio que scripts/evaluate_european_competitions_quality.py:
# todo el set generico MENOS own_league_position.
EXCLUDE_FEATURES = {"own_league_position"}
CORNERS_FEATURE_NAMES = tuple(n for n in _CORNERS_FULL_NAMES if n not in EXCLUDE_FEATURES)
CARDS_FEATURE_NAMES = tuple(n for n in _CARDS_FULL_NAMES if n not in EXCLUDE_FEATURES)


def _select(full_names, selected_names, full_features):
    by_name = dict(zip(full_names, full_features))
    return tuple(by_name[n] for n in selected_names)


def fetch_today_fixtures(settings, league_id: int, date_str: str) -> list[dict]:
    raw_fixtures = [fx for utc_date in utc_dates_for_lima_day(date_str) for fx in fetch_fixtures_for_date(settings, utc_date)]
    out = []
    for fx in raw_fixtures:
        if fx.get("league_id") != league_id or not in_lima_day(fx["starting_at"], date_str):
            continue
        participants = fx.get("participants", [])
        home = next((p for p in participants if p.get("meta", {}).get("location") == "home"), None)
        away = next((p for p in participants if p.get("meta", {}).get("location") == "away"), None)
        if home is None or away is None:
            continue
        referees = fx.get("referees", [])
        ref = next((r_ for r_ in referees if r_.get("type_id") == 6), referees[0] if referees else None)
        out.append({
            "fixture_id": fx["id"], "starting_at": fx["starting_at"],
            "home_team_id": home["id"], "home_name": home["name"],
            "away_team_id": away["id"], "away_name": away["name"],
            "referee_id": ref["referee_id"] if ref else None,
        })
    return out


def resolve_referee(conn, referee_id: int | None) -> int | None:
    if referee_id is None:
        return None
    rows = conn.execute(
        "SELECT COALESCE(canonical_referee_id, referee_id) FROM referees WHERE referee_id = ?", [referee_id]
    ).fetchall()
    return rows[0][0] if rows else referee_id


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--league-id", type=int, required=True)
    parser.add_argument("--date", required=True, help="Dia de Lima (AAAA-MM-DD)")
    parser.add_argument("--fixture-ids", type=int, nargs="+", default=None,
                        help="Recalcula solo estos partidos y los mezcla en el archivo existente, sin borrar los demas.")
    args = parser.parse_args()

    out_path = PICKS_LOG_DIR / f"predictions_uefa_{args.league_id}_{args.date}.json"
    if args.fixture_ids and not out_path.exists():
        raise SystemExit(f"--fixture-ids requiere un {out_path} ya generado para mezclar.")

    settings = load_settings()
    fixtures = fetch_today_fixtures(settings, args.league_id, args.date)
    if args.fixture_ids:
        fixtures = [fx for fx in fixtures if fx["fixture_id"] in set(args.fixture_ids)]
    print(f"Partidos de hoy en liga {args.league_id}: {len(fixtures)}")
    if not fixtures:
        return

    conn = duckdb.connect(str(DB_PATH), read_only=True)
    match_date = datetime.strptime(args.date, "%Y-%m-%d")
    df = load_clean_fixtures(conn, league_id=args.league_id, as_of=match_date)
    target_rows = to_target_rows(df)
    print(f"Historial limpio para entrenar: {len(target_rows)} partidos.")

    # ---- goles: team_poisson, un solo ajuste reutilizado para todos los partidos de hoy ----
    # OJO -- ajuste EXPLORATORIO, no validado (ver golden rule del proyecto):
    # con half_life=180/min_matches=10 (default, calibrado para liga domestica
    # semanal) hasta el Barcelona (275 partidos historicos en esta
    # competicion) cae a weight=5.26 -- por debajo del minimo -- y TODOS los
    # equipos colapsan al promedio de liga, dando el mismo 1X2 en los 9
    # partidos de hoy (bug confirmado 2026-11-03). half_life=540/min_matches=8
    # da muestras razonables (Barcelona=19.98, Bayern=23.46, Galatasaray=12.19)
    # sin ser un extremo arbitrario, pero NO esta validado en ventanas
    # disjuntas -- usar con el mismo criterio de "calidad, no ROI" que el
    # resto de esta liga.
    # Europa y Conference usan una excepcion no validada: ver scripts/uefa_goals_model.py.
    goals_model = goals_model_name(args.league_id)
    predict_goals = build_goals_predictor(conn, args.league_id, target_rows, match_date)
    print(f"Modelo de goles: {goals_model}")

    # ---- corners/tarjetas: un solo ajuste de CountModel sobre TODO el
    # historial real (sin virtuales) ----
    corners_train_raw = build_corners_rows(conn, target_rows, args.league_id)
    corners_model = CountModel(CORNERS_FEATURE_NAMES)
    corners_model.fit([
        CountFeatureRow(fixture_id=r.fixture_id, league_id=r.league_id, starting_at=r.starting_at,
                         team_id=r.team_id, is_home=r.is_home, value=r.value,
                         features=_select(_CORNERS_FULL_NAMES, CORNERS_FEATURE_NAMES, r.features))
        for r in corners_train_raw
    ])
    corners_mu_train = corners_model.predict_batch([
        _select(_CORNERS_FULL_NAMES, CORNERS_FEATURE_NAMES, r.features) for r in corners_train_raw
    ])
    corners_alpha = estimate_alpha_method_of_moments([float(r.value) for r in corners_train_raw], corners_mu_train)

    cards_train_raw = build_cards_rows(conn, target_rows, args.league_id)
    cards_model = CountModel(CARDS_FEATURE_NAMES)
    cards_model.fit([
        CountFeatureRow(fixture_id=r.fixture_id, league_id=r.league_id, starting_at=r.starting_at,
                         team_id=r.team_id, is_home=r.is_home, value=r.value,
                         features=_select(_CARDS_FULL_NAMES, CARDS_FEATURE_NAMES, r.features))
        for r in cards_train_raw
    ])
    cards_mu_train = cards_model.predict_batch([
        _select(_CARDS_FULL_NAMES, CARDS_FEATURE_NAMES, r.features) for r in cards_train_raw
    ])
    cards_alpha = estimate_alpha_method_of_moments([float(r.value) for r in cards_train_raw], cards_mu_train)

    out = []
    for i, fx in enumerate(fixtures):
        virtual_row = GoalsTargetRow(
            fixture_id=-(i + 1), league_id=args.league_id, starting_at=match_date,
            home_team_id=fx["home_team_id"], away_team_id=fx["away_team_id"],
            home_goals=0, away_goals=0, season_id=None,
        )
        referee_canonical = resolve_referee(conn, fx["referee_id"])

        pred = predict_goals(fx["home_team_id"], fx["away_team_id"])
        lines = pred.lines

        corners_virtual = build_corners_rows(conn, target_rows + [virtual_row], args.league_id, virtual_row=virtual_row)
        home_c = _select(_CORNERS_FULL_NAMES, CORNERS_FEATURE_NAMES,
                          next(r.features for r in corners_virtual if r.fixture_id == virtual_row.fixture_id and r.team_id == fx["home_team_id"]))
        away_c = _select(_CORNERS_FULL_NAMES, CORNERS_FEATURE_NAMES,
                          next(r.features for r in corners_virtual if r.fixture_id == virtual_row.fixture_id and r.team_id == fx["away_team_id"]))
        mu_home_c = max(1e-6, corners_model.predict_batch([home_c])[0])
        mu_away_c = max(1e-6, corners_model.predict_batch([away_c])[0])
        corners_matrix = build_count_matrix(mu_home_c, corners_alpha, mu_away_c, corners_alpha)
        corners_lines = derive_count_lines_from_matrix(corners_matrix, CORNERS_TOTAL_LINES, [])

        cards_virtual = build_cards_rows(conn, target_rows + [virtual_row], args.league_id, virtual_row=virtual_row, virtual_referee_id=referee_canonical)
        home_k = _select(_CARDS_FULL_NAMES, CARDS_FEATURE_NAMES,
                          next(r.features for r in cards_virtual if r.fixture_id == virtual_row.fixture_id and r.team_id == fx["home_team_id"]))
        away_k = _select(_CARDS_FULL_NAMES, CARDS_FEATURE_NAMES,
                          next(r.features for r in cards_virtual if r.fixture_id == virtual_row.fixture_id and r.team_id == fx["away_team_id"]))
        mu_home_k = max(1e-6, cards_model.predict_batch([home_k])[0])
        mu_away_k = max(1e-6, cards_model.predict_batch([away_k])[0])
        cards_matrix = build_count_matrix(mu_home_k, cards_alpha, mu_away_k, cards_alpha)
        cards_lines = derive_count_lines_from_matrix(cards_matrix, CARDS_TOTAL_LINES, [])

        out.append({
            "fixture_id": fx["fixture_id"], "league_id": args.league_id,
            "starting_at": fx["starting_at"], "home_name": fx["home_name"], "away_name": fx["away_name"],
            "referee_id": fx["referee_id"],
            "pred": {
                "goals": {
                    "modelo": goals_model,
                    "p_home_win": lines.p_home_win, "p_draw": lines.p_draw, "p_away_win": lines.p_away,
                    "p_btts": lines.p_btts, "total_over": lines.total_over,
                },
                "corners": {"mu_home": mu_home_c, "mu_away": mu_away_c, "total_over": corners_lines.total_over},
                "cards": {"mu_home": mu_home_k, "mu_away": mu_away_k, "total_over": cards_lines.total_over},
            },
        })
        print(f"[{fx['home_name']} vs {fx['away_name']}] 1X2 {lines.p_home_win:.1%}/{lines.p_draw:.1%}/{lines.p_away:.1%}")

    if args.fixture_ids:
        new_ids = {m["fixture_id"] for m in out}
        out += [m for m in json.loads(out_path.read_text(encoding="utf-8")) if m["fixture_id"] not in new_ids]
    out_path.write_text(json.dumps(out, indent=2, default=str), encoding="utf-8")
    print(f"\nGuardado en {out_path}. SOLO probabilidades -- esta liga no tiene cuotas en este plan, no hay EV ni picks.")


if __name__ == "__main__":
    main()
