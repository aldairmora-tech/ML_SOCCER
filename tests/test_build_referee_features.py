"""Tests de correctitud (no de leakage -- ver tests/test_no_leakage.py) para
build_referee_card_rate_features: en particular, que league_mean_cards_prior
usa el MISMO decaimiento exponencial que la tasa del arbitro (xi_referee),
no un promedio expandido plano. Ver Corrección 1 del usuario:
un promedio plano de 26 años empuja la media de liga por debajo del nivel
actual (las tarjetas por partido subieron con los años), y el shrinkage tira
sistematicamente hacia abajo -- mas fuerte cuanto menor la muestra del
arbitro, justo donde el shrinkage manda mas.
"""

from datetime import datetime

import pytest

from features.build_referee_features import build_referee_card_rate_features
from features.cards_target import CardsTargetRow
from features.referee import RefereeFeatureConfig, RefereeWindowStrategy, decay_weight, weighted_mean

CONFIG = RefereeFeatureConfig(strategy=RefereeWindowStrategy.FULL_HISTORY_SHRINKAGE, min_sample=15.0)


def _row(fixture_id, league_id, starting_at, referee_id, cards_total):
    return CardsTargetRow(
        fixture_id=fixture_id, league_id=league_id, starting_at=starting_at,
        referee_canonical_id=referee_id, cards_total=cards_total, source="aggregate",
        target_uncertain=False,
        home_team_id=100, away_team_id=200, home_cards=None, away_cards=None,
    )


def test_league_mean_is_decay_weighted_not_a_flat_expanding_average():
    rows = [
        _row(1, league_id=1, starting_at=datetime(2000, 1, 1), referee_id=None, cards_total=0),  # muy viejo (26 años)
        _row(2, league_id=1, starting_at=datetime(2020, 1, 1), referee_id=None, cards_total=10),  # reciente
        _row(3, league_id=1, starting_at=datetime(2020, 6, 1), referee_id=None, cards_total=10),  # partido a evaluar
    ]
    features = {f.fixture_id: f for f in build_referee_card_rate_features(rows, CONFIG)}
    # plano seria (0+10)/2=5.0 -- con decaimiento de 730 dias de vida media,
    # 20 años de antiguedad pesan ~0 frente a 5 meses.
    assert features[3].league_mean_cards_prior > 9.0


def test_league_mean_matches_naive_weighted_mean_reference_implementation():
    # Chequeo de correctitud del acumulador O(1): debe dar EXACTAMENTE lo
    # mismo que llamar weighted_mean() de forma naive sobre toda la
    # historia previa, no una aproximacion.
    rows = [
        _row(1, league_id=1, starting_at=datetime(2010, 3, 5), referee_id=None, cards_total=3),
        _row(2, league_id=1, starting_at=datetime(2015, 7, 20), referee_id=None, cards_total=6),
        _row(3, league_id=1, starting_at=datetime(2018, 11, 2), referee_id=None, cards_total=2),
        _row(4, league_id=1, starting_at=datetime(2022, 1, 15), referee_id=None, cards_total=8),
    ]
    features = {f.fixture_id: f for f in build_referee_card_rate_features(rows, CONFIG)}

    # referencia naive para el ultimo partido: usa los 3 anteriores
    prior = rows[:3]
    days_ago = [(rows[3].starting_at - r.starting_at).days for r in prior]
    values = [r.cards_total for r in prior]
    expected = weighted_mean(values, days_ago, CONFIG.xi_referee_half_life_days)

    # pytest.approx, no == : el acumulador O(1) y la suma naive acumulan los
    # mismos factores de decaimiento en distinto orden -- coinciden en el
    # valor real, difieren en el ultimo digito de punto flotante.
    assert features[4].league_mean_cards_prior == pytest.approx(expected, rel=1e-9)


def test_league_mean_still_has_no_leakage_after_the_fix():
    # No-regresion: el fix de decaimiento no puede romper la garantia anti-fuga.
    from dataclasses import replace

    rows = [
        _row(1, league_id=1, starting_at=datetime(2020, 1, 1), referee_id=None, cards_total=2),
        _row(2, league_id=1, starting_at=datetime(2020, 6, 1), referee_id=None, cards_total=10),
    ]
    before = {f.fixture_id: f for f in build_referee_card_rate_features(rows, CONFIG)}
    mutated = [rows[0], replace(rows[1], cards_total=999)]
    after = {f.fixture_id: f for f in build_referee_card_rate_features(mutated, CONFIG)}
    assert before[1].league_mean_cards_prior == after[1].league_mean_cards_prior
