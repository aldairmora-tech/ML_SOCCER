from pathlib import Path

from ingest.checkpoint import Checkpoint


def test_unit_not_done_initially(tmp_path: Path):
    checkpoint = Checkpoint(tmp_path / "checkpoint.json")
    assert checkpoint.is_done("league:8/season:2024") is False


def test_mark_done_persists_across_instances(tmp_path: Path):
    path = tmp_path / "checkpoint.json"
    checkpoint = Checkpoint(path)
    checkpoint.mark_done("league:8/season:2024")

    reloaded = Checkpoint(path)
    assert reloaded.is_done("league:8/season:2024") is True


def test_mark_done_does_not_affect_other_units(tmp_path: Path):
    checkpoint = Checkpoint(tmp_path / "checkpoint.json")
    checkpoint.mark_done("league:8/season:2024")
    assert checkpoint.is_done("league:8/season:2023") is False
