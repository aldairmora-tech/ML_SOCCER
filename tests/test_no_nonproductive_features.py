from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
FORBIDDEN_TERMS = ("matchfacts", "predictedlineups", "weatherreport")
GUARDED_DIRS = ("features", "models")


def test_no_production_code_references_trial_only_includes():
    violations = []
    for dirname in GUARDED_DIRS:
        guarded_dir = REPO_ROOT / dirname
        if not guarded_dir.exists():
            continue
        for path in guarded_dir.rglob("*.py"):
            text = path.read_text(encoding="utf-8").lower()
            for term in FORBIDDEN_TERMS:
                if term in text:
                    violations.append(f"{path.relative_to(REPO_ROOT)} references '{term}'")
    assert not violations, (
        "matchfacts/predictedlineups/weatherreport son endpoints de cortesia del trial "
        "(ver reports/01_suscripcion.md) y estan prohibidos en features de produccion:\n"
        + "\n".join(violations)
    )
