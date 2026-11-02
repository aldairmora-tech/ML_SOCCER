"""Misma idea de "forma reciente" probada en La Liga (564, Rondas 5/6:
rolling10 crudo y momentum = rolling5 - tasa base), ahora en una liga mas
chica/menos popular: Veikkausliiga (Finlandia, 292). A pedido del usuario
("probemos en una liga mas chica, menos popular").

Contexto: 292 ya fue cerrada dos veces (cierre original + una
re-investigacion round-2 el 2026-10-27, ver picks_log/DIAGNOSTICO_
VEIKKAUSLIIGA_292.md) -- exhaustiva en half-life + 2 features prestadas +
busqueda de combos de lineas, pero NUNCA probo exponer una ventana rolling
explicita (10 partidos) ni el momentum (rolling5 - tasa) sobre las
features YA existentes en produccion (own_corners_rolling5 y
own_cards_rolling5 ya estan ahi, igual que en La Liga). Solo se prueba
Corners y Cards -- Goles en esta liga usa team_poisson (no Dixon-Coles),
que no tiene el mecanismo de "residual booster" usado en La Liga para
goles, y 1X2 esta deshabilitado globalmente en produccion de todas formas.

Config de produccion de esta liga (scripts/train_finland_production.py):
corners half_life=180 sin trailing; cards half_life=60 + feature "saves"
(Belgica/208) sin trailing.

Valida en las mismas 3 ventanas disjuntas usadas en los experimentos
previos de esta liga (W0 2019-21, W1 2021-23, W2 2023-25).

Uso:
    python -m scripts.experiment_veikkausliiga_recent_form
"""

from dataclasses import replace
from datetime import datetime

import duckdb

from features.build_elo_features import build_elo_features
from features.build_form_features import FormConfig, build_form_features
from features.cards_target import build_cards_target
from features.elo import EloConfig
from features.team_match_stats import build_cards_stat_rows, build_corners_stat_rows
from scripts.backtest_historical_roi_v1 import DB_PATH, backtest_league, summarize
from scripts.train_belgium_production import build_belgium_cards_rows_with_saves
from scripts.train_cards_single_league import CARDS_FEATURE_NAMES as CARDS_NAMES_WITH_TRAILING
from scripts.train_corners_single_league import CORNERS_FEATURE_NAMES as CORNERS_NAMES_WITH_TRAILING
from scripts.train_corners_single_league import build_corners_rows
from scripts.train_finland_production import CARDS_FEATURE_NAMES, CARDS_FORM_HALF_LIFE_DAYS, CORNERS_FORM_HALF_LIFE_DAYS

LEAGUE_ID = 292
WINDOWS = [
    ("2019-10-24", "2021-10-24", "W0"),
    ("2021-10-24", "2023-10-24", "W1"),
    ("2023-10-24", "2025-10-24", "W2"),
]

CORNERS_FEATURE_NAMES = CORNERS_NAMES_WITH_TRAILING[:-2]  # produccion: sin trailing-reaction
CORNERS_FEATURE_NAMES_ROLLING10 = CORNERS_FEATURE_NAMES + ("own_corners_rolling10",)
CORNERS_FEATURE_NAMES_MOMENTUM = CORNERS_FEATURE_NAMES + ("own_corners_momentum5", "opp_corners_momentum5")
CARDS_FEATURE_NAMES_ROLLING10 = CARDS_FEATURE_NAMES + ("own_cards_rolling10",)
CARDS_FEATURE_NAMES_MOMENTUM = CARDS_FEATURE_NAMES + ("own_cards_momentum5", "opp_cards_momentum5")


def _corners_form_by_key(conn, target_rows, league_id):
    elo_by_fixture = {f.fixture_id: (f.home_elo_prior, f.away_elo_prior) for f in build_elo_features(target_rows, EloConfig())}
    stat_rows = [r for r in build_corners_stat_rows(conn) if r.league_id == league_id]
    form = build_form_features(
        stat_rows, elo_by_fixture,
        FormConfig(half_life_days=CORNERS_FORM_HALF_LIFE_DAYS, season_reset_retain_fraction=0.7, absolute_cold_start_prior=4.93),
    )
    return {(f.fixture_id, f.team_id): f for f in form}


def _cards_form_by_key(conn, target_rows, league_id):
    elo_by_fixture = {f.fixture_id: (f.home_elo_prior, f.away_elo_prior) for f in build_elo_features(target_rows, EloConfig())}
    stat_rows = [r for r in build_cards_stat_rows(conn, build_cards_target(conn)) if r.league_id == league_id]
    form = build_form_features(
        stat_rows, elo_by_fixture,
        FormConfig(half_life_days=CARDS_FORM_HALF_LIFE_DAYS, season_reset_retain_fraction=0.9, absolute_cold_start_prior=2.27),
    )
    return {(f.fixture_id, f.team_id): f for f in form}


def build_corners_rows_rolling10(conn, target_rows, league_id, virtual_row=None):
    base = build_corners_rows(conn, target_rows, league_id, corners_form_half_life_days=CORNERS_FORM_HALF_LIFE_DAYS, include_trailing=False, virtual_row=virtual_row)
    form_by_key = _corners_form_by_key(conn, target_rows, league_id)
    out = []
    for r in base:
        r10 = form_by_key.get((r.fixture_id, r.team_id))
        r10 = r10.value_for_rolling.get(10) if r10 else None
        out.append(replace(r, features=r.features + (r10 if r10 is not None else r.features[0],)))
    return out


def build_cards_rows_rolling10(conn, target_rows, league_id, virtual_row=None, virtual_referee_id=None):
    base = build_belgium_cards_rows_with_saves(conn, target_rows, league_id, virtual_row=virtual_row, virtual_referee_id=virtual_referee_id, cards_form_half_life_days=CARDS_FORM_HALF_LIFE_DAYS)
    form_by_key = _cards_form_by_key(conn, target_rows, league_id)
    out = []
    for r in base:
        r10 = form_by_key.get((r.fixture_id, r.team_id))
        r10 = r10.value_for_rolling.get(10) if r10 else None
        out.append(replace(r, features=r.features + (r10 if r10 is not None else r.features[0],)))
    return out


def _momentum5(form_by_key, fixture_id, team_id):
    f = form_by_key.get((fixture_id, team_id))
    if f is None:
        return 0.0
    r5 = f.value_for_rolling.get(5)
    return (r5 - f.value_for_rate) if r5 is not None else 0.0


def _append_momentum(base, form_by_key):
    by_fixture: dict[int, list] = {}
    for r in base:
        by_fixture.setdefault(r.fixture_id, []).append(r)
    out = []
    for fixture_id, pair in by_fixture.items():
        if len(pair) != 2:
            out.extend(pair)
            continue
        a, b = pair
        mom_a = _momentum5(form_by_key, fixture_id, a.team_id)
        mom_b = _momentum5(form_by_key, fixture_id, b.team_id)
        out.append(replace(a, features=a.features + (mom_a, mom_b)))
        out.append(replace(b, features=b.features + (mom_b, mom_a)))
    return out


def build_corners_rows_momentum(conn, target_rows, league_id, virtual_row=None):
    base = build_corners_rows(conn, target_rows, league_id, corners_form_half_life_days=CORNERS_FORM_HALF_LIFE_DAYS, include_trailing=False, virtual_row=virtual_row)
    return _append_momentum(base, _corners_form_by_key(conn, target_rows, league_id))


def build_cards_rows_momentum(conn, target_rows, league_id, virtual_row=None, virtual_referee_id=None):
    base = build_belgium_cards_rows_with_saves(conn, target_rows, league_id, virtual_row=virtual_row, virtual_referee_id=virtual_referee_id, cards_form_half_life_days=CARDS_FORM_HALF_LIFE_DAYS)
    return _append_momentum(base, _cards_form_by_key(conn, target_rows, league_id))


def run_variant(conn, label: str, **kwargs) -> None:
    print(f"\n{'=' * 78}\n{label}\n{'=' * 78}")
    for cutoff_str, test_end_str, wlabel in WINDOWS:
        cutoff = datetime.strptime(cutoff_str, "%Y-%m-%d")
        test_end = datetime.strptime(test_end_str, "%Y-%m-%d")
        picks, stats = backtest_league(conn, LEAGUE_ID, cutoff, test_end=test_end, **kwargs)
        overall = summarize(picks)
        print(f"  {wlabel} ({cutoff_str}->{test_end_str}): train={stats['n_train']} test={stats['n_test']} "
              f"-> n={overall['n']} profit={overall['profit']:+.2f}u roi={overall['roi_pct']:+.2f}%")
        for market in ("Corners Over/Under", "Cards Over/Under"):
            sub = [p for p in picks if p["market"] == market]
            if sub:
                s = summarize(sub)
                print(f"      {market:<20} n={s['n']:>5} roi={s['roi_pct']:>+7.2f}%")


def main() -> None:
    conn = duckdb.connect(str(DB_PATH), read_only=True)

    run_variant(conn, "BASELINE (produccion actual)")
    run_variant(conn, "Corners +rolling10", corners_override=(build_corners_rows_rolling10, CORNERS_FEATURE_NAMES_ROLLING10))
    run_variant(conn, "Cards +rolling10", cards_override=(build_cards_rows_rolling10, CARDS_FEATURE_NAMES_ROLLING10))
    run_variant(conn, "Corners +momentum5", corners_override=(build_corners_rows_momentum, CORNERS_FEATURE_NAMES_MOMENTUM))
    run_variant(conn, "Cards +momentum5", cards_override=(build_cards_rows_momentum, CARDS_FEATURE_NAMES_MOMENTUM))


if __name__ == "__main__":
    main()
