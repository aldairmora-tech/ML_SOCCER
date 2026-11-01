import pytest

from backtest.dual_reporting import MissingDualReportError, report_metrics_full_and_clean


def test_reports_both_full_and_clean_keys():
    fixture_ids = [1, 2, 3]
    target_uncertain = {1: False, 2: True, 3: False}
    result = report_metrics_full_and_clean(fixture_ids, target_uncertain, metric_fn=lambda ids: len(ids))
    assert result == {"full": 3, "clean": 2}


def test_clean_subset_excludes_target_uncertain_fixtures():
    fixture_ids = [10, 20, 30]
    target_uncertain = {10: True, 20: True, 30: False}
    result = report_metrics_full_and_clean(fixture_ids, target_uncertain, metric_fn=lambda ids: sorted(ids))
    assert result["full"] == [10, 20, 30]
    assert result["clean"] == [30]


def test_fixtures_missing_from_the_flag_map_are_treated_as_not_uncertain():
    fixture_ids = [1, 2]
    result = report_metrics_full_and_clean(fixture_ids, {}, metric_fn=lambda ids: sorted(ids))
    assert result["clean"] == [1, 2]


def test_assert_dual_metrics_reported_raises_when_either_side_missing():
    with pytest.raises(MissingDualReportError):
        from backtest.dual_reporting import assert_dual_metrics_reported

        assert_dual_metrics_reported({"full": 1.0})

    with pytest.raises(MissingDualReportError):
        from backtest.dual_reporting import assert_dual_metrics_reported

        assert_dual_metrics_reported({"clean": 1.0})


def test_assert_dual_metrics_reported_passes_when_both_present():
    from backtest.dual_reporting import assert_dual_metrics_reported

    assert_dual_metrics_reported({"full": 1.0, "clean": 0.9})  # no debe lanzar
