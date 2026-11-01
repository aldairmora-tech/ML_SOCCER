"""Test de anti-fuga del PIPELINE COMPLETO (Fase 5): a diferencia de los
tests de tests/test_no_leakage.py (una familia de features a la vez, sobre
dataclasses en memoria), este test pasa por la capa de base de datos real
-- inserta fixtures/fixture_statistics/events sinteticos en un DuckDB,
corre los constructores de target reales (`build_goals_target`,
`build_corners_target`, `build_cards_target`) y los tres modelos
walk-forward de Fase 4 (Dixon-Coles para goles, LightGBM-NB para corners y
tarjetas) sobre esos datos, MUTA una fila de un partido futuro en la base
(no un dataclass), reconstruye TODO desde cero, y verifica que las
predicciones de un bloque pasado no cambiaron.

Esta es la garantia mas fuerte posible dentro del alcance de este
proyecto: si hubiera una fuga en cualquier punto de la cadena real
DB -> target -> features -> modelo, este test la detectaria.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from features.build_elo_features import build_elo_features
from features.build_form_features import FormConfig, build_form_features
from features.build_referee_features import build_referee_card_rate_features
from features.cards_target import build_cards_target
from features.corners_target import build_corners_target
from features.elo import EloConfig
from features.goals_target import build_goals_target
from features.referee import RefereeFeatureConfig, RefereeWindowStrategy
from features.team_match_stats import build_cards_stat_rows, build_corners_stat_rows
from ingest.db import bulk_insert_rows, get_connection, upsert_rows
from models.count_model import CountFeatureRow, prediction_records_count
from models.dixon_coles import DixonColesConfig
from models.walk_forward import prediction_records_dc

LEAGUE_ID = 1
N_TEAMS = 10
N_FIXTURES = 140
STAT_COLUMNS = ["fixture_id", "type_id", "location", "value", "value_source"]
EVENT_COLUMNS = ["event_id", "fixture_id", "type_id", "minute", "participant_id", "player_name"]


def _build_synthetic_db(conn, mutate_fixture_id: int | None = None) -> list[datetime]:
    """Inserta `N_FIXTURES` partidos sinteticos con goles/corners/tarjetas
    deterministicos (seedeados por fixture_id), y devuelve las fechas de
    cada partido en orden. Si `mutate_fixture_id` se pasa, ese partido (uno
    de los ULTIMOS del calendario) se inserta con datos drasticamente
    distintos -- para el segundo run del test."""
    import random

    upsert_rows(conn, "leagues", ["league_id"], [{"league_id": LEAGUE_ID, "name": "L", "country": "C", "sub_type": "domestic"}])
    upsert_rows(conn, "types", ["type_id"], [
        {"type_id": 14, "name": "Goal", "developer_name": "GOAL", "model_type": "event"},
        {"type_id": 15, "name": "Own Goal", "developer_name": "OWNGOAL", "model_type": "event"},
        {"type_id": 16, "name": "Penalty", "developer_name": "PENALTY", "model_type": "event"},
        {"type_id": 19, "name": "Yellowcard", "developer_name": "YELLOWCARD", "model_type": "event"},
        {"type_id": 20, "name": "Redcard", "developer_name": "REDCARD", "model_type": "event"},
        {"type_id": 21, "name": "Yellow/Red card", "developer_name": "YELLOWREDCARD", "model_type": "event"},
        {"type_id": 83, "name": "Redcards", "developer_name": "REDCARDS", "model_type": "statistic"},
        {"type_id": 84, "name": "Yellowcards", "developer_name": "YELLOWCARDS", "model_type": "statistic"},
    ])

    start = datetime(2018, 1, 1)
    dates = [start + timedelta(days=3 * i) for i in range(N_FIXTURES)]
    rng = random.Random(123)

    for i, date in enumerate(dates):
        fixture_id = i + 1
        home_team_id = 100 + (i % N_TEAMS)
        away_team_id = 100 + ((i + 1 + i // N_TEAMS) % N_TEAMS)
        if away_team_id == home_team_id:
            away_team_id = 100 + ((away_team_id - 100 + 1) % N_TEAMS)

        if fixture_id == mutate_fixture_id:
            # goleada + carga de corners/tarjetas MUY distinta a lo normal
            home_goals, away_goals = 9, 0
            home_corners, away_corners = 15, 1
            home_yellow, away_yellow, home_red, away_red = 6, 0, 2, 0
        else:
            home_goals = rng.randint(0, 4)
            away_goals = rng.randint(0, 3)
            home_corners = rng.randint(3, 9)
            away_corners = rng.randint(2, 8)
            home_yellow = rng.randint(0, 4)
            away_yellow = rng.randint(0, 4)
            home_red = 0
            away_red = 0

        upsert_rows(
            conn, "fixtures", ["fixture_id"],
            [{
                "fixture_id": fixture_id, "league_id": LEAGUE_ID, "season_id": 1, "starting_at": date,
                "home_team_id": home_team_id, "away_team_id": away_team_id,
                "home_goals": home_goals, "away_goals": away_goals,
                "state_short_name": "FT", "referee_id": 500 + (i % 3), "venue_id": None, "aggregate_id": None,
                "is_second_leg": False, "neutral_venue": None, "has_odds": False,
            }],
        )
        bulk_insert_rows(
            conn, "fixture_statistics", STAT_COLUMNS,
            [
                {"fixture_id": fixture_id, "type_id": 34, "location": "home", "value": home_corners, "value_source": "explicit"},
                {"fixture_id": fixture_id, "type_id": 34, "location": "away", "value": away_corners, "value_source": "explicit"},
                {"fixture_id": fixture_id, "type_id": 84, "location": "home", "value": home_yellow, "value_source": "explicit"},
                {"fixture_id": fixture_id, "type_id": 84, "location": "away", "value": away_yellow, "value_source": "explicit"},
                {"fixture_id": fixture_id, "type_id": 83, "location": "home", "value": home_red, "value_source": "explicit"},
                {"fixture_id": fixture_id, "type_id": 83, "location": "away", "value": away_red, "value_source": "explicit"},
            ],
        )
        # eventos de gol (para events_reliable_for_fixture) + tarjetas
        event_rows = []
        eid = fixture_id * 1000
        for _ in range(home_goals):
            event_rows.append({"event_id": eid, "fixture_id": fixture_id, "type_id": 14, "minute": 10, "participant_id": home_team_id, "player_name": "scorer"})
            eid += 1
        for _ in range(away_goals):
            event_rows.append({"event_id": eid, "fixture_id": fixture_id, "type_id": 14, "minute": 20, "participant_id": away_team_id, "player_name": "scorer"})
            eid += 1
        for k in range(home_yellow):
            event_rows.append({"event_id": eid, "fixture_id": fixture_id, "type_id": 19, "minute": 30 + k, "participant_id": home_team_id, "player_name": f"hy{k}"})
            eid += 1
        for k in range(away_yellow):
            event_rows.append({"event_id": eid, "fixture_id": fixture_id, "type_id": 19, "minute": 40 + k, "participant_id": away_team_id, "player_name": f"ay{k}"})
            eid += 1
        for k in range(home_red):
            event_rows.append({"event_id": eid, "fixture_id": fixture_id, "type_id": 20, "minute": 50 + k, "participant_id": home_team_id, "player_name": f"hr{k}"})
            eid += 1
        for k in range(away_red):
            event_rows.append({"event_id": eid, "fixture_id": fixture_id, "type_id": 20, "minute": 55 + k, "participant_id": away_team_id, "player_name": f"ar{k}"})
            eid += 1
        if event_rows:
            bulk_insert_rows(conn, "events", EVENT_COLUMNS, event_rows)

    return dates


def _run_full_pipeline(conn, windows):
    """Corre los 3 modelos walk-forward de Fase 4 sobre la base ya poblada
    (goles: Dixon-Coles; corners y tarjetas: LightGBM-NB), con ventanas
    EXPLICITAS -- devuelve (dc_recs, corners_recs, cards_recs), las listas
    de PredictionRecord/CountPredictionRecord crudas (con `starting_at`),
    para que el test pueda filtrar por bloque temporal el mismo, sin
    asumir nada sobre el rango de fixture_id de cada ventana."""
    goals_target = build_goals_target(conn)
    elo_feats = build_elo_features(goals_target, EloConfig())
    elo_by_fixture = {f.fixture_id: (f.home_elo_prior, f.away_elo_prior) for f in elo_feats}

    dc_config = DixonColesConfig(xi=0.001, home_advantage=0.27)
    dc_recs = prediction_records_dc(goals_target, [LEAGUE_ID], dc_config, windows=windows)

    corners_target = build_corners_target(conn)
    corners_form = build_form_features(build_corners_stat_rows(conn), elo_by_fixture, FormConfig(min_sample=3.0))
    corners_by_key = {(f.fixture_id, f.team_id): f for f in corners_form}
    corners_rows = []
    for r in corners_target:
        for team_id, is_home, value in ((r.home_team_id, True, r.home_corners), (r.away_team_id, False, r.away_corners)):
            f = corners_by_key.get((r.fixture_id, team_id))
            if f is None:
                continue
            corners_rows.append(
                CountFeatureRow(
                    fixture_id=r.fixture_id, league_id=r.league_id, starting_at=r.starting_at,
                    team_id=team_id, is_home=is_home, value=value,
                    features=(f.value_for_rate, f.value_against_rate, 1.0 if is_home else 0.0),
                )
            )
    corners_recs = prediction_records_count(corners_rows, windows=windows, min_train_rows=50)

    cards_target_all = build_cards_target(conn)
    referee_feats = build_referee_card_rate_features(
        cards_target_all, RefereeFeatureConfig(strategy=RefereeWindowStrategy.FULL_HISTORY_SHRINKAGE, min_sample=5.0)
    )
    referee_by_fixture = {f.fixture_id: f for f in referee_feats}
    cards_form = build_form_features(build_cards_stat_rows(conn, cards_target_all), elo_by_fixture, FormConfig(min_sample=3.0))
    cards_by_key = {(f.fixture_id, f.team_id): f for f in cards_form}
    cards_rows = []
    for r in cards_target_all:
        if r.home_cards is None or r.away_cards is None:
            continue
        ref = referee_by_fixture.get(r.fixture_id)
        ref_rate = ref.referee_card_rate if ref else 3.0
        for team_id, is_home, value in ((r.home_team_id, True, r.home_cards), (r.away_team_id, False, r.away_cards)):
            f = cards_by_key.get((r.fixture_id, team_id))
            if f is None:
                continue
            cards_rows.append(
                CountFeatureRow(
                    fixture_id=r.fixture_id, league_id=r.league_id, starting_at=r.starting_at,
                    team_id=team_id, is_home=is_home, value=value,
                    features=(f.value_for_rate, ref_rate, 1.0 if is_home else 0.0),
                )
            )
    cards_recs = prediction_records_count(cards_rows, windows=windows, min_train_rows=50)

    return dc_recs, corners_recs, cards_recs


def test_full_pipeline_mutating_a_future_fixture_does_not_change_past_predictions(tmp_path):
    windows = [
        (datetime(2018, 1, 1) + timedelta(days=3 * 90), datetime(2018, 1, 1) + timedelta(days=3 * 115)),
        (datetime(2018, 1, 1) + timedelta(days=3 * 115), datetime(2018, 1, 1) + timedelta(days=3 * 139)),
    ]
    future_fixture_id = N_FIXTURES  # el ultimo partido del calendario, cae en el ultimo bloque

    conn1 = get_connection(tmp_path / "run1.duckdb")
    _build_synthetic_db(conn1, mutate_fixture_id=None)
    dc1, corners1, cards1 = _run_full_pipeline(conn1, windows)
    conn1.close()

    conn2 = get_connection(tmp_path / "run2.duckdb")
    _build_synthetic_db(conn2, mutate_fixture_id=future_fixture_id)
    dc2, corners2, cards2 = _run_full_pipeline(conn2, windows)
    conn2.close()

    # el partido mutado esta en el ULTIMO bloque (futuro, windows[1]);
    # comparamos SOLO las predicciones del PRIMER bloque (windows[0], el
    # unico estrictamente anterior al partido mutado) entre las dos
    # corridas -- filtrado por FECHA, no por fixture_id, para no asumir
    # nada sobre el rango de ids de cada bloque.
    first_block_end = windows[0][1]

    def _past_home_values(recs, value_attr):
        return {
            r.fixture_id: getattr(r, value_attr)
            for r in recs
            if r.starting_at <= first_block_end and getattr(r, "is_home", True)
        }

    # DC: PredictionRecord es por fixture (no por lado) -- se usa
    # lambda_home directamente de `pred`.
    dc_past_1 = {r.fixture_id: r.pred.lambda_home for r in dc1 if r.starting_at <= first_block_end}
    dc_past_2 = {r.fixture_id: r.pred.lambda_home for r in dc2 if r.starting_at <= first_block_end}
    common_dc = set(dc_past_1) & set(dc_past_2)
    assert common_dc, "debe haber predicciones DC del primer bloque en ambas corridas"
    for fid in common_dc:
        assert dc_past_1[fid] == pytest.approx(dc_past_2[fid], abs=1e-9), f"DC cambio para fixture pasado {fid}"

    corners_past_1 = _past_home_values(corners1, "mu")
    corners_past_2 = _past_home_values(corners2, "mu")
    common_corners = set(corners_past_1) & set(corners_past_2)
    assert common_corners, "debe haber predicciones de corners del primer bloque en ambas corridas"
    for fid in common_corners:
        assert corners_past_1[fid] == pytest.approx(corners_past_2[fid], abs=1e-9), f"corners cambio para fixture {fid}"

    cards_past_1 = _past_home_values(cards1, "mu")
    cards_past_2 = _past_home_values(cards2, "mu")
    common_cards = set(cards_past_1) & set(cards_past_2)
    assert common_cards, "debe haber predicciones de tarjetas del primer bloque en ambas corridas"
    for fid in common_cards:
        assert cards_past_1[fid] == pytest.approx(cards_past_2[fid], abs=1e-9), f"tarjetas cambio para fixture {fid}"
