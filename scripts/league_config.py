"""Canonical served-league and training universes.

V1 is the serving universe. The cards and goals-residual pools expand
training only; they do not authorize serving those additional competitions.
"""

import json
from pathlib import Path

V1_LEAGUE_IDS = [8, 9, 636, 672, 968, 82, 779]
CL_LEAGUE_ID = 2

# Serving is configured per competition and market. Champions League
# activated corners+cards on 2026-10-14 (reports/54-55): cards already
# trained on the pool32 booster (reports/50); corners uses the dedicated
# `corners_cl_model.txt` booster (v1+CL, never the shared v1 booster --
# reports/55 found the shared booster's calibration on v1 regresses if CL
# rows are mixed in). Goals residual stays DC-only for CL regardless
# (GOALS_RESIDUAL_SERVED_LEAGUE_IDS below), by design, not an oversight.
ALL_MARKETS = frozenset({"goals", "corners", "cards"})
SERVED_MARKETS_BY_LEAGUE = {
    **{league_id: ALL_MARKETS for league_id in V1_LEAGUE_IDS},
    CL_LEAGUE_ID: ALL_MARKETS,
}
CORNERS_MODEL_BY_LEAGUE = {
    **{league_id: "shared" for league_id in V1_LEAGUE_IDS},
    CL_LEAGUE_ID: "champions_league",
}

# Registro de artefactos de corners por model_key. "shared" no tiene
# entrada aca porque usa corners_model.txt/corners_meta.json a secas
# (nombres sin sufijo, ya cargados por predict.py). Cualquier otro
# model_key DEBE tener entrada aca con el basename (sin extension) de
# los dos archivos en artifacts/: "<basename>_model.txt" y
# "<basename>_meta.json".
CORNERS_MODEL_ARTIFACT_BASENAME = {
    "champions_league": "corners_cl",
}
# The goals market for CL is DC-only. Expanding corners/cards availability
# must never implicitly enable the v1 residual booster for CL.
GOALS_RESIDUAL_SERVED_LEAGUE_IDS = frozenset(V1_LEAGUE_IDS)

# Ligas de expansion: activadas por liga x mercado segun reports/66
# (auditoria walk-forward para goles/corners, evaluacion directa del
# booster de produccion para tarjetas). Una liga puede activar un
# subconjunto de mercados -- no es todo-o-nada. GOALS_RESIDUAL_SERVED_LEAGUE_IDS
# NO se extiende aca: reports/66 solo audito Dixon-Coles puro, nunca si el
# residual ayuda en estas ligas -- se sirven DC-only, mismo patron que CL.
_EXPANSION_DECISION_PATH = Path(__file__).resolve().parents[1] / "reports" / "66_expansion_decision.json"
if not _EXPANSION_DECISION_PATH.exists():
    raise FileNotFoundError(
        f"No existe {_EXPANSION_DECISION_PATH} -- las 18-24 ligas de expansion "
        "dejarian de servirse en SILENCIO si esto degradara a {} en vez de "
        "fallar. Corre scripts/reaudit66_expansion_leagues_eval.py para "
        "regenerarlo, o restaura el archivo desde git si se borro por error."
    )
_expansion_decision = json.loads(_EXPANSION_DECISION_PATH.read_text(encoding="utf-8"))

for _lid_str, _d in _expansion_decision.items():
    _lid = int(_lid_str)
    _markets = frozenset(
        market for market in ("goals", "corners", "cards") if _d[market]["serve"]
    )
    if _markets:
        SERVED_MARKETS_BY_LEAGUE[_lid] = _markets
    if _d["corners"]["serve"]:
        CORNERS_MODEL_BY_LEAGUE[_lid] = f"league_{_lid}"
        CORNERS_MODEL_ARTIFACT_BASENAME[f"league_{_lid}"] = f"corners_{_lid}"

SUPPORTED_LEAGUE_IDS = tuple(SERVED_MARKETS_BY_LEAGUE)

# Pool accepted in reports/50: 29 domestic competitions plus three UEFA cups.
# Canadian Soccer League (983) and one-match UEFA Super Cup (1328) are excluded.
CARDS_TRAIN_LEAGUE_IDS = [
    2, 5, 8, 9, 72, 82, 208, 271, 292, 301, 345, 384, 444, 462, 564, 567,
    573, 600, 636, 648, 651, 663, 672, 743, 764, 770, 779, 944, 968, 989,
    1034, 2286,
]

# First included year under the per-league >=90% corrected-target coverage rule
# documented in reports/44 and the exact backtest cutoffs in reports/50.
CARDS_TRAIN_CUTOFF_YEAR_BY_LEAGUE = {
    2: 2018, 5: 2018, 8: 2014, 9: 2014, 72: 2014, 82: 2014, 208: 2014,
    271: 2014, 292: 2014, 301: 2014, 345: 2014, 384: 2014, 444: 2014,
    462: 2014, 564: 2018, 567: 2014, 573: 2014, 600: 2018, 636: 2015,
    648: 2014, 651: 2016, 663: 2017, 672: 2016, 743: 2014, 764: 2016,
    770: 2018, 779: 2020, 944: 2018, 968: 2014, 989: 2018, 1034: 2014,
    2286: 2018,
}

assert len(CARDS_TRAIN_LEAGUE_IDS) == 32
assert set(V1_LEAGUE_IDS).issubset(CARDS_TRAIN_LEAGUE_IDS)
assert set(CARDS_TRAIN_LEAGUE_IDS) == set(CARDS_TRAIN_CUTOFF_YEAR_BY_LEAGUE)

# Same 32-competition pool accepted in reports/51 for the goals-residual
# layer. Dixon-Coles itself stays fit per-league exactly as before (v1 with
# DC_CONFIG, Champions League separately with CL_DC_CONFIG) -- this pool only
# widens which rows train the LightGBM residual booster on top of it. First
# included year under the target-coverage rule of reports/44/51 (goals
# coverage is ~100% almost everywhere; cutoffs mark first tracked year, not a
# quality gate like cards).
GOALS_RESIDUAL_TRAIN_LEAGUE_IDS = CARDS_TRAIN_LEAGUE_IDS
GOALS_RESIDUAL_TRAIN_CUTOFF_YEAR_BY_LEAGUE = {
    2: 2000, 5: 2000, 8: 2000, 9: 2005, 72: 2005, 82: 2005, 208: 2005,
    271: 2005, 292: 2005, 301: 2005, 345: 2005, 384: 2005, 444: 2005,
    462: 2005, 564: 2005, 567: 2005, 573: 2005, 600: 2005, 636: 2015,
    648: 2005, 651: 2005, 663: 2005, 672: 2005, 743: 2005, 764: 2005,
    770: 2005, 779: 2005, 944: 2005, 968: 2005, 989: 2005, 1034: 2005,
    2286: 2021,
}

assert set(GOALS_RESIDUAL_TRAIN_LEAGUE_IDS) == set(GOALS_RESIDUAL_TRAIN_CUTOFF_YEAR_BY_LEAGUE)
