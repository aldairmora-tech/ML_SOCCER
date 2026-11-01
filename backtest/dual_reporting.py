from __future__ import annotations

from typing import Callable, TypeVar

T = TypeVar("T")


class MissingDualReportError(AssertionError):
    pass


def report_metrics_full_and_clean(
    fixture_ids: list[int],
    target_uncertain: dict[int, bool],
    metric_fn: Callable[[list[int]], T],
) -> dict[str, T]:
    """Calcula una metrica de tarjetas DOS VECES: sobre el conjunto completo
    de `fixture_ids` y sobre el subconjunto "limpio" donde `target_uncertain`
    es False. Nunca reportar una sola de las dos.

    Motivo (reports/12_validacion_tarjetas.md, Paso 2-4): el target de
    tarjetas reconstruido con `events` arrastra ~20% de ruido de etiqueta
    irreducible en los partidos donde discrepa del agregado
    (`features.targets.cards_target_uncertain`) -- ni una fuente ni la otra
    es sistematicamente mas confiable. Si el mercado de tarjetas calibra
    peor que el de goles en Fase 5, la primera hipotesis a revisar es esta,
    no el modelo -- y sin las dos lecturas no hay como distinguirlo. Mismo
    principio que `backtest.evaluation_set.assert_same_evaluation_set` para
    el subconjunto de cuotas verificadas: aislar el subconjunto limpio para
    separar responsabilidades.
    """
    clean_ids = [fid for fid in fixture_ids if not target_uncertain.get(fid, False)]
    return {
        "full": metric_fn(fixture_ids),
        "clean": metric_fn(clean_ids),
    }


def assert_dual_metrics_reported(metrics: dict[str, object]) -> None:
    """Guard defensivo: falla si un reporte de metricas de tarjetas en Fase 5
    solo trae una de las dos lecturas ("full" o "clean"). Llamar antes de
    persistir/mostrar cualquier reporte de metricas del mercado de tarjetas.
    """
    missing = {"full", "clean"} - metrics.keys()
    if missing:
        raise MissingDualReportError(
            f"Falta reportar: {sorted(missing)}. Las metricas de tarjetas se "
            "reportan SIEMPRE con 'full' (conjunto completo) y 'clean' "
            "(subconjunto sin target_uncertain) -- ver "
            "reports/12_validacion_tarjetas.md, Paso 4/5."
        )
