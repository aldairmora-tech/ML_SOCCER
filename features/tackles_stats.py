"""Features de intensidad/disciplina desde `fixture_statistics` (tackles,
duelos ganados, dribbles, intercepciones, saques de banda, ataques) para
alimentar el motor generico de Forma (`features/build_form_features.py`) --
mismo patron que `features/team_match_stats.py` (corners/tiros/tarjetas/
faltas/posesion), reutilizando su extractor generico
`_build_single_type_stat_rows`.

Reapertura explicita del proyecto (post `reports/30_cierre_consolidado.md`)
para una iteracion de feature engineering sobre corners y tarjetas -- la
regla "cero retrain" queda SUSPENDIDA solo para esta tarea. El objetivo es
mejorar log_loss/ECE/AUC de los modelos ya existentes, NUNCA el ROI (que
reports/25/29 ya midieron como estructuralmente negativo) -- no se promete
ni se vende ningun cambio de ROI aca.

TYPE_ID NUNCA HARDCODEADO SIN VERIFICAR EN RUNTIME: `_resolve_type_id`
consulta `main.types` por `developer_name` (+`model_type='statistic'`) en
cada llamada -- no hay un entero fijo escrito en este archivo para ningun
type_id, a diferencia de `team_match_stats.py` (que hardcodea con un
comentario de verificacion manual). Aca la verificacion es en runtime,
tal como pide el brief de esta tarea.

VERIFICACION DE COBERTURA CONTRA LA BASE REAL (7 ligas v1, no asumida del
brief que la propuso) -- de los 15 type_id originalmente sugeridos:

- **4 EXCLUIDOS por 0% de cobertura en v1, todos los anios** (no alcanza
  ni para un fallback de liga util): `DUELS_LOST` (type_id 1491),
  `DRIBBLED_PAST` (110), `FOULS_DRAWN` (96), `BEATS` (61). `FOULS_DRAWN`
  en particular ya esta cubierto de forma indirecta por
  `features/build_style_features.py::fouls_drawn_proxy`
  (`value_against_rate` de la familia Fouls), que fue diseñado
  especificamente porque este type_id nunca tuvo cobertura real -- ver el
  docstring de ese modulo.
- **1 EXCLUIDO por colapso reciente**: `SUCCESSFUL_INTERCEPTIONS` (66)
  tiene cobertura real 2021-2024 (52-73%) pero **cae a 0% en 2025 y
  2026** -- inutil para predecir temporadas recientes o futuras (que es
  el uso real del modelo). Se excluye el ratio de efectividad de
  intercepciones; se usa solo `INTERCEPTIONS` (100), que SI tiene
  cobertura solida y reciente (90-100%, 2018-2025).
- **1 con ANOMALIA REAL documentada, no escondida**: `DUELS_WON` (106)
  tiene cobertura usable pero erratica -- cae de ~86-92% (2020-2023) a
  **57.9% en 2024**, recupera a 85.1% en 2025, vuelve a caer a 65.8% en
  2026 (parcial). Mismo TIPO de señal sospechosa que motivo la
  investigacion de la anomalia de tarjetas (reports/19/23), pero de una
  FEATURE, no del TARGET aprobado: el motor de Forma
  (`build_form_features`) ya trata cada hueco como `None` (nunca cero),
  asi que el impacto es "menos señal esos años", no un sesgo de seleccion
  que contamine un target de mercado. No se investigo la causa raiz (fuera
  de alcance -- es una feature de apoyo, no el target del mercado), pero
  queda documentado para quien lo retome. `DUELS_LOST` no existe (0%,
  arriba) asi que NO se puede armar el ratio "tasa de duelos ganados"
  (ganados / (ganados+perdidos)) -- se usa `DUELS_WON` como tasa absoluta
  de Forma, sin ratio.
- **1 con ramp tardio, incluido con esa salvedad**: `THROWINS` (60) recien
  se vuelve confiable desde ~2022-2023 (57.9% en 2021 -> 94% en 2023 ->
  100% en 2025) -- para la porcion mas vieja del historico de
  entrenamiento (2016-2021) esta feature depende mayormente del prior de
  arranque en frio (`FormConfig.absolute_cold_start_prior`), no de
  historia real del equipo.

**8 stats finalmente usados** (cobertura 2018+ >=85% en las 7 ligas v1,
salvo las 2 salvedades documentadas arriba -- Duels Won y Throwins):
Tackles, Duels Won, Successful Dribbles, Dribble Attempts (solo para el
ratio de efectividad de dribbles), Interceptions, Throwins, Attacks,
Dangerous Attacks.

No se excluyen partidos AET/FTP (mismo criterio que
`team_match_stats.py`): para una FEATURE de forma, no exige la precision
de un target de mercado.
"""

from __future__ import annotations

from features.build_form_features import TeamStatMatchRow
from features.team_match_stats import _build_single_type_stat_rows


def _resolve_type_id(conn, developer_name: str) -> int:
    """Resuelve un `type_id` en runtime contra `main.types`, filtrando por
    `developer_name` y `model_type='statistic'` -- nunca un entero fijo en
    el codigo. Lanza `ValueError` con el nombre buscado si no existe (fail
    loud, no un `None` silencioso que después produce features vacias sin
    explicacion)."""
    row = conn.execute(
        "SELECT type_id FROM types WHERE developer_name = ? AND model_type = 'statistic'",
        [developer_name],
    ).fetchone()
    if row is None:
        raise ValueError(
            f"No se encontro type_id en 'types' para developer_name={developer_name!r} "
            "(model_type='statistic') -- verificar contra la base, no asumir."
        )
    return row[0]


def build_tackles_stat_rows(conn) -> list[TeamStatMatchRow]:
    return _build_single_type_stat_rows(conn, _resolve_type_id(conn, "TACKLES"))


def build_duels_won_stat_rows(conn) -> list[TeamStatMatchRow]:
    """Cobertura con anomalia real documentada (cae a 57.9% en 2024) -- ver
    docstring del modulo. Sin ratio (DUELS_LOST no tiene cobertura, 0% en
    v1): se usa como tasa absoluta de Forma."""
    return _build_single_type_stat_rows(conn, _resolve_type_id(conn, "DUELS_WON"))


def build_successful_dribbles_stat_rows(conn) -> list[TeamStatMatchRow]:
    return _build_single_type_stat_rows(conn, _resolve_type_id(conn, "SUCCESSFUL_DRIBBLES"))


def build_dribble_attempts_stat_rows(conn) -> list[TeamStatMatchRow]:
    """Denominador del ratio de efectividad de dribbles -- no se expone
    como feature de Forma por si sola (colinealidad directa con
    `successful_dribbles`), solo se usa via `dribble_success_rate`."""
    return _build_single_type_stat_rows(conn, _resolve_type_id(conn, "DRIBBLED_ATTEMPTS"))


def build_interceptions_stat_rows(conn) -> list[TeamStatMatchRow]:
    return _build_single_type_stat_rows(conn, _resolve_type_id(conn, "INTERCEPTIONS"))


def build_throwins_stat_rows(conn) -> list[TeamStatMatchRow]:
    """Ramp tardio (confiable recien desde ~2022-2023) -- ver docstring
    del modulo."""
    return _build_single_type_stat_rows(conn, _resolve_type_id(conn, "THROWINS"))


def build_attacks_stat_rows(conn) -> list[TeamStatMatchRow]:
    return _build_single_type_stat_rows(conn, _resolve_type_id(conn, "ATTACKS"))


def build_dangerous_attacks_stat_rows(conn) -> list[TeamStatMatchRow]:
    return _build_single_type_stat_rows(conn, _resolve_type_id(conn, "DANGEROUS_ATTACKS"))


def build_crosses_stat_rows(conn) -> list[TeamStatMatchRow]:
    """Total Crosses; el identificador se resuelve por developer_name en runtime.

    Las bases de SportMonks usan ambos nombres de catálogo según el dump.
    Se prefiere el nombre explícito y se admite el alias corto documentado.
    """
    try:
        type_id = _resolve_type_id(conn, "TOTAL_CROSSES")
    except ValueError:
        type_id = _resolve_type_id(conn, "CROSSES")
    return _build_single_type_stat_rows(conn, type_id)


def dribble_success_rate(successful_rate: float, attempts_rate: float) -> float:
    """Ratio de SUMAS ponderadas, no promedio de ratios partido a partido
    -- mismo principio verificado en `features/build_style_features.py`
    (`corners_per_shot`/`cards_per_foul`): `successful_rate`/`attempts_rate`
    ya son EWMA sobre la MISMA secuencia de partidos con los MISMOS pesos
    por fecha, asi que el cociente es exactamente Σw·successful / Σw·attempts,
    no `mean(successful_t/attempts_t)`. `0.0` si no hay intentos (evita
    division por cero; mismo criterio que `_safe_ratio` de
    `build_style_features.py`)."""
    if attempts_rate == 0:
        return 0.0
    return successful_rate / attempts_rate
