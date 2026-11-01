import json
from datetime import date, datetime, timezone

from scripts.prediction_archive import archive_predictions, latest_pre_kickoff
from scripts.settle_archived_predictions import pending_forecasts, save_settlement, write_daily_summary


DAY = date(2026, 10, 20)


def prediction(p_home=0.6):
    return {
        "fixture_id": 123, "home_team_id": 10, "away_team_id": 20,
        "home": "Local", "away": "Visitante", "league": "Liga",
        "kickoff_local": "2026-10-20T10:00:00-05:00",
        "goals": {"1x2": {"home": p_home, "draw": 0.2, "away": 0.8 - p_home},
                  "total_over": {"2.5": 0.55}, "btts": {"yes": 0.51}},
        "corners": {"total_over": {"8.5": 0.6}},
        "cards": {"total_over": {"4.5": 0.7}},
    }


def fixture(state="FT", with_stats=True):
    x = {"id": 123, "state": {"short_name": state},
         "scores": [{"description": "CURRENT", "score": {"participant": "home", "goals": 2}},
                    {"description": "CURRENT", "score": {"participant": "away", "goals": 1}}],
         "statistics": [],
         "events": [{"type_id": 14, "minute": 10, "participant_id": 10, "player_name": "A"},
                    {"type_id": 14, "minute": 20, "participant_id": 10, "player_name": "B"},
                    {"type_id": 14, "minute": 30, "participant_id": 20, "player_name": "C"},
                    {"type_id": 19, "minute": 40, "participant_id": 10, "player_name": "D"},
                    {"type_id": 19, "minute": 50, "participant_id": 20, "player_name": "E"}]}
    if with_stats:
        x["statistics"] = [{"type_id": 34, "location": side, "data": {"value": count}}
                           for side, count in (("home", 5), ("away", 4))]
    return x


def test_archive_is_immutable_and_selects_last_pre_kickoff(tmp_path):
    root = tmp_path / "archive"
    first = datetime(2026, 10, 20, 12, 0, tzinfo=timezone.utc)
    second = datetime(2026, 10, 20, 14, 55, tzinfo=timezone.utc)
    assert len(archive_predictions(DAY, [prediction()], captured_at=first, archive_root=root)) == 1
    assert archive_predictions(DAY, [prediction()], captured_at=second, archive_root=root) == []
    assert len(archive_predictions(DAY, [prediction(0.5)], captured_at=second, archive_root=root)) == 1
    assert archive_predictions(DAY, [prediction(0.4)],
                               captured_at=datetime(2026, 10, 20, 15, 0, tzinfo=timezone.utc),
                               archive_root=root) == []
    folder = root / DAY.isoformat() / "123"
    assert len(list(folder.glob("*.json"))) == 2
    assert latest_pre_kickoff(folder)["prediction"]["goals"]["1x2"]["home"] == 0.5


def test_automatic_settlement_waits_for_complete_feed_and_keeps_cutoff(tmp_path):
    archive_root = tmp_path / "archive"
    settled_root = tmp_path / "settled"
    archive_predictions(DAY, [prediction()],
                        captured_at=datetime(2026, 10, 20, 14, 55, tzinfo=timezone.utc),
                        archive_root=archive_root)
    assert pending_forecasts(archive_root, settled_root,
                             datetime(2026, 10, 20, 14, 59, tzinfo=timezone.utc)) == []
    pending = pending_forecasts(archive_root, settled_root,
                                datetime(2026, 10, 20, 17, 0, tzinfo=timezone.utc))
    assert len(pending) == 1
    day, archived = pending[0]
    assert save_settlement(day, archived, fixture(state="LIVE"), settled_root) is None
    assert save_settlement(day, archived, fixture(with_stats=False), settled_root) is None
    path = save_settlement(day, archived, fixture(), settled_root)
    assert path is not None
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["forecast_captured_at_utc"] == archived["captured_at_utc"]
    assert saved["result"]["settlement"]["1x2"]["correct"]
    assert saved["result"]["actual"]["home_cards"] == 1
    assert pending_forecasts(archive_root, settled_root,
                             datetime(2026, 10, 20, 18, 0, tzinfo=timezone.utc)) == []
    assert save_settlement(day, archived, fixture(), settled_root) == path
    report = write_daily_summary(day, settled_root, tmp_path)
    assert "1/1" in report.read_text(encoding="utf-8")


def test_extra_time_uses_regulation_score_and_skips_corners(tmp_path):
    root = tmp_path / "archive"
    archived_path = archive_predictions(
        DAY, [prediction()],
        captured_at=datetime(2026, 10, 20, 14, 55, tzinfo=timezone.utc),
        archive_root=root,
    )[0]
    archived = json.loads(archived_path.read_text(encoding="utf-8"))
    match = fixture(state="AET")
    match["scores"] = [
        {"description": "CURRENT", "score": {"participant": "home", "goals": 3}},
        {"description": "CURRENT", "score": {"participant": "away", "goals": 1}},
        {"description": "1ST_HALF", "score": {"participant": "home", "goals": 1}},
        {"description": "2ND_HALF", "score": {"participant": "home", "goals": 1}},
        {"description": "1ST_HALF", "score": {"participant": "away", "goals": 1}},
        {"description": "2ND_HALF", "score": {"participant": "away", "goals": 0}},
    ]
    path = save_settlement(DAY.isoformat(), archived, match, tmp_path / "settled")
    assert path is not None
    row = json.loads(path.read_text(encoding="utf-8"))["result"]
    assert row["actual"]["home_goals"] == 2
    assert "home_corners" not in row["actual"]
