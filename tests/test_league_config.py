from scripts.league_config import (
    CARDS_TRAIN_CUTOFF_YEAR_BY_LEAGUE,
    CARDS_TRAIN_LEAGUE_IDS,
    CL_LEAGUE_ID,
    CORNERS_MODEL_ARTIFACT_BASENAME,
    CORNERS_MODEL_BY_LEAGUE,
    GOALS_RESIDUAL_SERVED_LEAGUE_IDS,
    GOALS_RESIDUAL_TRAIN_CUTOFF_YEAR_BY_LEAGUE,
    GOALS_RESIDUAL_TRAIN_LEAGUE_IDS,
    SERVED_MARKETS_BY_LEAGUE,
    SUPPORTED_LEAGUE_IDS,
    V1_LEAGUE_IDS,
)


def test_cards_pool_expands_training_without_expanding_served_v1():
    assert len(CARDS_TRAIN_LEAGUE_IDS) == 32
    assert set(V1_LEAGUE_IDS) <= set(CARDS_TRAIN_LEAGUE_IDS)
    assert not ({983, 1328} & set(CARDS_TRAIN_LEAGUE_IDS))
    assert set(CARDS_TRAIN_LEAGUE_IDS) == set(CARDS_TRAIN_CUTOFF_YEAR_BY_LEAGUE)


def test_cards_cutoffs_are_per_league_and_match_audited_pool():
    # reports/63: el target corregido adelanta el corte de Championship a 2014.
    assert CARDS_TRAIN_CUTOFF_YEAR_BY_LEAGUE[9] == 2014
    assert CARDS_TRAIN_CUTOFF_YEAR_BY_LEAGUE[82] == 2014
    assert CARDS_TRAIN_CUTOFF_YEAR_BY_LEAGUE[636] == 2015
    assert all(2014 <= year <= 2025 for year in CARDS_TRAIN_CUTOFF_YEAR_BY_LEAGUE.values())


def test_goals_residual_pool_expands_training_without_expanding_served_v1():
    assert len(GOALS_RESIDUAL_TRAIN_LEAGUE_IDS) == 32
    assert set(V1_LEAGUE_IDS) <= set(GOALS_RESIDUAL_TRAIN_LEAGUE_IDS)
    assert not ({983, 1328} & set(GOALS_RESIDUAL_TRAIN_LEAGUE_IDS))
    assert set(GOALS_RESIDUAL_TRAIN_LEAGUE_IDS) == set(GOALS_RESIDUAL_TRAIN_CUTOFF_YEAR_BY_LEAGUE)


def test_goals_residual_cutoffs_are_per_league_and_match_audited_pool():
    assert GOALS_RESIDUAL_TRAIN_CUTOFF_YEAR_BY_LEAGUE[636] == 2015
    assert GOALS_RESIDUAL_TRAIN_CUTOFF_YEAR_BY_LEAGUE[2286] == 2021
    assert all(2000 <= year <= 2021 for year in GOALS_RESIDUAL_TRAIN_CUTOFF_YEAR_BY_LEAGUE.values())


def test_champions_league_serves_corners_and_cards_via_dedicated_model():
    """reports/54-55: activado 2026-10-14. CL sirve goles/corners/tarjetas,
    pero corners usa el booster DEDICADO (CORNERS_MODEL_BY_LEAGUE), nunca el
    compartido de v1 -- reports/55 midio que mezclar CL en el booster
    compartido degrada la calibracion de v1 (ECE +2.53% pooled, consistente
    en 8/9 anios). El residual de goles se mantiene DC-only para CL por
    diseño (GOALS_RESIDUAL_SERVED_LEAGUE_IDS), no es un olvido."""
    assert SERVED_MARKETS_BY_LEAGUE[CL_LEAGUE_ID] == frozenset({"goals", "corners", "cards"})
    assert CORNERS_MODEL_BY_LEAGUE[CL_LEAGUE_ID] == "champions_league"
    assert CL_LEAGUE_ID not in GOALS_RESIDUAL_SERVED_LEAGUE_IDS
    assert CL_LEAGUE_ID in SUPPORTED_LEAGUE_IDS


def test_v1_leagues_serve_all_three_markets_with_shared_corners_model():
    for league_id in V1_LEAGUE_IDS:
        assert SERVED_MARKETS_BY_LEAGUE[league_id] == frozenset({"goals", "corners", "cards"})
        assert CORNERS_MODEL_BY_LEAGUE[league_id] == "shared"
    assert CORNERS_MODEL_BY_LEAGUE[CL_LEAGUE_ID] == "champions_league"


def test_expansion_candidate_universe_is_32_minus_v1_minus_cl():
    """Universo pendiente de decision de serving: CARDS_TRAIN_LEAGUE_IDS
    (32, ya incluye CL) menos las 7 de v1 menos CL (ya activada en
    e2501a1/3fe3365). Fija el numero antes de auditar nada -- si el pool
    de tarjetas cambia de tamanio, este test avisa que el universo de
    expansion tambien cambio."""
    expansion = set(CARDS_TRAIN_LEAGUE_IDS) - set(V1_LEAGUE_IDS) - {CL_LEAGUE_ID}
    assert len(expansion) == 24
    assert 5 in expansion  # Europa League
    assert 2286 in expansion  # Conference League
    assert CL_LEAGUE_ID not in expansion


def test_every_corners_model_key_except_shared_has_artifact_registered():
    non_shared_keys = set(CORNERS_MODEL_BY_LEAGUE.values()) - {"shared"}
    assert non_shared_keys == set(CORNERS_MODEL_ARTIFACT_BASENAME)


def test_expansion_leagues_with_corners_served_have_dedicated_model_key():
    for league_id, markets in SERVED_MARKETS_BY_LEAGUE.items():
        if league_id in V1_LEAGUE_IDS or league_id == CL_LEAGUE_ID:
            continue
        if "corners" in markets:
            key = CORNERS_MODEL_BY_LEAGUE[league_id]
            assert key != "shared", f"liga {league_id} sirve corners sin booster dedicado"
            assert key in CORNERS_MODEL_ARTIFACT_BASENAME


def test_importing_league_config_fails_loudly_without_expansion_decision_file():
    """Fail-fast, no degradar en silencio a '0 ligas de expansion': si
    reports/66_expansion_decision.json desaparece, importar league_config.py
    debe lanzar FileNotFoundError, nunca servir las 7 v1 + CL como si las
    ligas de expansion jamas hubiesen sido aprobadas."""
    import shutil
    import subprocess
    import sys
    from pathlib import Path

    repo_root = Path(__file__).resolve().parents[1]
    decision_path = repo_root / "reports" / "66_expansion_decision.json"
    backup_path = repo_root / "reports" / "66_expansion_decision.json.bak_test"
    shutil.move(decision_path, backup_path)
    try:
        result = subprocess.run(
            [sys.executable, "-c", "import scripts.league_config"],
            cwd=repo_root, capture_output=True, text=True,
        )
    finally:
        shutil.move(backup_path, decision_path)

    assert result.returncode != 0
    assert "FileNotFoundError" in result.stderr
    assert "66_expansion_decision.json" in result.stderr
