"""Features de `fixture_statistics` identificadas como SIN-USAR en
`reports/41_data_variables.md` (Shots Off Target, Saves, Offsides, Shots
Blocked) -- construidas para el experimento de `reports/42` (backtest de
variables nuevas sobre el modelo GLOBAL de córners/tarjetas, nunca separado
por liga -- ver `reports/38`/`39`). Mismo patron que `features/tackles_stats.py`:
`type_id` resuelto en runtime contra `types` (nunca hardcodeado), reutiliza
el extractor generico `features.team_match_stats._build_single_type_stat_rows`.

ESTADO (`reports/42`): las 4 se construyeron y se evaluaron con backtest
walk-forward sobre el modelo GLOBAL (nunca por liga). Resultado MIXTO por
mercado -- **tarjetas y el residual-boost de goles SI** cruzaron el umbral
de adopcion (log_loss Y ece mejoran juntos, sin regresion >1% en ninguna
liga): `scripts/train_final_models.py`/`predict.py` SI usan este modulo
para tarjetas (`CARDS_FEATURE_NAMES`, 15->29 features) y para el
residual-boost de goles (`RESIDUAL_FEATURE_NAMES`, 11->14). **Corners NO**
adopto ninguna variante (los 4 enfoques probados empeoraron log_loss
pooled) -- para ese mercado este modulo queda sin usar, mismo criterio que
`features/tackles_stats.py` tras `reports/31`. Ver `reports/42` para la
tabla completa de decision por feature y mercado.

COBERTURA REAL VERIFICADA (7 ligas v1, fixtures con resultado FT/FTP/AET,
solo `value_source='explicit'`, NUNCA `inferred_zero`) -- las 4 comparten
EXACTAMENTE el mismo perfil temporal: cobertura ~0% hasta 2013, rampa en
2014-2015, **>=93% sostenido desde 2016**:

- `SHOTS_OFF_TARGET` (type_id=41): 0% hasta 2013, 46.9%(2014)->75.5%(2015),
  >=99.5% 2016-2026 (unica excepcion leve: ninguna, se mantiene 99.5-100%
  todos los anios 2016+).
- `SAVES` (type_id=57): 0% hasta 2013, 46.9%(2014)->75.0%(2015), 96.9-99.9%
  2016-2026 (minimo 96.9% en 2020, resto >=98.7%).
- `OFFSIDES` (type_id=51): 0% hasta 2013, 44.4%(2014)->73.6%(2015),
  95.6-99.3% 2016-2026 (la mas baja de las 4 en el piso, pero nunca por
  debajo de 95.6%).
- `SHOTS_BLOCKED` (type_id=58): 0% hasta 2013, 14.3%(2014)->41.3%(2015),
  93.4-100% 2016-2026 (minimo 93.4% en 2020).

El promedio "agregado 2000-2026" que citaba `reports/41` (57-62%) mezclaba
anios sin cobertura con anios de cobertura casi total -- desglosado por anio
el patron es identico al de `Shots Off Target` (ya senialado en `reports/41`
como el candidato de menor riesgo), no un nivel de cobertura distinto.
Igual que `features/tackles_stats.py`, el motor de Forma
(`build_form_features`) nunca descarta una fila por falta de historia --
usa el prior de arranque en frio (`FormConfig.absolute_cold_start_prior`),
asi que la cobertura parcial pre-2016 baja la señal esos anios, nunca el
`n` evaluable.

POLITICA DE HUECOS: identica a `team_match_stats.py`/`tackles_stats.py` --
se exige `value_source='explicit'` a secas; `inferred_zero` NUNCA cuenta
como observacion valida (se traduce a `None`, no a 0).
"""

from __future__ import annotations

from features.build_form_features import TeamStatMatchRow
from features.tackles_stats import _resolve_type_id
from features.team_match_stats import _build_single_type_stat_rows


def build_shots_off_target_stat_rows(conn) -> list[TeamStatMatchRow]:
    return _build_single_type_stat_rows(conn, type_id=_resolve_type_id(conn, "SHOTS_OFF_TARGET"))


def build_saves_stat_rows(conn) -> list[TeamStatMatchRow]:
    return _build_single_type_stat_rows(conn, type_id=_resolve_type_id(conn, "SAVES"))


def build_offsides_stat_rows(conn) -> list[TeamStatMatchRow]:
    return _build_single_type_stat_rows(conn, type_id=_resolve_type_id(conn, "OFFSIDES"))


def build_shots_blocked_stat_rows(conn) -> list[TeamStatMatchRow]:
    return _build_single_type_stat_rows(conn, type_id=_resolve_type_id(conn, "SHOTS_BLOCKED"))
