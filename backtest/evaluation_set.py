from __future__ import annotations


class EvaluationSetMismatchError(AssertionError):
    pass


def assert_same_evaluation_set(model_fixture_ids: set[int], market_fixture_ids: set[int]) -> None:
    """Verifica que el modelo y el benchmark de mercado se evalúan sobre
    EXACTAMENTE el mismo conjunto de partidos.

    Comparar métricas medidas en universos distintos (ej. el modelo sobre
    los 207,992 partidos totales vs. el mercado sobre los ~85,669 con
    cuotas verificadas) no significa nada -- ver reports/10_sesgo_odds.md,
    el subconjunto con cuotas NO es una muestra aleatoria del total.

    Llamar SIEMPRE antes de comparar métricas de backtest entre el modelo y
    el benchmark de mercado; filtrar ambos al mismo subconjunto
    (`has_verified_odds`) antes de evaluar.
    """
    if model_fixture_ids != market_fixture_ids:
        only_model = model_fixture_ids - market_fixture_ids
        only_market = market_fixture_ids - model_fixture_ids
        raise EvaluationSetMismatchError(
            f"Los conjuntos de evaluacion difieren: {len(only_model)} partidos solo en el modelo, "
            f"{len(only_market)} solo en el benchmark de mercado. Filtra ambos al mismo "
            "subconjunto con cuotas verificadas (has_verified_odds) antes de comparar."
        )
