"""Strict recent-window lineup turnover features."""
from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import datetime

from features.build_lineup_features import FixtureRow, LineupQualityRow, LineupRow
from features.temporal_window import decay_weight, shrinkage_blend

TURNOVER_FEATURE_NAMES = ("lineup_turnover_ewm_5m", "lineup_turnover_vs_league", "turnover_vs_last", "lineup_turnover_span_days", "turnover_n_valid_history", "turnover_available")


@dataclass(frozen=True)
class TurnoverConfig:
    max_history: int = 5
    half_life_days: float = 60.0
    min_sample: float = 3.0
    prior_mean: float = 0.50


@dataclass(frozen=True)
class TurnoverFeatureRow:
    fixture_id: int
    league_id: int
    starting_at: datetime
    team_id: int
    lineup_turnover_ewm_5m: float | None
    lineup_turnover_vs_league: float | None
    turnover_vs_last: float | None
    lineup_turnover_span_days: float | None
    n_valid_history: int | None
    turnover_available: bool


def build_lineup_turnover_features(lineup_rows: list[LineupRow], quality_rows: list[LineupQualityRow], fixture_rows: list[FixtureRow], config: TurnoverConfig = TurnoverConfig()) -> list[TurnoverFeatureRow]:
    if config.max_history != 5:
        raise ValueError("lineup turnover window is fixed at five fixtures")
    starters: dict[tuple[int, int], set[int]] = defaultdict(set)
    for r in lineup_rows:
        if r.type_id == 11:
            starters[r.fixture_id, r.team_id].add(r.player_id)
    quality = {(q.fixture_id, q.team_id): q for q in quality_rows}
    fixtures = sorted(fixture_rows, key=lambda f: (f.starting_at, f.fixture_id))
    history: dict[int, deque[tuple[datetime, bool, frozenset[int], float | None]]] = {}
    league_sum: dict[int, float] = defaultdict(float)
    league_count: dict[int, int] = defaultdict(int)
    output: list[TurnoverFeatureRow] = []
    i = 0
    while i < len(fixtures):
        j = i + 1
        while j < len(fixtures) and fixtures[j].starting_at == fixtures[i].starting_at:
            j += 1
        batch = fixtures[i:j]
        for f in batch:
            for team_id, opp_id in ((f.home_team_id, f.away_team_id), (f.away_team_id, f.home_team_id)):
                q = quality.get((f.fixture_id, team_id))
                valid = bool(q and q.lineup_confirmed_valid and len(starters[f.fixture_id, team_id]) == 11)
                hist = history.setdefault(team_id, deque(maxlen=5))
                # Updated only after the entire timestamp batch: every fixture
                # in the batch sees the same strictly prior league mean.
                league_prior = league_sum[f.league_id] / league_count[f.league_id] if league_count[f.league_id] else config.prior_mean
                if not valid:
                    output.append(TurnoverFeatureRow(f.fixture_id, f.league_id, f.starting_at, team_id, None, None, None, None, None, False))
                    continue
                usable = [(ts, val) for ts, ok, _, val in hist if ok and val is not None]
                weights = [decay_weight(max(0.0, (f.starting_at-ts).total_seconds()/86400), config.half_life_days) for ts, _ in usable]
                sw = sum(weights)
                mean = sum(w*v for w, (_, v) in zip(weights, usable))/sw if sw else None
                neff = sw*sw/sum(w*w for w in weights) if sw else 0.0
                blend = shrinkage_blend(neff, mean, league_prior, config.min_sample)
                previous = hist[-1] if hist else None
                # Invalid immediate predecessor deliberately yields None; never search backward.
                vs_last = None
                if previous is not None and previous[1]:
                    vs_last = 1.0 - len(previous[2] & starters[f.fixture_id, team_id])/11.0
                span = float((usable[-1][0] - usable[0][0]).total_seconds()/86400) if len(usable) > 1 else (0.0 if usable else None)
                output.append(TurnoverFeatureRow(f.fixture_id, f.league_id, f.starting_at, team_id, blend if usable else league_prior, (blend if usable else league_prior)-league_prior, vs_last, span, len(usable), True))
        # Turnover is the fraction of starters changed from immediately previous fixture.
        batch_league_values: list[tuple[int, float]] = []
        for f in batch:
            for team_id in (f.home_team_id, f.away_team_id):
                q = quality.get((f.fixture_id, team_id))
                valid = bool(q and q.lineup_confirmed_valid and len(starters[f.fixture_id, team_id]) == 11)
                hist = history.setdefault(team_id, deque(maxlen=5))
                value = None
                if valid and hist and hist[-1][1]:
                    value = 1.0 - len(hist[-1][2] & starters[f.fixture_id, team_id])/11.0
                hist.append((f.starting_at, valid, frozenset(starters[f.fixture_id, team_id]) if valid else frozenset(), value))
                # Defer league updates until all same-timestamp fixtures have
                # been queued (second pass below).
                if value is not None:
                    batch_league_values.append((f.league_id, value))
        for league_id, value in batch_league_values:
            league_sum[league_id] += value
            league_count[league_id] += 1
        i = j
    return output
