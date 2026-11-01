from ingest.flags import is_second_leg, neutral_venue


def test_is_second_leg_true_when_leg_matches_total_and_has_aggregate():
    fixture = {"aggregate_id": 123, "leg": "2/2"}
    assert is_second_leg(fixture) is True


def test_is_second_leg_false_for_first_leg():
    fixture = {"aggregate_id": 123, "leg": "1/2"}
    assert is_second_leg(fixture) is False


def test_is_second_leg_false_without_aggregate_id():
    fixture = {"aggregate_id": None, "leg": "2/2"}
    assert is_second_leg(fixture) is False


def test_is_second_leg_false_without_leg_field():
    fixture = {"aggregate_id": 123, "leg": None}
    assert is_second_leg(fixture) is False


def test_neutral_venue_true_when_different():
    fixture = {"venue_id": 500}
    assert neutral_venue(fixture, home_team_venue_id=214) is True


def test_neutral_venue_false_when_same():
    fixture = {"venue_id": 214}
    assert neutral_venue(fixture, home_team_venue_id=214) is False


def test_neutral_venue_unknown_when_fixture_venue_missing():
    fixture = {"venue_id": None}
    assert neutral_venue(fixture, home_team_venue_id=214) is None


def test_neutral_venue_unknown_when_home_team_venue_missing():
    fixture = {"venue_id": 500}
    assert neutral_venue(fixture, home_team_venue_id=None) is None
