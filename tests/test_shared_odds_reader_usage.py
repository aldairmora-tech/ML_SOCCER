"""Guard de consistencia (reports/29/30): el backtest de sensibilidad y
`generate_picks.py` deben leer las cuotas con la MISMA funcion compartida
(`features/build_market_features.py`, `features/count_market.py`) -- nunca
una copia duplicada de la logica de query/agregacion. Si alguno de los dos
vuelve a duplicar el lector (o deja de importarlo), este test falla."""

import scripts.generate_picks as generate_picks
import scripts.reaudit29_bookmaker_sensitivity as reaudit29
from features.build_market_features import build_market_features
from features.count_market import build_over_under_market_lines


def test_generate_picks_uses_shared_market_features_reader():
    assert generate_picks.build_market_features is build_market_features


def test_generate_picks_uses_shared_over_under_reader():
    assert generate_picks.build_over_under_market_lines is build_over_under_market_lines


def test_reaudit29_uses_shared_market_features_reader():
    assert reaudit29.build_market_features is build_market_features


def test_reaudit29_uses_shared_over_under_reader():
    assert reaudit29.build_over_under_market_lines is build_over_under_market_lines
