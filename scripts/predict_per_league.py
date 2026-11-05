"""Prediccion para el sistema 'un modelo por liga' (goles/corners/tarjetas),
separado del scripts/predict.py original (pipeline compartido viejo, otros
artefactos). Sirve las 7 ligas entrenadas en esta sesion -- ver
artifacts/<prefijo>_manifest.json por liga.

Truco central para predecir un partido NUEVO (sin jugar) sin reescribir
ninguna feature: se agrega una fila VIRTUAL al final de la cronologia de
partidos reales (fixture_id=-1, fecha=match_date), con valores placeholder
en los campos que las funciones de features necesitan pero no pueden
conocerse de antemano (goles/corners/tarjetas del partido hipotetico).
Como todas las funciones de features (build_elo_features,
build_form_features, build_context_features, etc.) procesan en orden
cronologico estricto con el patron "query ANTES de add" (ver
features/temporal_window.py), el valor que se LEE para la fila virtual
usa EXCLUSIVAMENTE el historial real anterior -- nunca el placeholder.
Como la fila virtual es la ULTIMA de la secuencia, el "add" posterior (que
si usa el placeholder y "contamina" el historial en memoria) nunca afecta
ninguna lectura: el proceso completo se descarta despues de leer esa unica
fila. Mismo truco se usa para corners/tarjetas (TeamStatMatchRow admite
value=None explicitamente para "sin observacion", asi que ahi ni siquiera
hace falta un placeholder -- se respeta la politica de huecos real).

Uso:
    python scripts/predict_per_league.py --league-id 564 --home-team-id 86 --away-team-id 83
"""

import argparse
import json
from datetime import datetime, timedelta
from pathlib import Path

import duckdb
import lightgbm as lgb

from features.build_context_features import ContextMatchRow, build_context_features
from features.build_elo_features import build_elo_features
from features.build_form_features import FormConfig, build_form_features, goals_target_to_stat_rows
from features.build_h2h_features import H2HConfig, H2HMatchRow, build_h2h_features
from features.build_referee_features import build_referee_card_rate_features
from features.cards_target import build_cards_target
from features.elo import EloConfig
from features.goals_target import GoalsTargetRow
from features.new_stats import build_shots_off_target_stat_rows
from features.referee import RefereeFeatureConfig, RefereeWindowStrategy
from models.baselines import GoalPrediction, TeamMeanPoisson, TeamMeanPoissonConfig
from models.count_lines import build_count_matrix, derive_count_lines_from_matrix
from models.dixon_coles import DixonColesConfig, DixonColesModel, DixonColesParams
from models.score_lines import build_score_matrix, tau
from scripts.clean_league_data import load_clean_fixtures
from scripts.train_argentina_production import build_corners_rows_with_crosses
from scripts.train_betplay_production import build_corners_rows_with_sot as build_betplay_corners_rows_with_sot
from scripts.train_belgium_production import build_belgium_cards_rows_with_saves
from scripts.train_brazil_production import build_cards_rows_with_saves
from scripts.train_championship_production import build_cards_rows_with_xi as build_cards_rows_with_xi_championship
from scripts.train_china_superleague_production import build_china_cards_rows, build_china_corners_rows
from scripts.train_ligue1_production import build_corners_rows_with_passes
from scripts.train_la_liga2_production import build_cards_rows_with_blocked, build_corners_rows_with_sot
from scripts.train_portugal_production import build_cards_rows_with_xi
from scripts.train_uruguay_production import build_uruguay_cards_rows_with_off_target
from scripts.train_kleague1_production import build_kleague1_cards_rows_with_blocked
from scripts.train_denmark_production import build_denmark_cards_rows_with_offsides
from scripts.train_saudi_production import build_saudi_corners_rows_with_possession
from scripts.train_sweden_production import build_sweden_cards_rows_with_xi
from scripts.train_serie_a_production import build_corners_rows_with_xi as build_corners_rows_with_xi_seriea
from scripts.train_peru_production import build_corners_rows_with_xi as build_corners_rows_with_xi_peru
from scripts.train_cards_single_league import build_cards_rows
from scripts.train_corners_single_league import SIDE_LINES as CORNERS_SIDE_LINES
from scripts.train_corners_single_league import TOTAL_LINES as CORNERS_TOTAL_LINES
from scripts.train_corners_single_league import build_corners_rows
from scripts.train_cards_single_league import SIDE_LINES as CARDS_SIDE_LINES
from scripts.train_cards_single_league import TOTAL_LINES as CARDS_TOTAL_LINES
from scripts.train_goals_single_league import to_target_rows

REPO_ROOT = Path(__file__).resolve().parents[1]
DB_PATH = REPO_ROOT / "data" / "football.duckdb"
ARTIFACTS_DIR = REPO_ROOT / "artifacts"
GOALS_FORM_PRIOR = 1.337

# prefijo de artefactos + builders de corners/tarjetas por liga (los mismos
# usados en cada scripts/train_<liga>_production.py -- nunca reimplementados
# aca, para que servir y entrenar nunca se desincronicen).
LEAGUE_REGISTRY = {
    564: {
        "prefix": "la_liga_564",
        "corners_builder": lambda conn, rows, lid, vr: build_corners_rows(conn, rows, lid, virtual_row=vr),
        "cards_builder": lambda conn, rows, lid, vr, ref_id: build_cards_rows(conn, rows, lid, virtual_row=vr, virtual_referee_id=ref_id),
    },
    82: {
        "prefix": "bundesliga_82",
        "corners_builder": lambda conn, rows, lid, vr: build_corners_rows(conn, rows, lid, virtual_row=vr),
        "cards_builder": lambda conn, rows, lid, vr, ref_id: build_cards_rows(conn, rows, lid, cards_form_half_life_days=30.0, include_trailing=False, virtual_row=vr, virtual_referee_id=ref_id),
    },
    8: {
        "prefix": "premier_league_8",
        "corners_builder": lambda conn, rows, lid, vr: build_corners_rows(conn, rows, lid, corners_form_half_life_days=120.0, include_trailing=False, virtual_row=vr),
        "cards_builder": lambda conn, rows, lid, vr, ref_id: build_cards_rows(conn, rows, lid, cards_form_half_life_days=45.0, include_trailing=False, virtual_row=vr, virtual_referee_id=ref_id),
    },
    384: {
        "prefix": "serie_a_384",
        "corners_builder": lambda conn, rows, lid, vr: build_corners_rows_with_xi_seriea(conn, rows, lid, virtual_row=vr),
        "cards_builder": lambda conn, rows, lid, vr, ref_id: build_cards_rows(conn, rows, lid, virtual_row=vr, virtual_referee_id=ref_id),
    },
    636: {
        "prefix": "argentina_636",
        "corners_builder": lambda conn, rows, lid, vr: build_corners_rows_with_crosses(conn, rows, lid, virtual_row=vr),
        "cards_builder": lambda conn, rows, lid, vr, ref_id: build_cards_rows(conn, rows, lid, cards_form_half_life_days=120.0, include_trailing=False, virtual_row=vr, virtual_referee_id=ref_id),
    },
    648: {
        "prefix": "brazil_648",
        "corners_builder": lambda conn, rows, lid, vr: build_corners_rows(conn, rows, lid, corners_form_half_life_days=20.0, include_trailing=False, virtual_row=vr),
        "cards_builder": lambda conn, rows, lid, vr, ref_id: build_cards_rows_with_saves(conn, rows, lid, virtual_row=vr, virtual_referee_id=ref_id),
    },
    72: {
        "prefix": "eredivisie_72",
        "corners_builder": lambda conn, rows, lid, vr: build_corners_rows(conn, rows, lid, corners_form_half_life_days=120.0, include_trailing=False, virtual_row=vr),
        "cards_builder": lambda conn, rows, lid, vr, ref_id: build_cards_rows(conn, rows, lid, cards_form_half_life_days=45.0, include_trailing=False, virtual_row=vr, virtual_referee_id=ref_id),
    },
    301: {
        "prefix": "ligue1_301",
        "corners_builder": lambda conn, rows, lid, vr: build_corners_rows_with_passes(conn, rows, lid, virtual_row=vr),
        "cards_builder": lambda conn, rows, lid, vr, ref_id: build_cards_rows(conn, rows, lid, virtual_row=vr, virtual_referee_id=ref_id),
    },
    462: {
        "prefix": "portugal_462",
        "corners_builder": lambda conn, rows, lid, vr: build_corners_rows(conn, rows, lid, corners_form_half_life_days=120.0, include_trailing=False, virtual_row=vr),
        "cards_builder": lambda conn, rows, lid, vr, ref_id: build_cards_rows_with_xi(conn, rows, lid, virtual_row=vr, virtual_referee_id=ref_id),
    },
    968: {
        "prefix": "j1league_968",
        "corners_builder": lambda conn, rows, lid, vr: build_corners_rows_with_passes(conn, rows, lid, virtual_row=vr, corners_form_half_life_days=20.0),
        "cards_builder": lambda conn, rows, lid, vr, ref_id: build_cards_rows(conn, rows, lid, cards_form_half_life_days=90.0, include_trailing=False, virtual_row=vr, virtual_referee_id=ref_id),
    },
    743: {
        "prefix": "ligamx_743",
        "corners_builder": lambda conn, rows, lid, vr: build_corners_rows(conn, rows, lid, corners_form_half_life_days=45.0, virtual_row=vr),
        "cards_builder": lambda conn, rows, lid, vr, ref_id: build_cards_rows(conn, rows, lid, cards_form_half_life_days=20.0, include_trailing=False, virtual_row=vr, virtual_referee_id=ref_id),
    },
    9: {
        "prefix": "championship_9",
        "corners_builder": lambda conn, rows, lid, vr: build_corners_rows(conn, rows, lid, corners_form_half_life_days=120.0, include_trailing=False, virtual_row=vr),
        "cards_builder": lambda conn, rows, lid, vr, ref_id: build_cards_rows_with_xi_championship(conn, rows, lid, cards_form_half_life_days=20.0, virtual_row=vr, virtual_referee_id=ref_id),
    },
    779: {
        "prefix": "mls_779",
        "corners_builder": lambda conn, rows, lid, vr: build_corners_rows(conn, rows, lid, corners_form_half_life_days=45.0, include_trailing=False, virtual_row=vr),
        "cards_builder": lambda conn, rows, lid, vr, ref_id: build_cards_rows(conn, rows, lid, cards_form_half_life_days=30.0, include_trailing=False, virtual_row=vr, virtual_referee_id=ref_id),
    },
    567: {
        "prefix": "la_liga2_567",
        "corners_builder": lambda conn, rows, lid, vr: build_corners_rows_with_sot(conn, rows, lid, virtual_row=vr),
        "cards_builder": lambda conn, rows, lid, vr, ref_id: build_cards_rows_with_blocked(conn, rows, lid, virtual_row=vr, virtual_referee_id=ref_id),
    },
    # 600 (Super Lig / Turquia): DESACTIVADA temporalmente 2026-10-26 -- la
    # API de SportMonks dejo de dar acceso a esta liga con la suscripcion
    # actual ("No result(s) found ... you don't have access to it via your
    # current subscription"), confirmado consultando football/leagues/600
    # directamente. Sin fixtures nuevos desde 2026-09-05. Reactivar
    # descomentando este bloque en cuanto se resuelva el acceso (plan o
    # add-on de SportMonks) -- no se perdio ningun dato ni config, solo se
    # saco del registro para que el resto del pipeline no la toque.
    # 600: {
    #     "prefix": "super_lig_600",
    #     "corners_builder": lambda conn, rows, lid, vr: build_corners_rows(conn, rows, lid, corners_form_half_life_days=120.0, include_trailing=False, virtual_row=vr),
    #     "cards_builder": lambda conn, rows, lid, vr, ref_id: build_cards_rows(conn, rows, lid, cards_form_half_life_days=45.0, include_trailing=False, virtual_row=vr, virtual_referee_id=ref_id),
    # },
    672: {
        "prefix": "betplay_672",
        "corners_builder": lambda conn, rows, lid, vr: build_betplay_corners_rows_with_sot(conn, rows, lid, virtual_row=vr),
        "cards_builder": lambda conn, rows, lid, vr, ref_id: build_cards_rows(conn, rows, lid, cards_form_half_life_days=120.0, include_trailing=False, virtual_row=vr, virtual_referee_id=ref_id),
    },
    989: {
        "prefix": "china_superleague_989",
        "corners_builder": lambda conn, rows, lid, vr: build_china_corners_rows(conn, rows, lid, virtual_row=vr),
        "cards_builder": lambda conn, rows, lid, vr, ref_id: build_china_cards_rows(conn, rows, lid, virtual_row=vr, virtual_referee_id=ref_id),
    },
    208: {
        "prefix": "belgium_208",
        "corners_builder": lambda conn, rows, lid, vr: build_corners_rows(conn, rows, lid, corners_form_half_life_days=60.0, include_trailing=False, virtual_row=vr),
        "cards_builder": lambda conn, rows, lid, vr, ref_id: build_belgium_cards_rows_with_saves(conn, rows, lid, virtual_row=vr, virtual_referee_id=ref_id),
    },
    770: {
        "prefix": "uruguay_770",
        "corners_builder": lambda conn, rows, lid, vr: build_corners_rows(conn, rows, lid, corners_form_half_life_days=120.0, include_trailing=False, virtual_row=vr),
        "cards_builder": lambda conn, rows, lid, vr, ref_id: build_uruguay_cards_rows_with_off_target(conn, rows, lid, virtual_row=vr, virtual_referee_id=ref_id),
    },
    444: {
        "prefix": "eliteserien_444",
        "corners_builder": lambda conn, rows, lid, vr: build_corners_rows(conn, rows, lid, corners_form_half_life_days=180.0, include_trailing=False, virtual_row=vr),
        "cards_builder": lambda conn, rows, lid, vr, ref_id: build_cards_rows(conn, rows, lid, cards_form_half_life_days=180.0, include_trailing=False, virtual_row=vr, virtual_referee_id=ref_id),
    },
    1034: {
        "prefix": "kleague1_1034",
        "corners_builder": lambda conn, rows, lid, vr: build_corners_rows(conn, rows, lid, corners_form_half_life_days=90.0, include_trailing=False, virtual_row=vr),
        "cards_builder": lambda conn, rows, lid, vr, ref_id: build_kleague1_cards_rows_with_blocked(conn, rows, lid, virtual_row=vr, virtual_referee_id=ref_id),
    },
    271: {
        "prefix": "denmark_271",
        "corners_builder": lambda conn, rows, lid, vr: build_corners_rows(conn, rows, lid, corners_form_half_life_days=120.0, include_trailing=False, virtual_row=vr),
        "cards_builder": lambda conn, rows, lid, vr, ref_id: build_denmark_cards_rows_with_offsides(conn, rows, lid, virtual_row=vr, virtual_referee_id=ref_id),
    },
    944: {
        "prefix": "saudi_944",
        "corners_builder": lambda conn, rows, lid, vr: build_saudi_corners_rows_with_possession(conn, rows, lid, virtual_row=vr),
        "cards_builder": lambda conn, rows, lid, vr, ref_id: build_cards_rows(conn, rows, lid, cards_form_half_life_days=30.0, include_trailing=False, virtual_row=vr, virtual_referee_id=ref_id),
    },
    292: {
        "prefix": "finland_292",
        "corners_builder": lambda conn, rows, lid, vr: build_corners_rows(conn, rows, lid, corners_form_half_life_days=180.0, include_trailing=False, virtual_row=vr),
        "cards_builder": lambda conn, rows, lid, vr, ref_id: build_belgium_cards_rows_with_saves(conn, rows, lid, cards_form_half_life_days=60.0, virtual_row=vr, virtual_referee_id=ref_id),
    },
    663: {
        "prefix": "chile_663",
        "corners_builder": lambda conn, rows, lid, vr: build_corners_rows(conn, rows, lid, corners_form_half_life_days=180.0, include_trailing=False, virtual_row=vr),
        "cards_builder": lambda conn, rows, lid, vr, ref_id: build_cards_rows(conn, rows, lid, cards_form_half_life_days=60.0, include_trailing=False, virtual_row=vr, virtual_referee_id=ref_id),
    },
    651: {
        "prefix": "serieb_651",
        "corners_builder": lambda conn, rows, lid, vr: build_corners_rows(conn, rows, lid, corners_form_half_life_days=90.0, include_trailing=False, virtual_row=vr),
        "cards_builder": lambda conn, rows, lid, vr, ref_id: build_belgium_cards_rows_with_saves(conn, rows, lid, cards_form_half_life_days=180.0, virtual_row=vr, virtual_referee_id=ref_id),
    },
    764: {
        "prefix": "peru_764",
        "corners_builder": lambda conn, rows, lid, vr: build_corners_rows_with_xi_peru(conn, rows, lid, virtual_row=vr),
        "cards_builder": lambda conn, rows, lid, vr, ref_id: build_cards_rows(conn, rows, lid, cards_form_half_life_days=60.0, include_trailing=True, virtual_row=vr, virtual_referee_id=ref_id),
    },
    573: {
        "prefix": "sweden_573",
        "corners_builder": lambda conn, rows, lid, vr: build_corners_rows(conn, rows, lid, corners_form_half_life_days=120.0, include_trailing=False, virtual_row=vr),
        "cards_builder": lambda conn, rows, lid, vr, ref_id: build_sweden_cards_rows_with_xi(conn, rows, lid, virtual_row=vr, virtual_referee_id=ref_id),
    },
    345: {
        "prefix": "iceland_345",
        "corners_builder": lambda conn, rows, lid, vr: build_corners_rows(conn, rows, lid, corners_form_half_life_days=180.0, include_trailing=False, virtual_row=vr),
        "cards_builder": lambda conn, rows, lid, vr, ref_id: build_belgium_cards_rows_with_saves(conn, rows, lid, cards_form_half_life_days=180.0, virtual_row=vr, virtual_referee_id=ref_id),
    },
}

# Fuera de LEAGUE_REGISTRY (sin modelos por liga ni picks) pero con calendario y
# resultados al dia en la base: scripts/predict_european_competition.py entrena
# con ellos, y sin sincronizar deja de ver la temporada en curso sin dar error.
SYNC_ONLY_LEAGUE_IDS = (2, 5, 2286)  # Champions, Europa y Conference League
SYNCED_LEAGUE_IDS = (*LEAGUE_REGISTRY, *SYNC_ONLY_LEAGUE_IDS)


def load_manifest(league_id: int) -> dict:
    prefix = LEAGUE_REGISTRY[league_id]["prefix"]
    return json.loads((ARTIFACTS_DIR / f"{prefix}_manifest.json").read_text(encoding="utf-8"))


def _score_matrix_with_tau(lam_home: float, lam_away: float, rho: float, max_goals: int = 10):
    matrix = build_score_matrix(lam_home, lam_away, max_goals)
    adjusted = [row[:] for row in matrix]
    for i in range(min(2, max_goals + 1)):
        for j in range(min(2, max_goals + 1)):
            adjusted[i][j] = matrix[i][j] * tau(i, j, lam_home, lam_away, rho)
    return adjusted


def _build_residual_features_for_virtual(conn, target_rows, league_id, home_team_id, away_team_id, virtual, referee_id=None):
    """Features del residual de goles (solo Bundesliga por ahora) para la
    fila virtual, reusando los mismos engines que scripts/train_bundesliga_production.py."""
    rows = target_rows + [virtual]
    elo_by_fixture = {f.fixture_id: (f.home_elo_prior, f.away_elo_prior) for f in build_elo_features(rows, EloConfig())}
    ctx_rows = [
        ContextMatchRow(
            fixture_id=r.fixture_id, league_id=r.league_id, season_id=r.season_id,
            starting_at=r.starting_at, home_team_id=r.home_team_id, away_team_id=r.away_team_id,
            home_goals=r.home_goals, away_goals=r.away_goals, is_cup_competition=False,
        )
        for r in rows
    ]
    ctx_by_key = {(f.fixture_id, f.team_id): f for f in build_context_features(ctx_rows)}
    h2h_rows = [
        H2HMatchRow(fixture_id=r.fixture_id, league_id=r.league_id, starting_at=r.starting_at,
                     home_team_id=r.home_team_id, away_team_id=r.away_team_id,
                     home_goals=r.home_goals, away_goals=r.away_goals)
        for r in rows
    ]
    h2h_by_key = {(f.fixture_id, f.team_id): f for f in build_h2h_features(h2h_rows, H2HConfig())}
    goals_form = build_form_features(
        goals_target_to_stat_rows(rows), elo_by_fixture,
        FormConfig(season_reset_retain_fraction=0.5, absolute_cold_start_prior=GOALS_FORM_PRIOR),
    )
    goals_by_key = {(f.fixture_id, f.team_id): f for f in goals_form}
    cards_target_league = [r for r in build_cards_target(conn) if r.league_id == league_id]
    from features.cards_target import CardsTargetRow

    cards_target_league = cards_target_league + [
        CardsTargetRow(
            fixture_id=virtual.fixture_id, league_id=virtual.league_id, starting_at=virtual.starting_at,
            referee_canonical_id=referee_id, cards_total=0, source="events", target_uncertain=False,
            home_team_id=virtual.home_team_id, away_team_id=virtual.away_team_id, home_cards=0, away_cards=0,
        )
    ]
    referee_by_fixture = {
        f.fixture_id: f
        for f in build_referee_card_rate_features(cards_target_league, RefereeFeatureConfig(strategy=RefereeWindowStrategy.FULL_HISTORY_SHRINKAGE, min_sample=15.0))
    }
    sot_rows = [r for r in build_shots_off_target_stat_rows(conn) if r.league_id == league_id]
    sot_form = build_form_features(sot_rows, elo_by_fixture, FormConfig(season_reset_retain_fraction=0.7, absolute_cold_start_prior=4.3))
    sot_by_key = {(f.fixture_id, f.team_id): f for f in sot_form}

    def _feats(team_id, opp_id, is_home):
        own_ctx = ctx_by_key.get((-1, team_id))
        own_elo, away_elo = elo_by_fixture.get(-1, (1500.0, 1500.0))
        own_elo_val = own_elo if is_home else away_elo
        opp_elo_val = away_elo if is_home else own_elo
        ref = referee_by_fixture.get(-1)
        h2h = h2h_by_key.get((-1, team_id))
        own_g = goals_by_key.get((-1, team_id))
        opp_g = goals_by_key.get((-1, opp_id))
        sot = sot_by_key.get((-1, team_id))
        sot_rolling5 = sot.value_for_rolling.get(5) if sot else None
        return (
            own_elo_val - opp_elo_val, opp_elo_val,
            float(own_ctx.rest_days) if own_ctx and own_ctx.rest_days is not None else 7.0,
            float(own_ctx.matches_last_14_days) if own_ctx else 0.0,
            float(own_ctx.league_position_before) if own_ctx else 10.0,
            1.0 if (own_ctx and own_ctx.is_first_match_of_season) else 0.0,
            ref.referee_card_rate if ref else 4.7, ref.referee_effective_sample if ref else 0.0,
            h2h.h2h_goals_for_rate if h2h else 1.3, h2h.h2h_effective_sample if h2h else 0.0,
            1.0 if is_home else 0.0,
            sot.value_for_rate if sot else 5.6, sot.value_against_rate if sot else 5.6,
            sot_rolling5 if sot_rolling5 is not None else (sot.value_for_rate if sot else 5.6),
            own_g.value_for_rate if own_g else GOALS_FORM_PRIOR, own_g.value_against_rate if own_g else GOALS_FORM_PRIOR,
            opp_g.value_for_rate if opp_g else GOALS_FORM_PRIOR, opp_g.value_against_rate if opp_g else GOALS_FORM_PRIOR,
        )

    return _feats(home_team_id, away_team_id, True), _feats(away_team_id, home_team_id, False)


def predict_match(
    league_id: int, home_team_id: int, away_team_id: int,
    match_date: datetime | None = None, referee_id: int | None = None,
) -> dict:
    """``referee_id``: si se conoce el arbitro asignado, su tasa de
    tarjetas real se usa en el modelo de tarjetas (y en el residual de
    goles de Bundesliga, que tambien consume arbitro). Si es None, cae al
    prior neutral de liga -- razonable para un partido todavia sin
    arbitro confirmado. Se espera el referee_id "crudo" tal como aparece
    en fixtures.referee_id -- la funcion lo resuelve a su
    canonical_referee_id internamente (ver tabla referees; ~111 arbitros
    tienen un id canonico distinto del id crudo por duplicados en la
    fuente de datos). Pasar el id crudo sin resolver hace que la tasa de
    tarjetas caiga silenciosamente al prior neutral, sin error -- se
    detecto este caso en la verificacion de Superliga Dinamarca."""
    if league_id not in LEAGUE_REGISTRY:
        raise ValueError(f"Liga {league_id} no tiene modelos entrenados en este sistema. Disponibles: {sorted(LEAGUE_REGISTRY)}")

    manifest = load_manifest(league_id)
    reg = LEAGUE_REGISTRY[league_id]
    conn = duckdb.connect(str(DB_PATH), read_only=True)

    if referee_id is not None:
        # fetchall, no fetchone: fetchone deja el resultado abierto en la
        # conexion y el siguiente .df() de load_clean_fixtures falla con
        # ResourceInUseException.
        rows = conn.execute(
            "SELECT COALESCE(canonical_referee_id, referee_id) FROM referees WHERE referee_id = ?", [referee_id]
        ).fetchall()
        canonical = rows[0] if rows else None
        if canonical is not None:
            referee_id = canonical[0]

    dw = manifest["data_window"]
    # as_of=match_date: en prediccion EN VIVO (match_date explicito, el caso
    # real de produccion via generate_full_predictions.py) conserva los
    # partidos ya jugados de la temporada en curso -- sin esto, en ligas de
    # temporada calendario (K League, J1, MLS, etc.) el EWMA por equipo de
    # team_poisson se queda sin datos recientes a mitad de temporada y
    # colapsa al promedio de liga para todos los partidos del dia (ver
    # investigacion de probabilidades 1X2 duplicadas). Si match_date es None
    # (uso exploratorio sin partido real) se mantiene el comportamiento
    # original de solo-temporadas-completas.
    df = load_clean_fixtures(
        conn, league_id=league_id, min_season=dw["min_season"],
        exclude_seasons=dw["excluded_seasons"], as_of=match_date,
    )
    target_rows = to_target_rows(df)
    if match_date is None:
        match_date = max(r.starting_at for r in target_rows) + timedelta(days=1)

    virtual = GoalsTargetRow(
        fixture_id=-1, league_id=league_id, starting_at=match_date,
        home_team_id=home_team_id, away_team_id=away_team_id,
        home_goals=0, away_goals=0, season_id=None,
    )

    result: dict = {"league_id": league_id, "home_team_id": home_team_id, "away_team_id": away_team_id, "match_date": match_date.isoformat()}

    # ---- GOLES ----
    goals_cfg = manifest["markets"]["goals"]

    if goals_cfg["model"] == "team_poisson":
        # Caso especial (J1 League): el baseline simple le gana a Dixon-Coles
        # limpio en esta liga -- no hay parametros por equipo que persistir,
        # se reproduce el historial completo (mismo costo que Dixon-Coles,
        # que tambien reconstruye su ajuste al servir).
        tp_config = TeamMeanPoissonConfig(**goals_cfg["config"])
        tp_model = TeamMeanPoisson(tp_config)
        for row in sorted(target_rows, key=lambda r: (r.starting_at, r.fixture_id)):
            tp_model.update(row)
        pred = tp_model.predict(home_team_id, away_team_id, league_id, match_date)
        lines = pred.lines
        result["goals"] = {
            "lambda_home": pred.lambda_home, "lambda_away": pred.lambda_away,
            "p_home_win": lines.p_home_win, "p_draw": lines.p_draw, "p_away_win": lines.p_away,
            "p_btts": lines.p_btts, "total_over": lines.total_over,
        }
    else:
        dc_json = json.loads((ARTIFACTS_DIR / goals_cfg["artifact"]).read_text(encoding="utf-8"))[str(league_id)]
        dc_params = DixonColesParams(
            league_id=league_id,
            attack={int(t): v for t, v in dc_json["attack"].items()},
            defense={int(t): v for t, v in dc_json["defense"].items()},
            rho=dc_json["rho"], home_advantage=dc_json["home_advantage"],
        )
        dc_config = DixonColesConfig(xi=dc_json["xi"], home_advantage=dc_json["home_advantage"])
        dc_model = DixonColesModel(dc_config)
        dc_model._params = {league_id: dc_params}
        pred = dc_model.predict(home_team_id, away_team_id, league_id)

        if "residual_artifact" in goals_cfg:
            residual_booster = lgb.Booster(model_file=str(ARTIFACTS_DIR / goals_cfg["residual_artifact"]))
            home_feats, away_feats = _build_residual_features_for_virtual(conn, target_rows, league_id, home_team_id, away_team_id, virtual, referee_id=referee_id)
            corrected_home = float(pred.lambda_home * __import__("math").exp(residual_booster.predict([list(home_feats)], raw_score=True)[0]))
            corrected_away = float(pred.lambda_away * __import__("math").exp(residual_booster.predict([list(away_feats)], raw_score=True)[0]))
            matrix = _score_matrix_with_tau(corrected_home, corrected_away, dc_params.rho)
            pred = GoalPrediction(lambda_home=corrected_home, lambda_away=corrected_away, score_matrix=matrix, rho=dc_params.rho)

        lines = pred.lines
        result["goals"] = {
            "lambda_home": pred.lambda_home, "lambda_away": pred.lambda_away,
            "p_home_win": lines.p_home_win, "p_draw": lines.p_draw, "p_away_win": lines.p_away,
            "p_btts": lines.p_btts, "total_over": lines.total_over,
        }

    # ---- CORNERS ----

    # ---- CORNERS ----
    corners_rows = reg["corners_builder"](conn, target_rows + [virtual], league_id, virtual)
    home_corners_feat = next(r.features for r in corners_rows if r.fixture_id == -1 and r.team_id == home_team_id)
    away_corners_feat = next(r.features for r in corners_rows if r.fixture_id == -1 and r.team_id == away_team_id)
    corners_cfg = manifest["markets"]["corners"]
    corners_meta = json.loads((ARTIFACTS_DIR / corners_cfg["meta"]).read_text(encoding="utf-8"))
    corners_booster = lgb.Booster(model_file=str(ARTIFACTS_DIR / corners_cfg["artifact"]))
    mu_home = max(1e-6, float(corners_booster.predict([list(home_corners_feat)])[0]))
    mu_away = max(1e-6, float(corners_booster.predict([list(away_corners_feat)])[0]))
    alpha = corners_meta["alpha"]
    corners_matrix = build_count_matrix(mu_home, alpha, mu_away, alpha)
    corners_lines = derive_count_lines_from_matrix(corners_matrix, CORNERS_TOTAL_LINES, CORNERS_SIDE_LINES)
    result["corners"] = {"mu_home": mu_home, "mu_away": mu_away, "total_over": corners_lines.total_over}

    # ---- TARJETAS ----
    cards_rows = reg["cards_builder"](conn, target_rows + [virtual], league_id, virtual, referee_id)
    home_cards_feat = next(r.features for r in cards_rows if r.fixture_id == -1 and r.team_id == home_team_id)
    away_cards_feat = next(r.features for r in cards_rows if r.fixture_id == -1 and r.team_id == away_team_id)
    cards_cfg = manifest["markets"]["cards"]
    cards_meta = json.loads((ARTIFACTS_DIR / cards_cfg["meta"]).read_text(encoding="utf-8"))
    cards_booster = lgb.Booster(model_file=str(ARTIFACTS_DIR / cards_cfg["artifact"]))
    mu_home_c = max(1e-6, float(cards_booster.predict([list(home_cards_feat)])[0]))
    mu_away_c = max(1e-6, float(cards_booster.predict([list(away_cards_feat)])[0]))
    alpha_c = cards_meta["alpha"]
    cards_matrix = build_count_matrix(mu_home_c, alpha_c, mu_away_c, alpha_c)
    cards_lines = derive_count_lines_from_matrix(cards_matrix, CARDS_TOTAL_LINES, CARDS_SIDE_LINES)
    result["cards"] = {"mu_home": mu_home_c, "mu_away": mu_away_c, "total_over": cards_lines.total_over}

    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--league-id", type=int, required=True)
    parser.add_argument("--home-team-id", type=int, required=True)
    parser.add_argument("--away-team-id", type=int, required=True)
    parser.add_argument("--referee-id", type=int, default=None, help="Si se conoce el arbitro asignado al partido")
    args = parser.parse_args()

    result = predict_match(args.league_id, args.home_team_id, args.away_team_id, referee_id=args.referee_id)
    print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    main()
