"""Fase 6 -- ajusta los modelos FINALES (goles: Dixon-Coles + residual;
corners y tarjetas: LightGBM-NB) sobre el historico disponible y persiste
los artefactos en `artifacts/` para que `scripts/predict.py` los cargue sin
reentrenar. Goles/córners usan las 7 ligas v1; tarjetas usa el pool de 32
ligas y cortes anuales por liga de `scripts/league_config.py`, sin ampliar
el universo servido.

Diferencia clave con Fase 4/5 (walk-forward): alli se entrenaba hasta T y
se predecia el bloque siguiente para MEDIR el modelo de forma honesta. Aca
no hay "bloque siguiente" que proteger -- este es el ajuste de PRODUCCION,
que usa toda la historia porque no hay futuro que reservar. Las metricas
de Fase 4/5 (reports/18, 19, 20, 21) siguen siendo la evidencia de que
esta configuracion generaliza; este script no vuelve a medirlo, solo lo
fija en disco con la MISMA configuracion ya validada (xi, home_advantage,
hiperparametros de LightGBM).

Artefactos escritos en `artifacts/`:
    dixon_coles_params.json      -- attack/defense/rho por liga
    residual_boost_model.txt     -- booster LightGBM (formato nativo)
    residual_boost_meta.json     -- feature_names del residual
    corners_model.txt            -- booster LightGBM de corners
    corners_meta.json            -- feature_names + alpha (dispersion) por liga
    corners_cl_model.txt/meta    -- booster experimental separado v1+CL; no habilita serving
    cards_model.txt              -- booster LightGBM de tarjetas
    cards_meta.json              -- feature_names + alpha por liga
    manifest.json                -- fecha de ajuste, rango de datos, ligas, version de config

Lee la base SOLO en modo read_only.

`--cards-only` ejecuta la preparación común y ajusta únicamente tarjetas;
no escribe los artefactos de goles, córners ni el manifest general.

Nota (bug encontrado y corregido en `reports/42`): los `.json` de este
directorio se escriben con `write_text(..., newline="\n")` explicito -- sin
eso, `Path.write_text` en Windows traduce cada `\n` a `os.linesep`
(`\r\n`), reescribiendo el archivo entero con CRLF en cada retrain aunque
el CONTENIDO no cambie (`.gitattributes` marca `artifacts/*.json -text`,
que evita que GIT normalice el line-ending al hacer checkout/commit, pero
no evita que Python lo corrompa al escribir). Los `.txt` (volcados nativos
de `Booster.save_model`) no tienen este problema -- LightGBM escribe en
modo binario.
"""

from __future__ import annotations

import json
import sys
import time
from collections import defaultdict as _dd
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import duckdb

from features.build_context_features import ContextMatchRow, build_context_features
from features.build_elo_features import build_elo_features
from features.build_form_features import FormConfig, build_form_features, goals_target_to_stat_rows
from features.build_lineup_features import XI_FEATURE_NAMES, build_xi_features, load_lineup_inputs
from features.build_h2h_features import H2HConfig, H2HMatchRow, build_h2h_features
from features.build_referee_features import build_referee_card_rate_features
from features.build_style_features import StyleInputRow, build_style_features
from features.cards_target import build_cards_target
from features.corners_target import build_corners_target
from features.elo import EloConfig
from features.goals_target import build_goals_target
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
from models.count_dispersion import estimate_alpha_method_of_moments
from models.count_model import CountFeatureRow, CountModel
from models.dixon_coles import DixonColesConfig, DixonColesModel, fit_dixon_coles
from models.residual_boost import ResidualBoostModel, ResidualFeatureRow

REPO_ROOT = Path(__file__).resolve().parents[1]
DB_PATH = REPO_ROOT / "data" / "football.duckdb"
ARTIFACTS_DIR = REPO_ROOT / "artifacts"

DC_CONFIG = DixonColesConfig(xi=0.0005, home_advantage=0.27)
from scripts.league_config import (
    CARDS_TRAIN_CUTOFF_YEAR_BY_LEAGUE,
    CARDS_TRAIN_LEAGUE_IDS,
    CL_LEAGUE_ID as _CL_LEAGUE_ID_CFG,
    CORNERS_MODEL_BY_LEAGUE,
    GOALS_RESIDUAL_TRAIN_CUTOFF_YEAR_BY_LEAGUE,
    GOALS_RESIDUAL_TRAIN_LEAGUE_IDS,
    SERVED_MARKETS_BY_LEAGUE,
    V1_LEAGUE_IDS,
)

# Champions League: modelo SEPARADO, con su propia config recalibrada
# (reports/22_fase_champions_league_goles.md) -- NO reusa DC_CONFIG de
# v1. reg_l2=0.2 (vs. 0.02 en v1) porque el 43.6% de los equipos de CL
# tienen <=6 partidos en toda la base (una sola fase de grupos), medido
# en el mismo reporte. Solo goles: corners/tarjetas quedan fuera por
# cobertura insuficiente (48.1%/39.2%, ver el mismo reporte).
CL_LEAGUE_ID = 2
CL_DC_CONFIG = DixonColesConfig(xi=0.0005, home_advantage=0.27, reg_l2=0.2)

# reaudit_xi_turnover_backtest.py: XI/turnover NO adoptados en corners --
# todas las variantes (+XI, +TURNOVER, +AMBAS) empeoraron log_loss pooled
# pese a mejorar ECE (el criterio exige mejorar ambas metricas).
CORNERS_FEATURE_NAMES = (
    "own_corners_for_rate", "own_corners_against_rate", "own_corners_rolling5",
    "opp_corners_against_rate", "opp_corners_for_rate", "own_shots_for_rate", "own_corners_per_shot",
    "own_elo", "opp_elo", "own_rest_days", "own_matches_last_14d", "own_league_position", "is_home",
)
CARDS_FEATURE_NAMES_BASE = (
    "own_cards_for_rate", "own_cards_against_rate", "own_cards_rolling5",
    "opp_cards_against_rate", "opp_cards_for_rate", "own_fouls_for_rate", "own_cards_per_foul",
    "referee_card_rate", "referee_effective_sample", "own_elo", "opp_elo",
    "own_rest_days", "own_matches_last_14d", "own_league_position", "is_home",
)
# Extension adoptada en reports/42 (backtest walk-forward, umbral log_loss
# Y ece sin empeorar la otra, sin regresion >1% en ninguna liga): trios de
# Shots Off Target/Saves/Offsides/Shots Blocked (features/new_stats.py) +
# flags de fixtures. Pooled: log_loss -0.55%, ece -7.46% vs. las 15 base.
# Corners NO adopta nada (los 4 enfoques empeoraron log_loss pooled) -- ver
# reports/42 para la tabla completa por variante y por liga.
CARDS_FEATURE_NAMES_NEW_STATS = (
    "own_sot_for_rate", "own_sot_against_rate", "own_sot_rolling5",
    "own_saves_for_rate", "own_saves_against_rate", "own_saves_rolling5",
    "own_offsides_for_rate", "own_offsides_against_rate", "own_offsides_rolling5",
    "own_shots_blocked_for_rate", "own_shots_blocked_against_rate", "own_shots_blocked_rolling5",
    "neutral_venue", "is_second_leg",
)
# reaudit_xi_turnover_backtest.py: XI_FEATURE_NAMES sola adoptada (mejor
# log_loss Y ece que +TURNOVER o +AMBAS, sin regresion >1% en ninguna
# liga). TURNOVER_FEATURE_NAMES NO se agrega: combinarla con XI diluye la
# mejora de log_loss (0.505482 vs. 0.505307 de XI sola).
CARDS_FEATURE_NAMES = CARDS_FEATURE_NAMES_BASE + CARDS_FEATURE_NAMES_NEW_STATS + XI_FEATURE_NAMES
RESIDUAL_FEATURE_NAMES_BASE = (
    "elo_diff", "opp_elo",
    "rest_days", "matches_last_14d", "league_position", "is_first_match_of_season",
    "referee_card_rate", "referee_effective_sample",
    "h2h_goals_for_rate", "h2h_effective_sample",
    "is_home",
)
# Extension adoptada en reports/42: trio de Shots Off Target sobre el
# residual-boost GLOBAL de goles (nunca por liga, DC ya lo es por diseno --
# ver reports/39). Pooled: log_loss ~igual (-0.00%, ruido), ece -11.18%,
# sin regresion >1% en ninguna liga -- pasa el umbral por mejora de ece sin
# empeorar log_loss.
RESIDUAL_FEATURE_NAMES_NEW_STATS = ("own_sot_for_rate", "own_sot_against_rate", "own_sot_rolling5")
# Extension adoptada en reports/47 (variante P3): forma de goles por dias
# (EWMA half-life 60, `value_*_rate` de build_form_features) del propio
# equipo y del rival -- señal reciente que Dixon-Coles (xi=0.0005, half-life
# ~3.8 años) no tiene. Walk-forward: goles log_loss -0.303%, 1X2 -0.133%,
# ECE -22.5%, mejora en 7/7 ligas.
RESIDUAL_FEATURE_NAMES_FORM = (
    "own_goals_for_rate", "own_goals_against_rate",
    "opp_goals_for_rate", "opp_goals_against_rate",
)
# reaudit_xi_turnover_backtest.py: XI/turnover NO adoptados en el residual
# de goles -- +XI mejora log_loss apenas (-0.10%) pero empeora ECE en las
# 3 variantes probadas.
RESIDUAL_FEATURE_NAMES = RESIDUAL_FEATURE_NAMES_BASE + RESIDUAL_FEATURE_NAMES_NEW_STATS + RESIDUAL_FEATURE_NAMES_FORM
# Fallback cuando falta la forma de goles: prior medio de goles, el mismo
# `absolute_cold_start_prior` de la config -- NO 0.0 (un equipo sin
# historial no debe "votar" cero goles).
GOALS_FORM_PRIOR = 1.337


def main(*, cards_only: bool = False) -> None:
    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    conn = duckdb.connect(str(DB_PATH), read_only=True)
    conn.execute("PRAGMA disable_progress_bar")

    t0 = time.time()
    goals_target = build_goals_target(conn)
    v1_goals = [r for r in goals_target if r.league_id in V1_LEAGUE_IDS]

    elo_feats = build_elo_features(goals_target, EloConfig())
    elo_by_fixture = {f.fixture_id: (f.home_elo_prior, f.away_elo_prior) for f in elo_feats}

    # ---- forma de goles adoptada en reports/47 (residual de goles) ----
    if not cards_only:
        goals_form = build_form_features(
            goals_target_to_stat_rows(goals_target), elo_by_fixture,
            FormConfig(season_reset_retain_fraction=0.5, absolute_cold_start_prior=GOALS_FORM_PRIOR),
        )
        goals_by_key = {(f.fixture_id, f.team_id): f for f in goals_form}

    # reaudit_xi_turnover_backtest.py: solo XI_FEATURE_NAMES paso el umbral
    # de adopcion, y solo en tarjetas -- build_lineup_turnover_features NO
    # se llama aca (ninguna variante con turnover gano a XI sola).
    lineup_rows, lineup_quality_rows, lineup_fixture_rows = load_lineup_inputs(conn)
    xi_by_key = {(f.fixture_id, f.team_id): f for f in build_xi_features(lineup_rows, lineup_quality_rows, lineup_fixture_rows)}

    def _xi_features(fixture_id, team_id):
        xi = xi_by_key.get((fixture_id, team_id))
        return tuple(float(v) if v is not None else float("nan") for v in (
            xi.xi_continuity if xi else None, xi.xi_delta if xi else None,
            xi.xi_effective_sample if xi else None, xi.xi_n_valid if xi else None,
            xi.xi_attenuation if xi else None, xi.xi_usual_absent_weight if xi else None,
            xi.xi_new_starters_count if xi else None,
            float(xi.xi_available) if xi else 0.0,
        ))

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
    ctx_by_key = {(f.fixture_id, f.team_id): f for f in build_context_features(ctx_rows)}

    cards_target_all = build_cards_target(conn)
    referee_by_fixture = {
        f.fixture_id: f
        for f in build_referee_card_rate_features(
            cards_target_all, RefereeFeatureConfig(strategy=RefereeWindowStrategy.FULL_HISTORY_SHRINKAGE, min_sample=15.0)
        )
    }
    if not cards_only:
        h2h_rows = [
            H2HMatchRow(fixture_id=r.fixture_id, league_id=r.league_id, starting_at=r.starting_at,
                         home_team_id=r.home_team_id, away_team_id=r.away_team_id,
                         home_goals=r.home_goals, away_goals=r.away_goals)
            for r in goals_target
        ]
        h2h_by_key = {(f.fixture_id, f.team_id): f for f in build_h2h_features(h2h_rows, H2HConfig())}

    # ---- variables nuevas adoptadas en reports/42 (Shots Off Target para
    # goles-residual y tarjetas; Saves/Offsides/Shots Blocked + flags de
    # fixtures solo para tarjetas) -- ver features/new_stats.py ----
    sot_form = build_form_features(
        build_shots_off_target_stat_rows(conn), elo_by_fixture,
        FormConfig(season_reset_retain_fraction=0.7, absolute_cold_start_prior=5.6),
    )
    saves_form = build_form_features(
        build_saves_stat_rows(conn), elo_by_fixture,
        FormConfig(season_reset_retain_fraction=0.7, absolute_cold_start_prior=3.0),
    )
    offsides_form = build_form_features(
        build_offsides_stat_rows(conn), elo_by_fixture,
        FormConfig(season_reset_retain_fraction=0.7, absolute_cold_start_prior=1.9),
    )
    shots_blocked_form = build_form_features(
        build_shots_blocked_stat_rows(conn), elo_by_fixture,
        FormConfig(season_reset_retain_fraction=0.7, absolute_cold_start_prior=3.1),
    )
    sot_by_key = {(f.fixture_id, f.team_id): f for f in sot_form}
    saves_by_key = {(f.fixture_id, f.team_id): f for f in saves_form}
    offsides_by_key = {(f.fixture_id, f.team_id): f for f in offsides_form}
    shots_blocked_by_key = {(f.fixture_id, f.team_id): f for f in shots_blocked_form}
    venue_flags = {
        fid: (1.0 if neutral else 0.0, 1.0 if second_leg else 0.0)
        for fid, neutral, second_leg in conn.execute(
            "SELECT fixture_id, neutral_venue, is_second_leg FROM fixtures"
        ).fetchall()
    }

    def _new_stat_trio(by_key, fixture_id, team_id):
        f = by_key.get((fixture_id, team_id))
        if f is None:
            return (0.0, 0.0, 0.0)
        rolling5 = f.value_for_rolling.get(5)
        return (f.value_for_rate, f.value_against_rate, rolling5 if rolling5 is not None else f.value_for_rate)

    print(f"features Fase 3 ensambladas: {time.time()-t0:.1f}s", file=sys.stderr)

    # ---- tarjetas final ----
    cards_train_league_ids = set(CARDS_TRAIN_LEAGUE_IDS)
    cards_training_targets = [
        r for r in cards_target_all
        if r.league_id in cards_train_league_ids
        and r.starting_at.year >= CARDS_TRAIN_CUTOFF_YEAR_BY_LEAGUE[r.league_id]
    ]
    cards_form = build_form_features(
        build_cards_stat_rows(conn, cards_target_all), elo_by_fixture,
        FormConfig(season_reset_retain_fraction=0.9, absolute_cold_start_prior=2.27),
    )
    fouls_form = build_form_features(
        build_fouls_stat_rows(conn), elo_by_fixture,
        FormConfig(season_reset_retain_fraction=0.9, absolute_cold_start_prior=12.34),
    )
    cards_by_key = {(f.fixture_id, f.team_id): f for f in cards_form}
    fouls_by_key = {(f.fixture_id, f.team_id): f for f in fouls_form}
    style_cards_by_key = {
        (f.fixture_id, f.team_id): f
        for f in build_style_features(
            {}, {},
            {(f.fixture_id, f.team_id): StyleInputRow(f.fixture_id, f.team_id, f.league_id, f.value_for_rate, f.value_against_rate) for f in cards_form},
            {(f.fixture_id, f.team_id): StyleInputRow(f.fixture_id, f.team_id, f.league_id, f.value_for_rate, f.value_against_rate) for f in fouls_form},
        )
    }

    cards_rows = []
    for r in cards_training_targets:
        if r.home_cards is None or r.away_cards is None:
            continue
        ref = referee_by_fixture.get(r.fixture_id)
        ref_rate = ref.referee_card_rate if ref else 4.7
        ref_eff = ref.referee_effective_sample if ref else 0.0
        for team_id, opp_id, own_value, is_home in (
            (r.home_team_id, r.away_team_id, r.home_cards, True),
            (r.away_team_id, r.home_team_id, r.away_cards, False),
        ):
            own_c, opp_c = cards_by_key.get((r.fixture_id, team_id)), cards_by_key.get((r.fixture_id, opp_id))
            own_f = fouls_by_key.get((r.fixture_id, team_id))
            own_style = style_cards_by_key.get((r.fixture_id, team_id))
            own_ctx = ctx_by_key.get((r.fixture_id, team_id))
            if own_c is None or opp_c is None or own_f is None or own_ctx is None:
                continue
            own_elo, away_elo = elo_by_fixture.get(r.fixture_id, (1500.0, 1500.0))
            own_elo_val = own_elo if is_home else away_elo
            opp_elo_val = away_elo if is_home else own_elo
            features = (
                own_c.value_for_rate, own_c.value_against_rate,
                own_c.value_for_rolling.get(5) if own_c.value_for_rolling.get(5) is not None else own_c.value_for_rate,
                opp_c.value_against_rate, opp_c.value_for_rate, own_f.value_for_rate,
                own_style.cards_per_foul if (own_style and own_style.cards_per_foul is not None) else 0.0,
                ref_rate, ref_eff, own_elo_val, opp_elo_val,
                float(own_ctx.rest_days) if own_ctx.rest_days is not None else 7.0,
                float(own_ctx.matches_last_14_days), float(own_ctx.league_position_before),
                1.0 if is_home else 0.0,
            ) + (
                _new_stat_trio(sot_by_key, r.fixture_id, team_id)
                + _new_stat_trio(saves_by_key, r.fixture_id, team_id)
                + _new_stat_trio(offsides_by_key, r.fixture_id, team_id)
                + _new_stat_trio(shots_blocked_by_key, r.fixture_id, team_id)
                + venue_flags.get(r.fixture_id, (0.0, 0.0))
            ) + _xi_features(r.fixture_id, team_id)
            cards_rows.append(
                CountFeatureRow(fixture_id=r.fixture_id, league_id=r.league_id, starting_at=r.starting_at,
                                 team_id=team_id, is_home=is_home, value=own_value, features=features)
            )

    cards_model = CountModel(CARDS_FEATURE_NAMES)
    cards_model.fit(cards_rows)
    cards_mu = cards_model.predict_batch([r.features for r in cards_rows])
    mu_by_league_c, y_by_league_c = _dd(list), _dd(list)
    for r, mu in zip(cards_rows, cards_mu):
        mu_by_league_c[r.league_id].append(mu)
        y_by_league_c[r.league_id].append(float(r.value))
    alpha_by_league_cards = {str(lid): estimate_alpha_method_of_moments(y_by_league_c[lid], mu_by_league_c[lid]) for lid in mu_by_league_c}
    global_alpha_cards = estimate_alpha_method_of_moments([float(r.value) for r in cards_rows], cards_mu)

    cards_model.booster.save_model(str(ARTIFACTS_DIR / "cards_model.txt"))
    (ARTIFACTS_DIR / "cards_meta.json").write_text(
        json.dumps({
            "feature_names": list(CARDS_FEATURE_NAMES),
            "alpha_by_league": alpha_by_league_cards,
            "global_alpha": global_alpha_cards,
        }, indent=2), encoding="utf-8", newline="\n"
    )
    print(f"Tarjetas final ajustado sobre {len(cards_rows):,} filas y guardado.", file=sys.stderr)

    if cards_only:
        conn.close()
        return

    # ---- Dixon-Coles final, TODA la historia de cada liga v1 ----
    dc_params_by_league = {}
    for lid in V1_LEAGUE_IDS:
        params = fit_dixon_coles(v1_goals, lid, DC_CONFIG)
        dc_params_by_league[lid] = params
    dc_model = DixonColesModel(DC_CONFIG)
    dc_model._params = dc_params_by_league

    dc_params_json = {
        str(lid): {
            "attack": {str(t): v for t, v in p.attack.items()},
            "defense": {str(t): v for t, v in p.defense.items()},
            "rho": p.rho,
            "home_advantage": p.home_advantage,
        }
        for lid, p in dc_params_by_league.items()
    }
    (ARTIFACTS_DIR / "dixon_coles_params.json").write_text(json.dumps(dc_params_json, indent=2), encoding="utf-8", newline="\n")
    print("Dixon-Coles final ajustado y guardado.", file=sys.stderr)

    # ---- Dixon-Coles final, Champions League (config propia, ver reports/22) ----
    cl_params = fit_dixon_coles(goals_target, CL_LEAGUE_ID, CL_DC_CONFIG)
    cl_params_json = {
        str(CL_LEAGUE_ID): {
            "attack": {str(t): v for t, v in cl_params.attack.items()},
            "defense": {str(t): v for t, v in cl_params.defense.items()},
            "rho": cl_params.rho,
            "home_advantage": cl_params.home_advantage,
        }
    }
    (ARTIFACTS_DIR / "dixon_coles_params_cl.json").write_text(json.dumps(cl_params_json, indent=2), encoding="utf-8", newline="\n")
    print("Dixon-Coles Champions League final ajustado y guardado (sin residual -- ver reports/22).", file=sys.stderr)

    # ---- Dixon-Coles final, ligas de expansion aprobadas (reports/66) ----
    # Lee la decision de reports/66_expansion_decision.json en vez de
    # hardcodear que liga paso -- el gate es empirico, no se decide aca
    # (contrato con scripts/reaudit66_expansion_leagues_eval.py: espera
    # d["goals"]["serve"] por league_id; si ese script cambia de formato,
    # esto falla ruidoso con KeyError, a proposito, mismo estilo fail-fast
    # que el resto de este archivo).
    #
    # Usa DC_CONFIG generico (NO una grilla propia por liga, a diferencia
    # de CL arriba) a proposito: reports/60 encontro que calibrar
    # hiperparametros con pocas ventanas de seleccion es demasiado ruidoso
    # para ser confiable (una config "ganadora" en seleccion empeoro 25
    # puntos en holdout) -- 14 grillas separadas repetirian ese riesgo sin
    # evidencia de que la liga realmente lo necesita (a diferencia de CL,
    # donde la ventaja de localia medida -48.2% vs 45.1%- si justificaba
    # una grilla propia, ver reports/22).
    expansion_decision_path = REPO_ROOT / "reports" / "66_expansion_decision.json"
    expansion_decision = json.loads(expansion_decision_path.read_text(encoding="utf-8"))
    expansion_goals_approved = [
        int(lid) for lid, d in expansion_decision.items() if d["goals"]["serve"]
    ]
    expansion_dc_params = {
        lid: fit_dixon_coles(goals_target, lid, DC_CONFIG) for lid in expansion_goals_approved
    }
    expansion_dc_params_json = {
        str(lid): {
            "attack": {str(t): v for t, v in p.attack.items()},
            "defense": {str(t): v for t, v in p.defense.items()},
            "rho": p.rho,
            "home_advantage": p.home_advantage,
        }
        for lid, p in expansion_dc_params.items()
    }
    (ARTIFACTS_DIR / "dixon_coles_params_expansion.json").write_text(
        json.dumps(expansion_dc_params_json, indent=2), encoding="utf-8", newline="\n"
    )
    print(f"Dixon-Coles expansion: {len(expansion_goals_approved)} ligas aprobadas por reports/66.", file=sys.stderr)

    # ---- fits DC transitorios para el pool32 del residual (reports/51) --
    # NUNCA se persisten ni se sirven: solo alimentan base_lambda para las
    # filas de entrenamiento del residual-boost de las 25 ligas fuera de v1.
    # Los fits de v1 son identicos a dc_params_by_league (reports/51 lo
    # verifico: fit por liga no depende del resto del pool), se reusan tal
    # cual. Champions League usa DC_CONFIG generico aca (NO cl_params/
    # CL_DC_CONFIG) porque asi se midio en el backtest -- esta liga solo
    # aporta filas de entrenamiento, nunca se evalua a si misma en este pool.
    residual_pool_dc_params = dict(dc_params_by_league)
    for lid in GOALS_RESIDUAL_TRAIN_LEAGUE_IDS:
        if lid not in residual_pool_dc_params:
            residual_pool_dc_params[lid] = fit_dixon_coles(goals_target, lid, DC_CONFIG)
    residual_pool_dc_model = DixonColesModel(DC_CONFIG)
    residual_pool_dc_model._params = residual_pool_dc_params

    # ---- residual boost final: base_lambda = DC final sobre CADA fila de
    # entrenamiento (in-sample respecto de DC, es el ajuste de produccion,
    # no una medicion de desempeño -- eso ya esta en reports/20) ----
    def _residual_features(fixture_id, team_id, opp_id, is_home):
        own_ctx = ctx_by_key.get((fixture_id, team_id))
        if own_ctx is None:
            return None
        own_elo, away_elo = elo_by_fixture.get(fixture_id, (1500.0, 1500.0))
        own_elo_val = own_elo if is_home else away_elo
        opp_elo_val = away_elo if is_home else own_elo
        ref = referee_by_fixture.get(fixture_id)
        h2h = h2h_by_key.get((fixture_id, team_id))
        own_g = goals_by_key.get((fixture_id, team_id))
        opp_g = goals_by_key.get((fixture_id, opp_id))
        return (
            own_elo_val - opp_elo_val, opp_elo_val,
            float(own_ctx.rest_days) if own_ctx.rest_days is not None else 7.0,
            float(own_ctx.matches_last_14_days), float(own_ctx.league_position_before),
            1.0 if own_ctx.is_first_match_of_season else 0.0,
            ref.referee_card_rate if ref else 4.7, ref.referee_effective_sample if ref else 0.0,
            h2h.h2h_goals_for_rate if h2h else 1.3, h2h.h2h_effective_sample if h2h else 0.0,
            1.0 if is_home else 0.0,
        ) + _new_stat_trio(sot_by_key, fixture_id, team_id) + (
            own_g.value_for_rate if own_g else GOALS_FORM_PRIOR,
            own_g.value_against_rate if own_g else GOALS_FORM_PRIOR,
            opp_g.value_for_rate if opp_g else GOALS_FORM_PRIOR,
            opp_g.value_against_rate if opp_g else GOALS_FORM_PRIOR,
        )

    # reports/51: pool32 adoptado con excepcion documentada (PL/Bundesliga,
    # evidencia de artefacto de agregacion de ECE; BetPlay, magnitud chica).
    # Solo cambia que FILAS entrenan el residual -- Dixon-Coles de produccion
    # (dc_model/cl_params) y V1_LEAGUE_IDS servido quedan intactos.
    goals_residual_league_ids = set(GOALS_RESIDUAL_TRAIN_LEAGUE_IDS)
    residual_training_targets = [
        r for r in goals_target
        if r.league_id in goals_residual_league_ids
        and r.starting_at.year >= GOALS_RESIDUAL_TRAIN_CUTOFF_YEAR_BY_LEAGUE[r.league_id]
    ]

    residual_rows = []
    for r in residual_training_targets:
        pred = residual_pool_dc_model.predict(r.home_team_id, r.away_team_id, r.league_id)
        for team_id, opp_id, own_goals, is_home, base_lambda in (
            (r.home_team_id, r.away_team_id, r.home_goals, True, pred.lambda_home),
            (r.away_team_id, r.home_team_id, r.away_goals, False, pred.lambda_away),
        ):
            feats = _residual_features(r.fixture_id, team_id, opp_id, is_home)
            if feats is None:
                continue
            residual_rows.append(
                ResidualFeatureRow(
                    fixture_id=r.fixture_id, league_id=r.league_id, starting_at=r.starting_at,
                    team_id=team_id, is_home=is_home, value=own_goals, base_lambda=base_lambda, features=feats,
                )
            )
    residual_model = ResidualBoostModel(RESIDUAL_FEATURE_NAMES)
    residual_model.fit(residual_rows)
    residual_model.booster.save_model(str(ARTIFACTS_DIR / "residual_boost_model.txt"))
    (ARTIFACTS_DIR / "residual_boost_meta.json").write_text(
        json.dumps({"feature_names": list(RESIDUAL_FEATURE_NAMES)}, indent=2), encoding="utf-8", newline="\n"
    )
    print(f"Residual boost final ajustado sobre {len(residual_rows):,} filas y guardado.", file=sys.stderr)

    # ---- corners final ----
    corners_target = build_corners_target(conn)
    v1_corners = [r for r in corners_target if r.league_id in V1_LEAGUE_IDS]
    corners_form = build_form_features(
        build_corners_stat_rows(conn), elo_by_fixture,
        FormConfig(season_reset_retain_fraction=0.7, absolute_cold_start_prior=4.93),
    )
    shots_form = build_form_features(
        build_shots_stat_rows(conn), elo_by_fixture,
        FormConfig(season_reset_retain_fraction=0.7, absolute_cold_start_prior=11.0),
    )
    corners_by_key = {(f.fixture_id, f.team_id): f for f in corners_form}
    shots_by_key = {(f.fixture_id, f.team_id): f for f in shots_form}
    style_corners_by_key = {
        (f.fixture_id, f.team_id): f
        for f in build_style_features(
            {(f.fixture_id, f.team_id): StyleInputRow(f.fixture_id, f.team_id, f.league_id, f.value_for_rate, f.value_against_rate) for f in corners_form},
            {(f.fixture_id, f.team_id): StyleInputRow(f.fixture_id, f.team_id, f.league_id, f.value_for_rate, f.value_against_rate) for f in shots_form},
            {}, {},
        )
    }

    corners_rows = []
    for r in v1_corners:
        for team_id, opp_id, own_value, is_home in (
            (r.home_team_id, r.away_team_id, r.home_corners, True),
            (r.away_team_id, r.home_team_id, r.away_corners, False),
        ):
            own_c, opp_c = corners_by_key.get((r.fixture_id, team_id)), corners_by_key.get((r.fixture_id, opp_id))
            own_s = shots_by_key.get((r.fixture_id, team_id))
            own_style = style_corners_by_key.get((r.fixture_id, team_id))
            own_ctx = ctx_by_key.get((r.fixture_id, team_id))
            if own_c is None or opp_c is None or own_s is None or own_ctx is None:
                continue
            own_elo, away_elo = elo_by_fixture.get(r.fixture_id, (1500.0, 1500.0))
            own_elo_val = own_elo if is_home else away_elo
            opp_elo_val = away_elo if is_home else own_elo
            features = (
                own_c.value_for_rate, own_c.value_against_rate,
                own_c.value_for_rolling.get(5) if own_c.value_for_rolling.get(5) is not None else own_c.value_for_rate,
                opp_c.value_against_rate, opp_c.value_for_rate, own_s.value_for_rate,
                own_style.corners_per_shot if (own_style and own_style.corners_per_shot is not None) else 0.0,
                own_elo_val, opp_elo_val,
                float(own_ctx.rest_days) if own_ctx.rest_days is not None else 7.0,
                float(own_ctx.matches_last_14_days), float(own_ctx.league_position_before),
                1.0 if is_home else 0.0,
            )
            corners_rows.append(
                CountFeatureRow(fixture_id=r.fixture_id, league_id=r.league_id, starting_at=r.starting_at,
                                 team_id=team_id, is_home=is_home, value=own_value, features=features)
            )

    corners_model = CountModel(CORNERS_FEATURE_NAMES)
    corners_model.fit(corners_rows)
    corners_mu = corners_model.predict_batch([r.features for r in corners_rows])
    alpha_by_league_corners = {}
    mu_by_league, y_by_league = _dd(list), _dd(list)
    for r, mu in zip(corners_rows, corners_mu):
        mu_by_league[r.league_id].append(mu)
        y_by_league[r.league_id].append(float(r.value))
    for lid in mu_by_league:
        alpha_by_league_corners[str(lid)] = estimate_alpha_method_of_moments(y_by_league[lid], mu_by_league[lid])
    global_alpha_corners = estimate_alpha_method_of_moments([float(r.value) for r in corners_rows], corners_mu)

    corners_model.booster.save_model(str(ARTIFACTS_DIR / "corners_model.txt"))
    (ARTIFACTS_DIR / "corners_meta.json").write_text(
        json.dumps({
            "feature_names": list(CORNERS_FEATURE_NAMES),
            "alpha_by_league": alpha_by_league_corners,
            "global_alpha": global_alpha_corners,
        }, indent=2), encoding="utf-8", newline="\n"
    )
    print(f"Corners final ajustado sobre {len(corners_rows):,} filas y guardado.", file=sys.stderr)

    # ---- corners CL experimental: separate booster, never replaces v1 ----
    # Prepared for a future serving decision. CL contributes only from 2018,
    # the coverage-qualified period from reports/54. v1 rows and features are
    # exactly the same as the production corners booster.
    cl_corners_targets = [
        r for r in corners_target if r.league_id == CL_LEAGUE_ID and r.starting_at.year >= 2018
    ]
    corners_cl_rows = []
    for r in cl_corners_targets:
        for team_id, opp_id, own_value, is_home in (
            (r.home_team_id, r.away_team_id, r.home_corners, True),
            (r.away_team_id, r.home_team_id, r.away_corners, False),
        ):
            own_c, opp_c = corners_by_key.get((r.fixture_id, team_id)), corners_by_key.get((r.fixture_id, opp_id))
            own_s = shots_by_key.get((r.fixture_id, team_id))
            own_style = style_corners_by_key.get((r.fixture_id, team_id))
            own_ctx = ctx_by_key.get((r.fixture_id, team_id))
            if own_c is None or opp_c is None or own_s is None or own_ctx is None:
                continue
            own_elo, away_elo = elo_by_fixture.get(r.fixture_id, (1500.0, 1500.0))
            own_elo_val = own_elo if is_home else away_elo
            opp_elo_val = away_elo if is_home else own_elo
            features = (
                own_c.value_for_rate, own_c.value_against_rate,
                own_c.value_for_rolling.get(5) if own_c.value_for_rolling.get(5) is not None else own_c.value_for_rate,
                opp_c.value_against_rate, opp_c.value_for_rate, own_s.value_for_rate,
                own_style.corners_per_shot if (own_style and own_style.corners_per_shot is not None) else 0.0,
                own_elo_val, opp_elo_val,
                float(own_ctx.rest_days) if own_ctx.rest_days is not None else 7.0,
                float(own_ctx.matches_last_14_days), float(own_ctx.league_position_before),
                1.0 if is_home else 0.0,
            )
            corners_cl_rows.append(CountFeatureRow(
                fixture_id=r.fixture_id, league_id=r.league_id, starting_at=r.starting_at,
                team_id=team_id, is_home=is_home, value=own_value, features=features,
            ))
    corners_cl_training_rows = corners_rows + corners_cl_rows
    corners_cl_model = CountModel(CORNERS_FEATURE_NAMES)
    corners_cl_model.fit(corners_cl_training_rows)
    corners_cl_mu = corners_cl_model.predict_batch([r.features for r in corners_cl_training_rows])
    cl_mu_by_league, cl_y_by_league = _dd(list), _dd(list)
    for r, mu in zip(corners_cl_training_rows, corners_cl_mu):
        cl_mu_by_league[r.league_id].append(mu)
        cl_y_by_league[r.league_id].append(float(r.value))
    cl_alpha_by_league = {
        str(lid): estimate_alpha_method_of_moments(cl_y_by_league[lid], cl_mu_by_league[lid])
        for lid in cl_mu_by_league
    }
    cl_global_alpha = estimate_alpha_method_of_moments(
        [float(r.value) for r in corners_cl_training_rows], corners_cl_mu
    )
    corners_cl_model.booster.save_model(str(ARTIFACTS_DIR / "corners_cl_model.txt"))
    (ARTIFACTS_DIR / "corners_cl_meta.json").write_text(json.dumps({
        "feature_names": list(CORNERS_FEATURE_NAMES),
        "alpha_by_league": cl_alpha_by_league,
        "global_alpha": cl_global_alpha,
        "training_league_ids": [*V1_LEAGUE_IDS, CL_LEAGUE_ID],
        "cl_cutoff_year": 2018,
        "serving_enabled": (
            "corners" in SERVED_MARKETS_BY_LEAGUE.get(_CL_LEAGUE_ID_CFG, frozenset())
            and CORNERS_MODEL_BY_LEAGUE.get(_CL_LEAGUE_ID_CFG) == "champions_league"
        ),
        "source_report": "reports/54-55",
    }, indent=2), encoding="utf-8", newline="\n")
    _cl_serving_state = "activado" if (
        "corners" in SERVED_MARKETS_BY_LEAGUE.get(_CL_LEAGUE_ID_CFG, frozenset())
        and CORNERS_MODEL_BY_LEAGUE.get(_CL_LEAGUE_ID_CFG) == "champions_league"
    ) else "desactivado"
    print(
        f"Corners CL ajustado sobre {len(corners_cl_training_rows):,} filas "
        f"(v1={len(corners_rows):,}, CL={len(corners_cl_rows):,}); serving {_cl_serving_state}.",
        file=sys.stderr,
    )

    # ---- corners, ligas de expansion aprobadas (reports/66) ----
    # Cada liga aprobada entrena su PROPIO booster dedicado, nunca el
    # compartido de v1 (pooling 7->32 para corners ya se rechazo en
    # reports/49 por heterogeneidad de regimen). La estrategia (pooled con
    # v1, o standalone solo esa liga) es la que gano en el backtest de
    # reports/66 -- se lee de ahi, no se decide aca.
    expansion_corners_approved = {
        int(lid): d["corners"]["strategy"]
        for lid, d in expansion_decision.items() if d["corners"]["serve"]
    }

    def _build_corners_rows_for(target_rows):
        rows = []
        for r in target_rows:
            for team_id, opp_id, own_value, is_home in (
                (r.home_team_id, r.away_team_id, r.home_corners, True),
                (r.away_team_id, r.home_team_id, r.away_corners, False),
            ):
                own_c, opp_c = corners_by_key.get((r.fixture_id, team_id)), corners_by_key.get((r.fixture_id, opp_id))
                own_s = shots_by_key.get((r.fixture_id, team_id))
                own_style = style_corners_by_key.get((r.fixture_id, team_id))
                own_ctx = ctx_by_key.get((r.fixture_id, team_id))
                if own_c is None or opp_c is None or own_s is None or own_ctx is None:
                    continue
                own_elo, away_elo = elo_by_fixture.get(r.fixture_id, (1500.0, 1500.0))
                own_elo_val = own_elo if is_home else away_elo
                opp_elo_val = away_elo if is_home else own_elo
                features = (
                    own_c.value_for_rate, own_c.value_against_rate,
                    own_c.value_for_rolling.get(5) if own_c.value_for_rolling.get(5) is not None else own_c.value_for_rate,
                    opp_c.value_against_rate, opp_c.value_for_rate, own_s.value_for_rate,
                    own_style.corners_per_shot if (own_style and own_style.corners_per_shot is not None) else 0.0,
                    own_elo_val, opp_elo_val,
                    float(own_ctx.rest_days) if own_ctx.rest_days is not None else 7.0,
                    float(own_ctx.matches_last_14_days), float(own_ctx.league_position_before),
                    1.0 if is_home else 0.0,
                )
                rows.append(CountFeatureRow(fixture_id=r.fixture_id, league_id=r.league_id, starting_at=r.starting_at,
                                             team_id=team_id, is_home=is_home, value=own_value, features=features))
        return rows

    for league_id, strategy in sorted(expansion_corners_approved.items()):
        league_corners_targets = [r for r in corners_target if r.league_id == league_id]
        training_targets = (v1_corners + league_corners_targets) if strategy == "pooled" else league_corners_targets
        league_rows = _build_corners_rows_for(training_targets)
        league_model = CountModel(CORNERS_FEATURE_NAMES)
        league_model.fit(league_rows)
        league_mu = league_model.predict_batch([r.features for r in league_rows])
        league_alpha = estimate_alpha_method_of_moments([float(r.value) for r in league_rows], league_mu)
        league_model.booster.save_model(str(ARTIFACTS_DIR / f"corners_{league_id}_model.txt"))
        (ARTIFACTS_DIR / f"corners_{league_id}_meta.json").write_text(json.dumps({
            "feature_names": list(CORNERS_FEATURE_NAMES),
            "alpha_by_league": {str(league_id): league_alpha},
            "global_alpha": league_alpha,
            "strategy": strategy,
            "training_league_ids": [*V1_LEAGUE_IDS, league_id] if strategy == "pooled" else [league_id],
            "source_report": "reports/66",
        }, indent=2), encoding="utf-8", newline="\n")
        print(f"Corners liga={league_id}: ajustado ({strategy}), {len(league_rows):,} filas.", file=sys.stderr)

    conn.close()

    manifest = {
        "trained_at_utc": datetime.now(timezone.utc).isoformat(),
        "v1_league_ids": V1_LEAGUE_IDS,
        "dc_config": {"xi": DC_CONFIG.xi, "home_advantage": DC_CONFIG.home_advantage},
        "n_goals_rows": len(v1_goals),
        "n_corners_rows": len(corners_rows),
        "n_corners_cl_rows": len(corners_cl_training_rows),
        "n_cards_rows": len(cards_rows),
        "n_residual_rows": len(residual_rows),
        "cards_train_league_ids": CARDS_TRAIN_LEAGUE_IDS,
        "cards_train_cutoff_year_by_league": {
            str(lid): year for lid, year in CARDS_TRAIN_CUTOFF_YEAR_BY_LEAGUE.items()
        },
        "goals_residual_train_league_ids": GOALS_RESIDUAL_TRAIN_LEAGUE_IDS,
        "goals_residual_train_cutoff_year_by_league": {
            str(lid): year for lid, year in GOALS_RESIDUAL_TRAIN_CUTOFF_YEAR_BY_LEAGUE.items()
        },
        "cl_league_id": CL_LEAGUE_ID,
        "cl_dc_config": {"xi": CL_DC_CONFIG.xi, "home_advantage": CL_DC_CONFIG.home_advantage, "reg_l2": CL_DC_CONFIG.reg_l2},
        "cl_note": (
            "Serving permanece goles-only en Champions League por configuración por mercado "
            "(scripts/league_config.py), pendiente de decisión de producto. Dixon-Coles usa "
            "config propia, nunca la de v1. El residual pool32 ya incluye CL en entrenamiento, "
            "pero no se sirve en CL. El booster de corners CL se ajusta por separado con v1+CL "
            "(CL desde 2018), queda en artefacto propio y no reemplaza el booster v1; su serving "
            "permanece desactivado. Tarjetas ya incluye CL en pool32, sin habilitar serving."
        ),
        "note": (
            "Ajuste de PRODUCCION sobre toda la historia disponible -- no es una medicion de "
            "desempeño (esa esta en reports/18, 19, 20, 21, obtenida con walk-forward real). "
            "Misma configuracion ya validada alli (xi, home_advantage, hiperparametros LightGBM)."
        ),
        "reports42_note": (
            "reports/42: variables nuevas de reports/41 evaluadas con backtest walk-forward global "
            "(nunca por liga). Tarjetas adopta 14 features nuevas (Shots Off Target/Saves/Offsides/"
            "Shots Blocked + neutral_venue/is_second_leg): 15->29 features, log_loss -0.55%, ece "
            "-7.46% pooled. Residual de goles adopta trio de Shots Off Target: 11->14 features, "
            "log_loss ~igual, ece -11.18%. Corners NO adopta nada (los 4 enfoques empeoraron "
            "log_loss pooled)."
        ),
        "reports47_note": (
            "reports/47: residual de goles adopta P3 = 14 features actuales + forma de goles por dias "
            "(own/opp goals_for/against_rate, EWMA half-life 60, FormConfig retain 0.5, prior 1.337): "
            "14->18 features. Walk-forward: goles log_loss -0.303% (IC95 [-0.355%, -0.252%]), 1X2 "
            "-0.133% (IC95 [-0.171%, -0.092%]), ECE -22.5%, mejora en 7/7 ligas. ROI sigue negativo "
            "(sin cambios en la conclusion de mercado). Corners/tarjetas/Dixon-Coles sin cambios."
        ),
        "reports46_47_note": (
            "reports/46-47: correccion de integridad del target de tarjetas. Se eliminaron "
            "9,215 filas con etiqueta factualmente falsa -- fixtures sin un solo evento no-gol "
            "en el feed, registrados como '0 tarjetas verificadas' cuando lo que hay es "
            "ausencia de datos (pasaban events_reliable_for_fixture trivialmente: 0 goles "
            "observados == 0 goles reales). Target 182,726 -> 173,511 filas; media v1 3.95 -> "
            "4.105 (corrige un sesgo a la baja). Walk-forward: log_loss pooled 0.512958 -> "
            "0.502008, ECE 0.015660 -> 0.013354; log_loss mejora en las 7 ligas. ADOPTADO con "
            "excepcion documentada al criterio de regresion por liga (Bundesliga ECE +7.33%): "
            "es correccion de datos y no adopcion de feature, y Bundesliga solo cambio 18 de "
            "6,459 fixtures (0.28%) -- su ECE se movio por el reajuste del modelo pooled, no "
            "por su propio dato (Argentina, con cambio similar de 1.35%, se movio -65% en "
            "direccion opuesta: ruido de recalibracion). Ver reports/47 para el detalle. "
            "PENDIENTE: la zona muerta del gate (reports/45, 654 fixtures v1 / 2,914 globales "
            "descartados) queda sin arreglar -- el intento de reemplazar el gate por uno de "
            "amarillas fue peor y se revirtio."
        ),
        "reports50_note": (
            "reports/50 adopta pooling 7->32 SOLO para entrenar tarjetas; serving sigue limitado "
            "a v1. Pool32: 29 ligas domesticas + Champions/Europa/Conference, excluye 983 y 1328. "
            "Walk-forward sobre 18,130 fixtures comunes: log_loss pooled 0.495558->0.494680 "
            "(-0.18%), ECE 0.011318->0.009114 (-19.5%); log_loss mejora 7/7. Tres aparentes "
            "regresiones ECE por liga se documentan como excepcion especifica: Championship (9) "
            "tiene muestra evaluable artificialmente reducida por el hueco de cobertura 2024 "
            "(zona muerta reports/45; cobertura 2020-23 99.3-100%, 2024 50.1%, 2025-26 "
            "99.5-99.7%); Bundesliga (82) y Argentina (636) tienen diferencias ECE anuales de "
            "signo mixto cuya dispersion domina la media (82: media +1.8%, SD 31.8%; 636: "
            "media +13.7%, SD 47.4%). Esta excepcion aplica solo a este cambio con confound "
            "conocido/dispersión anual dominante; no relaja el criterio para futuras features. "
            "Ver reports/50."
        ),
        "reports54_55_note": (
            "reports/54-55: serving configurado por liga/mercado en scripts/league_config.py; "
            "Champions League permanece con goles solamente. Se prepara un booster separado de "
            "corners CL (fit v1+CL, CL desde 2018) en corners_cl_model.txt/meta, sin activarlo "
            "para serving. CORNERS_MODEL_BY_LEAGUE y SERVED_MARKETS_BY_LEAGUE deben cambiarse "
            "explícitamente para habilitarlo; el booster compartido v1 no se sustituye."
        ),
        "reports51_note": (
            "reports/51 adopta pooling 7->32 SOLO para entrenar el residual de goles; Dixon-Coles "
            "sigue ajustado por liga sin cambios, CL mantiene DC-only (sin residual servido, no "
            "evaluado todavia). Pool32 aporta mas filas de entrenamiento al residual (108,908 -> "
            "n_residual_rows, ver arriba); fits DC transitorios con DC_CONFIG generico para las 25 "
            "ligas fuera de v1 (nunca persistidos/servidos). Walk-forward sobre 44,713 fixtures v1 "
            "comunes: log_loss pooled 0.452685->0.452411 (-0.06%), ECE 0.005415->0.004040 (-25.4%); "
            "log_loss mejora 6/7 (unica regresion: BetPlay +0.13%, minima). Tres regresiones ECE por "
            "liga se documentan como excepcion especifica (tercera del proyecto): Premier League y "
            "Bundesliga muestran evidencia de artefacto de agregacion del binning fijo de ece() "
            "(Bundesliga incluso MEJORA en 14/18 anios, media anual -4.36%, mientras la ECE pooled "
            "empeora +21.23% -- direccion opuesta, imposible si el efecto fuera real y consistente); "
            "BetPlay es la mas debil de las tres (mayoria de anios empeora) pero de magnitud chica, "
            "consistente con la excepcion ya aceptada de tarjetas. Esta excepcion aplica solo a este "
            "cambio con esta evidencia; no relaja el criterio para futuras features. Ver reports/51."
        ),
        "reports43_note": (
            "reports/43: XI inicial (features/build_lineup_features.py, backfill de titularidad/"
            "minutos sobre lineups) evaluado con backtest walk-forward (8 ventanas, 7 ligas v1). "
            "Tarjetas adopta XI_FEATURE_NAMES (29->37 features): log_loss -0.0844% pooled, mejor "
            "que +turnover o +ambas combinadas. Corners y residual de goles NO adoptan XI (mejoran "
            "una metrica pero empeoran la otra). lineup_turnover_features.py y Total Crosses "
            "(features/tackles_stats.py::build_crosses_stat_rows) quedan implementados pero sin "
            "adoptar en ningun mercado (empeoran log_loss Y/o ece pooled). Director tecnico vía "
            "coach_tenures (ingest/coaches) DETENIDO por error sistematico confirmado en la fuente "
            "(SportMonks): ~18.7% de mandatos reconstruidos son blips de 1 partido con firma de "
            "asignacion imposible (ver reports/43), no se construyo la feature ni el backtest."
        ),
    }
    (ARTIFACTS_DIR / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8", newline="\n")
    print(f"Listo. Artefactos en {ARTIFACTS_DIR}", file=sys.stderr)


if __name__ == "__main__":
    if sys.argv[1:] not in ([], ["--cards-only"]):
        raise SystemExit("Uso: train_final_models.py [--cards-only]")
    main(cards_only=sys.argv[1:] == ["--cards-only"])
