from ingest.rate_limiter import RateLimiter


def test_before_request_does_not_sleep_when_entity_unknown():
    sleeps = []
    limiter = RateLimiter(sleeper=sleeps.append)
    limiter.before_request("fixtures")
    assert sleeps == []


def test_before_request_hard_stops_when_remaining_at_or_below_safety_margin():
    sleeps = []
    limiter = RateLimiter(safety_margin=0, clock=lambda: 0.0, sleeper=sleeps.append)
    limiter.update("fixtures", remaining=0, resets_in_seconds=10)
    limiter.before_request("fixtures")
    assert sleeps == [10]


def test_before_request_paces_proportionally_when_remaining_above_zero():
    clock_value = {"t": 0.0}
    sleeps = []
    limiter = RateLimiter(clock=lambda: clock_value["t"], sleeper=sleeps.append)
    limiter.update("fixtures", remaining=10, resets_in_seconds=100)  # min_interval = 10s
    limiter.before_request("fixtures")  # sin tiempo transcurrido desde update()
    assert sleeps == [10]


def test_before_request_does_not_sleep_when_elapsed_exceeds_min_interval():
    clock_value = {"t": 0.0}
    sleeps = []
    limiter = RateLimiter(clock=lambda: clock_value["t"], sleeper=sleeps.append)
    limiter.update("fixtures", remaining=10, resets_in_seconds=100)  # min_interval = 10s
    clock_value["t"] = 15.0
    limiter.before_request("fixtures")
    assert sleeps == []


def test_before_request_does_not_sleep_when_window_already_expired():
    clock_value = {"t": 0.0}
    sleeps = []
    limiter = RateLimiter(clock=lambda: clock_value["t"], sleeper=sleeps.append)
    limiter.update("fixtures", remaining=0, resets_in_seconds=10)
    clock_value["t"] = 20.0
    limiter.before_request("fixtures")
    assert sleeps == []


def test_safety_margin_reduces_effective_remaining():
    clock_value = {"t": 0.0}
    sleeps = []
    limiter = RateLimiter(safety_margin=5, clock=lambda: clock_value["t"], sleeper=sleeps.append)
    limiter.update("fixtures", remaining=5, resets_in_seconds=10)  # remaining efectivo = 0
    limiter.before_request("fixtures")
    assert sleeps == [10]


def test_entities_are_tracked_independently():
    clock_value = {"t": 0.0}
    sleeps = []
    limiter = RateLimiter(clock=lambda: clock_value["t"], sleeper=sleeps.append)
    limiter.update("fixtures", remaining=0, resets_in_seconds=10)
    limiter.update("teams", remaining=100, resets_in_seconds=3600)

    limiter.before_request("fixtures")  # remaining=0 -> hard stop, sin importar el estado de "teams"
    assert sleeps == [10]

    clock_value["t"] = 100.0  # ya paso el min_interval de "teams" (36s)
    limiter.before_request("teams")
    assert sleeps == [10]  # "teams" no agrega otro sleep -- su estado es independiente
