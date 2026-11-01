"""Fase 6 -- CLI de prediccion (PROMPT~1.MD lineas 155-160).

    python scripts/predict.py --fixture-id 12345
    python scripts/predict.py --date 2024-03-15

Carga los modelos YA ENTRENADOS desde `artifacts/` (generados por
`scripts/train_final_models.py`) -- esta CLI NUNCA reentrena. Reconstruye
las features de Fase 3 sobre el historico completo de la base local
(DuckDB, sin llamadas a la API de SportMonks -- funciona 100% offline) y
extrae, para el/los partido(s) pedidos, la fila que ya viene calculada
"como de antes de ese partido" (mismo patron query-antes-de-add de todo
el proyecto: la fila de un fixture usa SOLO datos estrictamente
anteriores a su propia fecha, sin importar que otros fixtures posteriores
tambien esten en el mismo calculo).

Nota sobre alcance real: esta base es una ingesta HISTORICA (Fase 2) -- no
tiene fixtures futuros programados (verificado: 100% de los partidos estan
FT/FTP/AET). La CLI predice cualquier fixture_id/fecha YA PRESENTE en la
base, tratando su resultado como desconocido para la prediccion (nunca lo
usa) -- exactamente lo que hace un backtest walk-forward, aplicado a un
solo partido a pedido. Extender esto a partidos geniuinamente futuros
requeriria traer el calendario proximo via `ingest/` (fuera de alcance de
Fase 6, no hay como probarlo contra esta base).

`booking points` no se calcula: el modelo de tarjetas predice el TOTAL,
nunca separo amarillas de rojas (ver reports/19), y no hay mercado real de
booking points contra el cual validar un derivado (tambien reports/19) --
se documenta como "no disponible", no se inventa un numero.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# consolas Windows (cp1252) rompen los acentos de la tabla legible -- forzar
# UTF-8 en stdout/stderr para que "Córners"/"Hándicap" salgan bien en
# cualquier terminal, no solo en las que ya usan UTF-8 por defecto.
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8")

import duckdb
import lightgbm as lgb

from features.build_context_features import ContextMatchRow, build_context_features
from features.build_elo_features import build_elo_features
from features.build_form_features import FormConfig, build_form_features, goals_target_to_stat_rows
from features.build_lineup_features import build_xi_features, load_lineup_inputs
from features.build_h2h_features import H2HConfig, H2HMatchRow, build_h2h_features
from features.build_referee_features import build_referee_card_rate_features
from features.build_style_features import StyleInputRow, build_style_features
from features.cards_target import CardsTargetRow, build_cards_target
from features.corners_target import build_corners_target
from features.elo import EloConfig
from features.goals_target import GoalsTargetRow, build_goals_target
from features.new_stats import (
    build_offsides_stat_rows,
    build_saves_stat_rows,
    build_shots_blocked_stat_rows,
    build_shots_off_target_stat_rows,
)
from features.referee import RefereeFeatureConfig, RefereeWindowStrategy
from features.team_match_stats import (
    build_cards_stat_rows,
    build_corners_stat_rows,
    build_fouls_stat_rows,
    build_shots_stat_rows,
)
from models.count_lines import build_count_matrix, derive_count_lines_from_matrix
from models.dixon_coles import DixonColesModel, DixonColesParams
from models.residual_boost import ResidualBoostModel
from models.score_lines import build_score_matrix, derive_lines_from_matrix
from scripts.league_config import (
    CL_LEAGUE_ID,
    CORNERS_MODEL_ARTIFACT_BASENAME,
    CORNERS_MODEL_BY_LEAGUE,
    GOALS_RESIDUAL_SERVED_LEAGUE_IDS,
    SERVED_MARKETS_BY_LEAGUE,
    SUPPORTED_LEAGUE_IDS,
    V1_LEAGUE_IDS,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
DB_PATH = REPO_ROOT / "data" / "football.duckdb"
ARTIFACTS_DIR = REPO_ROOT / "artifacts"

# Champions League: Dixon-Coles con parámetros propios (reports/22). La
# disponibilidad por mercado se controla en league_config.py; CL permanece
# goles-only hasta decisión de producto.
# Compatibility name retained for callers/tests; market gating uses the
# per-league map below.
GOALS_ONLY_LEAGUE_IDS = {
    lid for lid, markets in SERVED_MARKETS_BY_LEAGUE.items()
    if "goals" in markets and not ({"corners", "cards"} & markets)
}
# Prior/fallback de la forma de goles del residual (reports/47) -- MISMO
# valor que GOALS_FORM_PRIOR en scripts/train_final_models.py.
GOALS_FORM_PRIOR = 1.337

CORNERS_TOTAL_LINES = [6.5, 7.5, 8.5, 9.5, 10.5, 11.5, 12.5, 13.5]
CORNERS_SIDE_LINES = [2.5, 3.5, 4.5, 5.5, 6.5, 7.5]
CARDS_TOTAL_LINES = [1.5, 2.5, 3.5, 4.5, 5.5, 6.5]
CARDS_SIDE_LINES = [0.5, 1.5, 2.5, 3.5, 4.5]


def _line_keys(d: dict) -> dict:
    """Convierte las claves de linea (float, ej. 2.5) a string ("2.5") de
    forma EXPLICITA -- json.dumps ya hace esta conversion automaticamente,
    pero solo al serializar; si el diccionario en memoria se usa
    directamente (tests, otro codigo Python) las claves quedarian float y
    ya no coincidirian con el JSON servido. Se normaliza una sola vez aca
    para que el objeto en memoria y el JSON final sean IDENTICOS."""
    return {f"{k:g}": v for k, v in d.items()}


class FixtureNotFoundError(Exception):
    pass


def _load_artifacts():
    if not (ARTIFACTS_DIR / "manifest.json").exists():
        raise FileNotFoundError(
            f"No existen artefactos en {ARTIFACTS_DIR}. Corre primero: "
            "python scripts/train_final_models.py"
        )
    def _parse_dc_params(path: Path) -> dict[int, DixonColesParams]:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return {
            int(lid): DixonColesParams(
                league_id=int(lid),
                attack={int(t): v for t, v in p["attack"].items()},
                defense={int(t): v for t, v in p["defense"].items()},
                rho=p["rho"],
                home_advantage=p["home_advantage"],
            )
            for lid, p in raw.items()
        }

    # un solo DixonColesModel para todas las ligas -- cada DixonColesParams
    # ya trae su propio `home_advantage` (fit con su propia config), asi
    # que mezclar v1 (DC_CONFIG) y Champions League (config propia,
    # reports/22) en el mismo dict de params es seguro: predict() nunca
    # lee un home_advantage "global" del modelo, siempre el del params de
    # esa liga especifica.
    dc_params = _parse_dc_params(ARTIFACTS_DIR / "dixon_coles_params.json")
    cl_params_path = ARTIFACTS_DIR / "dixon_coles_params_cl.json"
    if cl_params_path.exists():
        dc_params.update(_parse_dc_params(cl_params_path))
    # Ligas de expansion aprobadas para goles (reports/66) -- config generica
    # de v1, persistida aparte en train_final_models.py. Sin este merge,
    # dc_model.predict() cae al fallback universal 1.3/1.1 (models/dixon_coles.py:352)
    # para CUALQUIER liga de expansion, incluso las aprobadas -- bug real
    # encontrado corriendo predicciones reales el 2026-10-18.
    expansion_params_path = ARTIFACTS_DIR / "dixon_coles_params_expansion.json"
    if expansion_params_path.exists():
        dc_params.update(_parse_dc_params(expansion_params_path))
    dc_model = DixonColesModel()
    dc_model._params = dc_params

    residual_meta = json.loads((ARTIFACTS_DIR / "residual_boost_meta.json").read_text(encoding="utf-8"))
    residual_model = ResidualBoostModel(tuple(residual_meta["feature_names"]))
    residual_model.booster = lgb.Booster(model_file=str(ARTIFACTS_DIR / "residual_boost_model.txt"))

    corners_meta = json.loads((ARTIFACTS_DIR / "corners_meta.json").read_text(encoding="utf-8"))
    corners_booster = lgb.Booster(model_file=str(ARTIFACTS_DIR / "corners_model.txt"))

    # Un booster de corners dedicado por model_key (CL, y cualquier liga de
    # expansion que lo requiera -- ver CORNERS_MODEL_ARTIFACT_BASENAME).
    # Cada key carga su propio par model.txt/meta.json si existe; si el
    # artefacto no se entreno todavia, la key queda ausente del dict y
    # predict_fixture lo trata como "no disponible".
    corners_artifacts: dict[str, dict] = {}
    for model_key, basename in CORNERS_MODEL_ARTIFACT_BASENAME.items():
        model_path = ARTIFACTS_DIR / f"{basename}_model.txt"
        meta_path = ARTIFACTS_DIR / f"{basename}_meta.json"
        if model_path.exists() and meta_path.exists():
            corners_artifacts[model_key] = {
                "booster": lgb.Booster(model_file=str(model_path)),
                "meta": json.loads(meta_path.read_text(encoding="utf-8")),
            }

    cards_meta = json.loads((ARTIFACTS_DIR / "cards_meta.json").read_text(encoding="utf-8"))
    cards_booster = lgb.Booster(model_file=str(ARTIFACTS_DIR / "cards_model.txt"))

    manifest = json.loads((ARTIFACTS_DIR / "manifest.json").read_text(encoding="utf-8"))

    return {
        "dc_model": dc_model,
        "residual_model": residual_model,
        "corners_booster": corners_booster,
        "corners_meta": corners_meta,
        "corners_artifacts": corners_artifacts,
        "cards_booster": cards_booster,
        "cards_meta": cards_meta,
        "manifest": manifest,
    }


def _get_query_fixture_info(conn, fixture_ids: list[int]) -> dict[int, dict]:
    """Info CRUDA (de `fixtures`, sin pasar por ningun target-builder) de
    fixtures que puede que TODAVIA no tengan resultado -- necesaria para
    inyectar una fila sintetica cuando el fixture pedido es genuinamente
    futuro y por eso no aparece en `build_goals_target`/`build_cards_target`
    (que filtran a partidos ya jugados, por diseño: son targets)."""
    if not fixture_ids:
        return {}
    rows = conn.execute(
        """
        SELECT f.fixture_id, f.league_id, f.season_id, f.starting_at,
               f.home_team_id, f.away_team_id, l.sub_type,
               COALESCE(r.canonical_referee_id, r.referee_id) AS referee_canonical_id
        FROM fixtures f
        JOIN leagues l ON f.league_id = l.league_id
        LEFT JOIN referees r ON f.referee_id = r.referee_id
        WHERE f.fixture_id = ANY(?)
        """,
        [fixture_ids],
    ).fetchall()
    return {
        fid: {
            "league_id": lid, "season_id": sid, "starting_at": st,
            "home_team_id": ht, "away_team_id": at,
            "is_cup_competition": sub == "cup_international",
            "referee_canonical_id": ref_id,
        }
        for fid, lid, sid, st, ht, at, sub, ref_id in rows
    }


def _inject_placeholder_fixtures(
    query_fixture_ids: list[int],
    known_ids: set[int],
    info_by_fixture: dict[int, dict],
) -> list[int]:
    """IDs de `query_fixture_ids` que todavia no estan en `known_ids` (no
    jugados) Y de los que se pudo obtener info cruda -- estos son los que
    necesitan una fila sintetica en cada lista de target/features."""
    return [fid for fid in query_fixture_ids if fid not in known_ids and fid in info_by_fixture]


def _build_feature_bundle(conn, query_fixture_ids: list[int] | None = None):
    """Reconstruye TODAS las features de Fase 3 sobre el historico
    completo (mismo ensamblado que scripts/train_final_models.py) -- no
    hay atajo: la garantia anti-fuga de cada familia depende de procesar
    la cronologia completa, no un subconjunto.

    `query_fixture_ids`: si alguno de estos fixtures TODAVIA no tiene
    resultado cargado (genuinamente futuro -- ver
    `scripts/ingest_upcoming_fixtures.py`), se le inyecta una fila
    SINTETICA (placeholder, con el resultado en 0/None segun el tipo) en
    cada lista de target antes de correr los builders -- el patron
    query-antes-de-add de TODO el proyecto ya garantiza que esa fila
    placeholder nunca se "lee" como si fuera un resultado real: el
    builder calcula la feature del fixture ANTES de agregar su propio
    valor al historial, y nada se consulta despues de agregarlo (es,
    literalmente, el ultimo partido cronologico de la corrida). Sin esto,
    un fixture no jugado no aparece en NINGUN target-builder (todos
    filtran a partidos con resultado, por diseño: son targets) y la
    prediccion caeria a defaults neutros (Elo 1500/1500, etc.) en vez de
    usar la fuerza REAL de los equipos."""
    query_fixture_ids = query_fixture_ids or []
    query_info = _get_query_fixture_info(conn, query_fixture_ids)

    goals_target = build_goals_target(conn)
    missing_goals = _inject_placeholder_fixtures(query_fixture_ids, {r.fixture_id for r in goals_target}, query_info)
    for fid in missing_goals:
        info = query_info[fid]
        goals_target.append(GoalsTargetRow(
            fixture_id=fid, league_id=info["league_id"], starting_at=info["starting_at"],
            home_team_id=info["home_team_id"], away_team_id=info["away_team_id"],
            home_goals=0, away_goals=0, season_id=info["season_id"],
        ))
    elo_feats = build_elo_features(goals_target, EloConfig())
    elo_by_fixture = {f.fixture_id: (f.home_elo_prior, f.away_elo_prior) for f in elo_feats}

    # ---- forma de goles adoptada en reports/47 (residual de goles) -- MISMA
    # config que scripts/train_final_models.py ----
    goals_by_key = {
        (f.fixture_id, f.team_id): f
        for f in build_form_features(
            goals_target_to_stat_rows(goals_target), elo_by_fixture,
            FormConfig(season_reset_retain_fraction=0.5, absolute_cold_start_prior=GOALS_FORM_PRIOR),
        )
    }
    # reaudit_xi_turnover_backtest.py: solo XI_FEATURE_NAMES paso el umbral
    # de adopcion -- build_lineup_turnover_features no se llama aca.
    lineup_rows, lineup_quality_rows, lineup_fixture_rows = load_lineup_inputs(conn)
    xi_by_key = {(f.fixture_id, f.team_id): f for f in build_xi_features(lineup_rows, lineup_quality_rows, lineup_fixture_rows)}

    ctx_raw = conn.execute(
        """
        SELECT f.fixture_id, f.league_id, f.season_id, f.starting_at, f.home_team_id, f.away_team_id,
               f.home_goals, f.away_goals, l.sub_type
        FROM fixtures f JOIN leagues l ON f.league_id = l.league_id
        WHERE f.home_goals IS NOT NULL AND f.away_goals IS NOT NULL
        """
    ).fetchall()
    ctx_rows = [
        ContextMatchRow(
            fixture_id=fid, league_id=lid, season_id=sid, starting_at=st,
            home_team_id=ht, away_team_id=at, home_goals=hg, away_goals=ag,
            is_cup_competition=(sub == "cup_international"),
        )
        for fid, lid, sid, st, ht, at, hg, ag, sub in ctx_raw
    ]
    missing_ctx = _inject_placeholder_fixtures(query_fixture_ids, {r.fixture_id for r in ctx_rows}, query_info)
    for fid in missing_ctx:
        info = query_info[fid]
        ctx_rows.append(ContextMatchRow(
            fixture_id=fid, league_id=info["league_id"], season_id=info["season_id"], starting_at=info["starting_at"],
            home_team_id=info["home_team_id"], away_team_id=info["away_team_id"],
            home_goals=0, away_goals=0, is_cup_competition=info["is_cup_competition"],
        ))
    ctx_by_key = {(f.fixture_id, f.team_id): f for f in build_context_features(ctx_rows)}

    cards_target_all = build_cards_target(conn)
    cards_target_actual = list(cards_target_all)
    missing_cards = _inject_placeholder_fixtures(query_fixture_ids, {r.fixture_id for r in cards_target_all}, query_info)
    for fid in missing_cards:
        info = query_info[fid]
        cards_target_all.append(CardsTargetRow(
            fixture_id=fid, league_id=info["league_id"], starting_at=info["starting_at"],
            referee_canonical_id=info["referee_canonical_id"], cards_total=0, source="aggregate",
            target_uncertain=False, home_team_id=info["home_team_id"], away_team_id=info["away_team_id"],
            home_cards=0, away_cards=0,
        ))
    referee_by_fixture = {
        f.fixture_id: f
        for f in build_referee_card_rate_features(
            cards_target_all, RefereeFeatureConfig(strategy=RefereeWindowStrategy.FULL_HISTORY_SHRINKAGE, min_sample=15.0)
        )
    }
    h2h_rows = [
        H2HMatchRow(fixture_id=r.fixture_id, league_id=r.league_id, starting_at=r.starting_at,
                     home_team_id=r.home_team_id, away_team_id=r.away_team_id,
                     home_goals=r.home_goals, away_goals=r.away_goals)
        for r in goals_target
    ]
    h2h_by_key = {(f.fixture_id, f.team_id): f for f in build_h2h_features(h2h_rows, H2HConfig())}

    corners_target = build_corners_target(conn)
    corners_by_key = {
        (f.fixture_id, f.team_id): f
        for f in build_form_features(
            build_corners_stat_rows(conn), elo_by_fixture,
            FormConfig(season_reset_retain_fraction=0.7, absolute_cold_start_prior=4.93),
        )
    }
    shots_form = build_form_features(
        build_shots_stat_rows(conn), elo_by_fixture,
        FormConfig(season_reset_retain_fraction=0.7, absolute_cold_start_prior=11.0),
    )
    shots_by_key = {(f.fixture_id, f.team_id): f for f in shots_form}
    style_corners_by_key = {
        (f.fixture_id, f.team_id): f
        for f in build_style_features(
            {k: StyleInputRow(v.fixture_id, v.team_id, v.league_id, v.value_for_rate, v.value_against_rate) for k, v in corners_by_key.items()},
            {k: StyleInputRow(v.fixture_id, v.team_id, v.league_id, v.value_for_rate, v.value_against_rate) for k, v in shots_by_key.items()},
            {}, {},
        )
    }

    cards_target_v1 = cards_target_actual
    cards_by_key = {
        (f.fixture_id, f.team_id): f
        for f in build_form_features(
            build_cards_stat_rows(conn, cards_target_actual), elo_by_fixture,
            FormConfig(season_reset_retain_fraction=0.9, absolute_cold_start_prior=2.27),
        )
    }
    fouls_form = build_form_features(
        build_fouls_stat_rows(conn), elo_by_fixture,
        FormConfig(season_reset_retain_fraction=0.9, absolute_cold_start_prior=12.34),
    )
    fouls_by_key = {(f.fixture_id, f.team_id): f for f in fouls_form}
    style_cards_by_key = {
        (f.fixture_id, f.team_id): f
        for f in build_style_features(
            {}, {},
            {k: StyleInputRow(v.fixture_id, v.team_id, v.league_id, v.value_for_rate, v.value_against_rate) for k, v in cards_by_key.items()},
            {k: StyleInputRow(v.fixture_id, v.team_id, v.league_id, v.value_for_rate, v.value_against_rate) for k, v in fouls_by_key.items()},
        )
    }

    # ---- variables nuevas adoptadas en reports/42 (ver features/new_stats.py) ----
    sot_by_key = {
        (f.fixture_id, f.team_id): f
        for f in build_form_features(
            build_shots_off_target_stat_rows(conn), elo_by_fixture,
            FormConfig(season_reset_retain_fraction=0.7, absolute_cold_start_prior=5.6),
        )
    }
    saves_by_key = {
        (f.fixture_id, f.team_id): f
        for f in build_form_features(
            build_saves_stat_rows(conn), elo_by_fixture,
            FormConfig(season_reset_retain_fraction=0.7, absolute_cold_start_prior=3.0),
        )
    }
    offsides_by_key = {
        (f.fixture_id, f.team_id): f
        for f in build_form_features(
            build_offsides_stat_rows(conn), elo_by_fixture,
            FormConfig(season_reset_retain_fraction=0.7, absolute_cold_start_prior=1.9),
        )
    }
    shots_blocked_by_key = {
        (f.fixture_id, f.team_id): f
        for f in build_form_features(
            build_shots_blocked_stat_rows(conn), elo_by_fixture,
            FormConfig(season_reset_retain_fraction=0.7, absolute_cold_start_prior=3.1),
        )
    }
    venue_flags = {
        fid: (1.0 if neutral else 0.0, 1.0 if second_leg else 0.0)
        for fid, neutral, second_leg in conn.execute(
            "SELECT fixture_id, neutral_venue, is_second_leg FROM fixtures"
        ).fetchall()
    }

    return {
        "goals_target_by_id": {r.fixture_id: r for r in goals_target},
        "corners_target_by_id": {r.fixture_id: r for r in corners_target},
        "cards_target_by_id": {r.fixture_id: r for r in cards_target_v1},
        "elo_by_fixture": elo_by_fixture,
        "ctx_by_key": ctx_by_key,
        "referee_by_fixture": referee_by_fixture,
        "h2h_by_key": h2h_by_key,
        "corners_by_key": corners_by_key,
        "shots_by_key": shots_by_key,
        "style_corners_by_key": style_corners_by_key,
        "cards_by_key": cards_by_key,
        "fouls_by_key": fouls_by_key,
        "style_cards_by_key": style_cards_by_key,
        "sot_by_key": sot_by_key,
        "goals_by_key": goals_by_key,
        "xi_by_key": xi_by_key,
        "saves_by_key": saves_by_key,
        "offsides_by_key": offsides_by_key,
        "shots_blocked_by_key": shots_blocked_by_key,
        "venue_flags": venue_flags,
    }


def _new_stat_trio(by_key: dict, fixture_id: int, team_id: int) -> tuple[float, float, float]:
    """Mismo trio (for_rate, against_rate, rolling5) que las features
    existentes de córners/tiros -- ver `features/new_stats.py` (reports/42)."""
    f = by_key.get((fixture_id, team_id))
    if f is None:
        return (0.0, 0.0, 0.0)
    rolling5 = f.value_for_rolling.get(5)
    return (f.value_for_rate, f.value_against_rate, rolling5 if rolling5 is not None else f.value_for_rate)


def _residual_features(bundle, fixture_id, team_id, opp_id, is_home):
    own_ctx = bundle["ctx_by_key"].get((fixture_id, team_id))
    if own_ctx is None:
        return None
    own_elo, away_elo = bundle["elo_by_fixture"].get(fixture_id, (1500.0, 1500.0))
    own_elo_val = own_elo if is_home else away_elo
    opp_elo_val = away_elo if is_home else own_elo
    ref = bundle["referee_by_fixture"].get(fixture_id)
    h2h = bundle["h2h_by_key"].get((fixture_id, team_id))
    own_g = bundle["goals_by_key"].get((fixture_id, team_id))
    opp_g = bundle["goals_by_key"].get((fixture_id, opp_id))
    return (
        own_elo_val - opp_elo_val, opp_elo_val,
        float(own_ctx.rest_days) if own_ctx.rest_days is not None else 7.0,
        float(own_ctx.matches_last_14_days), float(own_ctx.league_position_before),
        1.0 if own_ctx.is_first_match_of_season else 0.0,
        ref.referee_card_rate if ref else 4.7, ref.referee_effective_sample if ref else 0.0,
        h2h.h2h_goals_for_rate if h2h else 1.3, h2h.h2h_effective_sample if h2h else 0.0,
        1.0 if is_home else 0.0,
    ) + _new_stat_trio(bundle["sot_by_key"], fixture_id, team_id) + (
        own_g.value_for_rate if own_g else GOALS_FORM_PRIOR,
        own_g.value_against_rate if own_g else GOALS_FORM_PRIOR,
        opp_g.value_for_rate if opp_g else GOALS_FORM_PRIOR,
        opp_g.value_against_rate if opp_g else GOALS_FORM_PRIOR,
    )


# reaudit_xi_turnover_backtest.py: solo XI_FEATURE_NAMES paso el umbral de
# adopcion, y solo en tarjetas -- build_lineup_turnover_features NO se usa
# aca (ninguna variante con turnover gano a XI sola).
def _xi_features(bundle, fixture_id, team_id):
    xi = bundle["xi_by_key"].get((fixture_id, team_id))
    values = (
        xi.xi_continuity if xi else None, xi.xi_delta if xi else None,
        xi.xi_effective_sample if xi else None, xi.xi_n_valid if xi else None,
        xi.xi_attenuation if xi else None,
        xi.xi_usual_absent_weight if xi else None,
        xi.xi_new_starters_count if xi else None,
        float(xi.xi_available) if xi else 0.0,
    )
    return tuple(float(v) if v is not None else float("nan") for v in values)


def _count_features_corners(bundle, fixture_id, team_id, opp_id, is_home):
    own_c = bundle["corners_by_key"].get((fixture_id, team_id))
    opp_c = bundle["corners_by_key"].get((fixture_id, opp_id))
    own_s = bundle["shots_by_key"].get((fixture_id, team_id))
    own_style = bundle["style_corners_by_key"].get((fixture_id, team_id))
    own_ctx = bundle["ctx_by_key"].get((fixture_id, team_id))
    if own_c is None or opp_c is None or own_s is None or own_ctx is None:
        return None
    own_elo, away_elo = bundle["elo_by_fixture"].get(fixture_id, (1500.0, 1500.0))
    own_elo_val = own_elo if is_home else away_elo
    opp_elo_val = away_elo if is_home else own_elo
    return (
        own_c.value_for_rate, own_c.value_against_rate,
        own_c.value_for_rolling.get(5) if own_c.value_for_rolling.get(5) is not None else own_c.value_for_rate,
        opp_c.value_against_rate, opp_c.value_for_rate, own_s.value_for_rate,
        own_style.corners_per_shot if (own_style and own_style.corners_per_shot is not None) else 0.0,
        own_elo_val, opp_elo_val,
        float(own_ctx.rest_days) if own_ctx.rest_days is not None else 7.0,
        float(own_ctx.matches_last_14_days), float(own_ctx.league_position_before),
        1.0 if is_home else 0.0,
    )


def _count_features_cards(bundle, fixture_id, team_id, opp_id, is_home):
    own_c = bundle["cards_by_key"].get((fixture_id, team_id))
    opp_c = bundle["cards_by_key"].get((fixture_id, opp_id))
    own_f = bundle["fouls_by_key"].get((fixture_id, team_id))
    own_style = bundle["style_cards_by_key"].get((fixture_id, team_id))
    own_ctx = bundle["ctx_by_key"].get((fixture_id, team_id))
    if own_c is None or opp_c is None or own_f is None or own_ctx is None:
        return None
    own_elo, away_elo = bundle["elo_by_fixture"].get(fixture_id, (1500.0, 1500.0))
    own_elo_val = own_elo if is_home else away_elo
    opp_elo_val = away_elo if is_home else own_elo
    ref = bundle["referee_by_fixture"].get(fixture_id)
    ref_rate = ref.referee_card_rate if ref else 4.7
    ref_eff = ref.referee_effective_sample if ref else 0.0
    return (
        own_c.value_for_rate, own_c.value_against_rate,
        own_c.value_for_rolling.get(5) if own_c.value_for_rolling.get(5) is not None else own_c.value_for_rate,
        opp_c.value_against_rate, opp_c.value_for_rate, own_f.value_for_rate,
        own_style.cards_per_foul if (own_style and own_style.cards_per_foul is not None) else 0.0,
        ref_rate, ref_eff, own_elo_val, opp_elo_val,
        float(own_ctx.rest_days) if own_ctx.rest_days is not None else 7.0,
        float(own_ctx.matches_last_14_days), float(own_ctx.league_position_before),
        1.0 if is_home else 0.0,
    ) + (
        _new_stat_trio(bundle["sot_by_key"], fixture_id, team_id)
        + _new_stat_trio(bundle["saves_by_key"], fixture_id, team_id)
        + _new_stat_trio(bundle["offsides_by_key"], fixture_id, team_id)
        + _new_stat_trio(bundle["shots_blocked_by_key"], fixture_id, team_id)
        + bundle["venue_flags"].get(fixture_id, (0.0, 0.0))
        + _xi_features(bundle, fixture_id, team_id)
    )


def predict_fixture(fixture_id: int, bundle: dict, models: dict) -> dict:
    """Devuelve el diccionario completo de lineas/probabilidades para un
    fixture -- la funcion que consume el smoke test, sin pasar por argparse
    ni por stdout."""
    goals_row = bundle["goals_target_by_id"].get(fixture_id)
    if goals_row is None:
        raise FixtureNotFoundError(
            f"fixture_id={fixture_id} no tiene target de goles valido (no encontrado, o sin resultado "
            "cargado en la base) -- no se puede predecir."
        )
    supported_leagues = list(SUPPORTED_LEAGUE_IDS)
    if goals_row.league_id not in supported_leagues:
        raise FixtureNotFoundError(
            f"fixture_id={fixture_id} pertenece a league_id={goals_row.league_id}, fuera de las ligas "
            f"con modelo entrenado ({supported_leagues})."
        )
    served_markets = SERVED_MARKETS_BY_LEAGUE.get(goals_row.league_id, frozenset())
    has_goals_residual = goals_row.league_id in GOALS_RESIDUAL_SERVED_LEAGUE_IDS

    result = {
        "fixture_id": fixture_id,
        "league_id": goals_row.league_id,
        "home_team_id": goals_row.home_team_id,
        "away_team_id": goals_row.away_team_id,
        "starting_at": goals_row.starting_at.isoformat(),
    }

    # ---- goles ----
    if "goals" not in served_markets:
        # Liga de expansion sin aprobar en goles (reports/66): sin esto,
        # dc_model.predict() cae al fallback universal 1.3/1.1 de
        # models/dixon_coles.py:352 (sin params para esa liga) y lo
        # devuelve como si fuera una prediccion real -- bug encontrado
        # corriendo predicciones reales el 2026-10-18.
        result["goals"] = {
            "available": False,
            "reason": (
                f"mercado de goles no habilitado para liga {goals_row.league_id} "
                "(no paso el gate de reports/66)."
            ),
        }
    else:
        dc_model: DixonColesModel = models["dc_model"]
        dc_pred = dc_model.predict(goals_row.home_team_id, goals_row.away_team_id, goals_row.league_id)

        if not has_goals_residual:
            # Champions League y ligas de expansion: sin residual -- el
            # booster compartido nunca vio estos partidos en entrenamiento
            # (solo v1), aplicarlo extrapolaria fuera de su dominio. Se usa
            # la lambda de DC directa, misma decision que reports/22 (CL).
            lam_home, lam_away = dc_pred.lambda_home, dc_pred.lambda_away
        else:
            residual_model: ResidualBoostModel = models["residual_model"]
            home_feats = _residual_features(bundle, fixture_id, goals_row.home_team_id, goals_row.away_team_id, True)
            away_feats = _residual_features(bundle, fixture_id, goals_row.away_team_id, goals_row.home_team_id, False)
            if home_feats is not None and away_feats is not None:
                n_expected = len(residual_model.feature_names)
                if len(home_feats) != n_expected or len(away_feats) != n_expected:
                    raise RuntimeError(
                        f"residual_boost_meta.json declara {n_expected} features pero _residual_features "
                        f"construyo {len(home_feats)}/{len(away_feats)} -- predict.py y "
                        "train_final_models.py divergieron; reentrenar o corregir el orden."
                    )
                lam_home = residual_model.predict_one(dc_pred.lambda_home, home_feats)
                lam_away = residual_model.predict_one(dc_pred.lambda_away, away_feats)
            else:
                lam_home, lam_away = dc_pred.lambda_home, dc_pred.lambda_away

        matrix = build_score_matrix(lam_home, lam_away, max_goals=10)
        goals_lines = derive_lines_from_matrix(matrix, lam_home, lam_away, dc_pred.rho)

        result["goals"] = {
            "lambda_home": lam_home,
            "lambda_away": lam_away,
            "total_over": _line_keys(goals_lines.total_over),
            "home_over": _line_keys(goals_lines.home_over),
            "away_over": _line_keys(goals_lines.away_over),
            "1x2": {"home": goals_lines.p_home_win, "draw": goals_lines.p_draw, "away": goals_lines.p_away},
            "btts": {"yes": goals_lines.p_btts, "no": goals_lines.p_btts_no},
            "handicap_0": {
                "home": goals_lines.p_home_win_handicap_0,
                "draw": goals_lines.p_handicap_draw_0,
                "away": goals_lines.p_away_win_handicap_0,
            },
        }

    # ---- corners ----
    if "corners" not in served_markets:
        result["corners"] = {
            "available": False,
            "reason": (
                f"mercado de córners no habilitado para liga {goals_row.league_id} "
                "(serving pendiente de decisión de producto)."
            ),
        }
    else:
        corners_model_key = CORNERS_MODEL_BY_LEAGUE.get(goals_row.league_id, "shared")
        if corners_model_key == "shared":
            corners_meta = models["corners_meta"]
            corners_booster = models["corners_booster"]
        else:
            dedicated = models["corners_artifacts"].get(corners_model_key)
            corners_meta = dedicated["meta"] if dedicated else None
            corners_booster = dedicated["booster"] if dedicated else None
        if corners_meta is None or corners_booster is None:
            result["corners"] = {"available": False, "reason": "artefacto de córners específico de la liga no entrenado"}
        else:
            home_c_feats = _count_features_corners(bundle, fixture_id, goals_row.home_team_id, goals_row.away_team_id, True)
            away_c_feats = _count_features_corners(bundle, fixture_id, goals_row.away_team_id, goals_row.home_team_id, False)
            if home_c_feats is not None and away_c_feats is not None:
                mu_h, mu_a = corners_booster.predict([list(home_c_feats), list(away_c_feats)])
                alpha = corners_meta["alpha_by_league"].get(str(goals_row.league_id), corners_meta["global_alpha"])
                c_matrix = build_count_matrix(max(1e-6, float(mu_h)), alpha, max(1e-6, float(mu_a)), alpha, max_count=25)
                c_lines = derive_count_lines_from_matrix(c_matrix, CORNERS_TOTAL_LINES, CORNERS_SIDE_LINES)
                result["corners"] = {
                    "mu_home": float(mu_h), "mu_away": float(mu_a), "alpha": alpha,
                    "total_over": _line_keys(c_lines.total_over), "home_over": _line_keys(c_lines.home_over), "away_over": _line_keys(c_lines.away_over),
                }
            else:
                result["corners"] = {"available": False, "reason": "sin features de Forma de córners/tiros suficientes para este partido"}

    # ---- tarjetas ----
    if "cards" not in served_markets:
        result["cards"] = {
            "available": False,
            "reason": (
                f"mercado de tarjetas no habilitado para liga {goals_row.league_id} "
                "(serving pendiente de decisión de producto)."
            ),
        }
    else:
        cards_meta = models["cards_meta"]
        cards_booster: lgb.Booster = models["cards_booster"]
        home_k_feats = _count_features_cards(bundle, fixture_id, goals_row.home_team_id, goals_row.away_team_id, True)
        away_k_feats = _count_features_cards(bundle, fixture_id, goals_row.away_team_id, goals_row.home_team_id, False)
        if home_k_feats is not None and away_k_feats is not None:
            mu_h, mu_a = cards_booster.predict([list(home_k_feats), list(away_k_feats)])
            alpha = cards_meta["alpha_by_league"].get(str(goals_row.league_id), cards_meta["global_alpha"])
            k_matrix = build_count_matrix(max(1e-6, float(mu_h)), alpha, max(1e-6, float(mu_a)), alpha, max_count=20)
            k_lines = derive_count_lines_from_matrix(k_matrix, CARDS_TOTAL_LINES, CARDS_SIDE_LINES)
            result["cards"] = {
                "mu_home": float(mu_h), "mu_away": float(mu_a), "alpha": alpha,
                "total_over": _line_keys(k_lines.total_over), "home_over": _line_keys(k_lines.home_over), "away_over": _line_keys(k_lines.away_over),
            }
        else:
            result["cards"] = {"available": False, "reason": "sin features de Forma de tarjetas/faltas suficientes para este partido"}

    result["booking_points"] = {
        "available": False,
        "reason": (
            "el modelo de tarjetas predice el TOTAL, nunca separa amarillas (10 pts) de rojas (25 pts) -- "
            "y no hay mercado real de booking points en la base contra el cual validar un derivado (ver reports/19)."
        ),
    }
    return result


def _print_readable(result: dict) -> None:
    print(f"\n=== Fixture {result['fixture_id']} (liga {result['league_id']}, {result['starting_at']}) ===")
    g = result["goals"]
    if not g.get("available", True):
        print(f"\nGoles: no disponible -- {g['reason']}")
    else:
        print(f"\nGoles -- lambda local={g['lambda_home']:.2f} visitante={g['lambda_away']:.2f}")
        print("  Totales:  " + "  ".join(f">{k}: {v:.3f}" for k, v in g["total_over"].items()))
        print("  Local:    " + "  ".join(f">{k}: {v:.3f}" for k, v in g["home_over"].items()))
        print("  Visitante:" + "  ".join(f">{k}: {v:.3f}" for k, v in g["away_over"].items()))
        print(f"  1X2: local={g['1x2']['home']:.3f} empate={g['1x2']['draw']:.3f} visitante={g['1x2']['away']:.3f}")
        print(f"  BTTS: si={g['btts']['yes']:.3f} no={g['btts']['no']:.3f}")
        print(f"  Hándicap 0: local={g['handicap_0']['home']:.3f} empate={g['handicap_0']['draw']:.3f} visitante={g['handicap_0']['away']:.3f}")

    for market_name, key in (("Córners", "corners"), ("Tarjetas", "cards")):
        m = result[key]
        print(f"\n{market_name}:")
        if not m.get("available", True):
            print(f"  no disponible -- {m['reason']}")
            continue
        print(f"  mu local={m['mu_home']:.2f} visitante={m['mu_away']:.2f} (alpha={m['alpha']:.3f})")
        print("  Totales:  " + "  ".join(f">{k}: {v:.3f}" for k, v in m["total_over"].items()))
        print("  Local:    " + "  ".join(f">{k}: {v:.3f}" for k, v in m["home_over"].items()))
        print("  Visitante:" + "  ".join(f">{k}: {v:.3f}" for k, v in m["away_over"].items()))

    print(f"\nBooking points: no disponible -- {result['booking_points']['reason']}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Predice lineas/probabilidades para uno o mas partidos, offline.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--fixture-id", type=int, help="ID de un fixture ya presente en la base.")
    group.add_argument("--date", type=str, help="Fecha YYYY-MM-DD -- predice todos los fixtures v1 de ese dia.")
    parser.add_argument("--json-only", action="store_true", help="Solo imprime el JSON, sin la tabla legible.")
    args = parser.parse_args()

    models = _load_artifacts()
    conn = duckdb.connect(str(DB_PATH), read_only=True)
    conn.execute("PRAGMA disable_progress_bar")

    if args.fixture_id is not None:
        fixture_ids = [args.fixture_id]
    else:
        try:
            target_date = datetime.strptime(args.date, "%Y-%m-%d").date()
        except ValueError:
            print(f"Fecha invalida: {args.date} (formato esperado YYYY-MM-DD)", file=sys.stderr)
            sys.exit(1)
        rows = conn.execute(
            "SELECT fixture_id FROM fixtures WHERE CAST(starting_at AS DATE) = ? AND league_id = ANY(?)",
            [target_date, list(SUPPORTED_LEAGUE_IDS)],
        ).fetchall()
        fixture_ids = [r[0] for r in rows]
        if not fixture_ids:
            print(f"No hay fixtures de las ligas con modelo entrenado en la fecha {args.date}.", file=sys.stderr)

    bundle = _build_feature_bundle(conn, query_fixture_ids=fixture_ids)
    conn.close()

    results = []
    for fid in fixture_ids:
        try:
            results.append(predict_fixture(fid, bundle, models))
        except FixtureNotFoundError as exc:
            print(f"[fixture {fid}] {exc}", file=sys.stderr)

    if not args.json_only:
        for r in results:
            _print_readable(r)
        print()

    print(json.dumps(results, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
