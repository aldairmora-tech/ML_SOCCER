from datetime import datetime, timedelta, timezone

import pytest

from ingest.budget import BudgetExceededError, BudgetGuard


def test_record_call_increments_counter():
    guard = BudgetGuard(max_calls=10, trial_ends_at=datetime.now(timezone.utc) + timedelta(days=1))
    guard.record_call()
    guard.record_call()
    assert guard.calls_made == 2


def test_check_calls_raises_once_limit_is_reached():
    guard = BudgetGuard(max_calls=2, trial_ends_at=datetime.now(timezone.utc) + timedelta(days=1))
    guard.record_call()
    guard.record_call()
    with pytest.raises(BudgetExceededError):
        guard.check_calls()


def test_check_calls_does_not_raise_below_limit():
    guard = BudgetGuard(max_calls=2, trial_ends_at=datetime.now(timezone.utc) + timedelta(days=1))
    guard.record_call()
    guard.check_calls()  # no debe lanzar, 1 < 2


def test_check_time_raises_within_safety_margin():
    now = datetime(2026, 9, 19, 20, 0, 0, tzinfo=timezone.utc)
    trial_end = datetime(2026, 9, 19, 20, 20, 0, tzinfo=timezone.utc)  # 20 min de distancia
    guard = BudgetGuard(max_calls=1000, trial_ends_at=trial_end, safety_margin_minutes=30, clock=lambda: now)
    with pytest.raises(BudgetExceededError):
        guard.check_time()


def test_check_time_does_not_raise_outside_safety_margin():
    now = datetime(2026, 9, 19, 10, 0, 0, tzinfo=timezone.utc)
    trial_end = datetime(2026, 9, 19, 20, 36, 0, tzinfo=timezone.utc)
    guard = BudgetGuard(max_calls=1000, trial_ends_at=trial_end, safety_margin_minutes=30, clock=lambda: now)
    guard.check_time()  # no debe lanzar
