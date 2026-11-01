"""Smoke test de la CLI de prediccion (Fase 6): corre `predict_fixture`
directo (sin pasar por argparse/stdout) contra la base real y los
artefactos ya entrenados, y verifica que el JSON resultante tiene todas
las claves esperadas y que las probabilidades de cada mercado suman ~1.

Requiere `artifacts/` (generado por scripts/train_final_models.py) y
`data/football.duckdb` -- si no existen, se saltea con un mensaje claro en
vez de fallar de forma confusa (son artefactos pesados que no se generan
en cada corrida de test, igual que la base real).
"""

from __future__ import annotations

from pathlib import Path

import duckdb
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
DB_PATH = REPO_ROOT / "data" / "football.duckdb"
ARTIFACTS_DIR = REPO_ROOT / "artifacts"
# artifacts/ siempre existe como carpeta (.gitkeep, ver .gitignore) -- el
# chequeo real es si el manifest (el ultimo archivo que escribe
# train_final_models.py) esta presente, no solo la carpeta.
ARTIFACTS_READY = (ARTIFACTS_DIR / "manifest.json").exists()

pytestmark = pytest.mark.skipif(
    not (DB_PATH.exists() and ARTIFACTS_READY),
    reason="requiere data/football.duckdb y artifacts/ (generar con scripts/train_final_models.py)",
)


@pytest.fixture(scope="module")
def cli_module():
    import sys

    sys.path.insert(0, str(REPO_ROOT))
    import scripts.predict as predict_mod

    return predict_mod


@pytest.fixture(scope="module")
def loaded(cli_module):
    models = cli_module._load_artifacts()
    conn = duckdb.connect(str(DB_PATH), read_only=True)
    conn.execute("PRAGMA disable_progress_bar")
    bundle = cli_module._build_feature_bundle(conn)
    fixture_id = conn.execute(
        "SELECT fixture_id FROM fixtures WHERE league_id = ANY(?) AND home_goals IS NOT NULL "
        "ORDER BY starting_at DESC LIMIT 1",
        [cli_module.V1_LEAGUE_IDS],
    ).fetchone()[0]
    conn.close()
    return cli_module, models, bundle, fixture_id


def _assert_sums_to_one(probs: dict, label: str, tol: float = 1e-6):
    total = sum(probs.values())
    assert abs(total - 1.0) < tol, f"{label} no suma 1: {total} ({probs})"


def test_predict_fixture_returns_all_expected_keys(loaded):
    cli_module, models, bundle, fixture_id = loaded
    result = cli_module.predict_fixture(fixture_id, bundle, models)

    assert result["fixture_id"] == fixture_id
    assert "league_id" in result and "home_team_id" in result and "away_team_id" in result and "starting_at" in result

    g = result["goals"]
    for key in ("lambda_home", "lambda_away", "total_over", "home_over", "away_over", "1x2", "btts", "handicap_0"):
        assert key in g, f"falta '{key}' en goals"
    assert set(g["total_over"].keys()) == {"0.5", "1.5", "2.5", "3.5", "4.5", "5.5"}
    assert set(g["home_over"].keys()) == {"0.5", "1.5", "2.5", "3.5"}
    assert set(g["away_over"].keys()) == {"0.5", "1.5", "2.5", "3.5"}

    assert "corners" in result
    assert "cards" in result
    assert "booking_points" in result
    assert result["booking_points"]["available"] is False


def test_predict_fixture_probabilities_sum_to_one(loaded):
    cli_module, models, bundle, fixture_id = loaded
    result = cli_module.predict_fixture(fixture_id, bundle, models)
    g = result["goals"]

    _assert_sums_to_one(g["1x2"], "1x2")
    _assert_sums_to_one(g["btts"], "btts")
    _assert_sums_to_one(g["handicap_0"], "handicap_0")


def test_predict_fixture_lines_are_monotonic(loaded):
    cli_module, models, bundle, fixture_id = loaded
    result = cli_module.predict_fixture(fixture_id, bundle, models)
    g = result["goals"]

    total_vals = [g["total_over"][k] for k in ("0.5", "1.5", "2.5", "3.5", "4.5", "5.5")]
    assert all(total_vals[i] >= total_vals[i + 1] - 1e-9 for i in range(len(total_vals) - 1))

    if result["corners"].get("available", True):
        c_vals = [result["corners"]["total_over"][k] for k in ("6.5", "7.5", "8.5", "9.5", "10.5", "11.5", "12.5", "13.5")]
        assert all(c_vals[i] >= c_vals[i + 1] - 1e-9 for i in range(len(c_vals) - 1))

    if result["cards"].get("available", True):
        k_vals = [result["cards"]["total_over"][k] for k in ("1.5", "2.5", "3.5", "4.5", "5.5", "6.5")]
        assert all(k_vals[i] >= k_vals[i + 1] - 1e-9 for i in range(len(k_vals) - 1))


def test_predict_fixture_all_probabilities_in_valid_range(loaded):
    cli_module, models, bundle, fixture_id = loaded
    result = cli_module.predict_fixture(fixture_id, bundle, models)
    g = result["goals"]

    for market in (g["total_over"], g["home_over"], g["away_over"]):
        for p in market.values():
            assert 0.0 <= p <= 1.0


def test_predict_fixture_unknown_id_raises_clear_error(loaded):
    cli_module, models, bundle, _fixture_id = loaded
    with pytest.raises(cli_module.FixtureNotFoundError):
        cli_module.predict_fixture(-1, bundle, models)


def test_predict_fixture_json_is_serializable(loaded):
    import json

    cli_module, models, bundle, fixture_id = loaded
    result = cli_module.predict_fixture(fixture_id, bundle, models)
    serialized = json.dumps(result)
    assert json.loads(serialized) == result


def test_predict_fixture_works_for_a_genuinely_upcoming_unplayed_fixture(cli_module):
    """Fixture NS real (no jugado, ingerido por
    scripts/ingest_upcoming_fixtures.py) -- ejercita la inyeccion de fila
    sintetica en _build_feature_bundle. Si no hay ningun fixture NS de una
    liga v1 en la base (por ejemplo, en un clon fresco sin ingesta
    incremental corrida), el test se saltea en vez de fallar."""
    conn = duckdb.connect(str(DB_PATH), read_only=True)
    conn.execute("PRAGMA disable_progress_bar")
    row = conn.execute(
        "SELECT fixture_id FROM fixtures WHERE league_id = ANY(?) AND state_short_name='NS' "
        "ORDER BY starting_at LIMIT 1",
        [cli_module.V1_LEAGUE_IDS],
    ).fetchone()
    if row is None:
        conn.close()
        pytest.skip("no hay fixtures NS de ligas v1 en la base -- correr scripts/ingest_upcoming_fixtures.py primero")
    fixture_id = row[0]

    models = cli_module._load_artifacts()
    bundle = cli_module._build_feature_bundle(conn, query_fixture_ids=[fixture_id])
    conn.close()

    result = cli_module.predict_fixture(fixture_id, bundle, models)
    assert result["fixture_id"] == fixture_id
    _assert_sums_to_one(result["goals"]["1x2"], "1x2 (fixture NS)")
    # la fila sintetica no debe colapsar a los defaults neutros (1500/1500)
    # salvo que el equipo genuinamente no tenga historia -- al menos uno de
    # los dos lambdas deberia reflejar una fuerza de equipo real, no 0.
    assert result["goals"]["lambda_home"] > 0.0
    assert result["goals"]["lambda_away"] > 0.0


def test_predict_fixture_upcoming_fixture_does_not_change_a_past_fixture_prediction(cli_module):
    """Anti-fuga especifica de la inyeccion sintetica: pedir un fixture NS
    ademas de un fixture pasado en la MISMA corrida no debe cambiar la
    prediccion del fixture pasado (la fila sintetica del NS es
    cronologicamente la ultima, nada deberia leer su estado)."""
    conn = duckdb.connect(str(DB_PATH), read_only=True)
    conn.execute("PRAGMA disable_progress_bar")
    ns_row = conn.execute(
        "SELECT fixture_id FROM fixtures WHERE league_id = ANY(?) AND state_short_name='NS' LIMIT 1",
        [cli_module.V1_LEAGUE_IDS],
    ).fetchone()
    if ns_row is None:
        conn.close()
        pytest.skip("no hay fixtures NS de ligas v1 en la base")
    ns_fixture_id = ns_row[0]
    past_fixture_id = conn.execute(
        "SELECT fixture_id FROM fixtures WHERE league_id = ANY(?) AND home_goals IS NOT NULL "
        "ORDER BY starting_at DESC LIMIT 1",
        [cli_module.V1_LEAGUE_IDS],
    ).fetchone()[0]

    models = cli_module._load_artifacts()
    bundle_alone = cli_module._build_feature_bundle(conn, query_fixture_ids=[past_fixture_id])
    bundle_with_ns = cli_module._build_feature_bundle(conn, query_fixture_ids=[past_fixture_id, ns_fixture_id])
    conn.close()

    result_alone = cli_module.predict_fixture(past_fixture_id, bundle_alone, models)
    result_with_ns = cli_module.predict_fixture(past_fixture_id, bundle_with_ns, models)

    assert result_alone["goals"]["lambda_home"] == pytest.approx(result_with_ns["goals"]["lambda_home"], abs=1e-9)
    assert result_alone["goals"]["lambda_away"] == pytest.approx(result_with_ns["goals"]["lambda_away"], abs=1e-9)


def test_predict_fixture_champions_league_serves_corners_and_cards(cli_module):
    """Champions League (league_id=2): goles con la config propia de
    reports/22, y desde reports/54-55 tambien corners (booster DEDICADO
    `champions_league`, nunca el compartido de v1) y tarjetas (booster
    pool32 que ya incluye CL en su entrenamiento). El residual de goles
    sigue siendo DC-only para CL por diseño -- eso no cambia. Se saltea
    si no hay ningun fixture de CL en la base."""
    conn = duckdb.connect(str(DB_PATH), read_only=True)
    conn.execute("PRAGMA disable_progress_bar")
    row = conn.execute(
        "SELECT fixture_id FROM fixtures WHERE league_id = ? AND home_goals IS NOT NULL "
        "ORDER BY starting_at DESC LIMIT 1",
        [cli_module.CL_LEAGUE_ID],
    ).fetchone()
    if row is None:
        conn.close()
        pytest.skip("no hay fixtures de Champions League jugados en la base")
    fixture_id = row[0]

    models = cli_module._load_artifacts()
    bundle = cli_module._build_feature_bundle(conn, query_fixture_ids=[fixture_id])
    conn.close()

    result = cli_module.predict_fixture(fixture_id, bundle, models)
    assert result["league_id"] == cli_module.CL_LEAGUE_ID
    _assert_sums_to_one(result["goals"]["1x2"], "1x2 (Champions League)")

    assert result["corners"].get("available", True) is not False, result["corners"]
    over_9_5 = result["corners"]["total_over"]["9.5"]
    assert 0.0 < over_9_5 < 1.0

    assert result["cards"].get("available", True) is not False, result["cards"]
    over_3_5 = result["cards"]["total_over"]["3.5"]
    assert 0.0 < over_3_5 < 1.0
