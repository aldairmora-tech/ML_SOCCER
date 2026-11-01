"""Chronological league-level availability gate for explicit statistics."""
from __future__ import annotations

from bisect import bisect_left
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta


@dataclass(frozen=True)
class CoverageConfig:
    days: int = 730
    min_days_coverage: float = 0.80
    recent_matches: int = 20
    min_recent_coverage: float = 0.70


@dataclass(frozen=True)
class CoverageIndex:
    # league_id -> chronological (timestamp, covered-both-sides)
    by_league: dict[int, tuple[tuple[datetime, bool], ...]]
    _timestamps: dict[int, tuple[datetime, ...]] = field(init=False, repr=False, compare=False)
    _covered_prefix: dict[int, tuple[int, ...]] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        timestamps: dict[int, tuple[datetime, ...]] = {}
        prefixes: dict[int, tuple[int, ...]] = {}
        for league_id, rows in self.by_league.items():
            ts = tuple(row[0] for row in rows)
            prefix = [0]
            for _, covered in rows:
                prefix.append(prefix[-1] + int(covered))
            timestamps[league_id] = ts
            prefixes[league_id] = tuple(prefix)
        object.__setattr__(self, "_timestamps", timestamps)
        object.__setattr__(self, "_covered_prefix", prefixes)

    @classmethod
    def from_connection(cls, conn, type_id: int) -> "CoverageIndex":
        rows = conn.execute("""
            SELECT f.league_id, f.starting_at,
                   (hs.value IS NOT NULL AND hs.value_source = 'explicit' AND
                    aws.value IS NOT NULL AND aws.value_source = 'explicit') AS covered
            FROM fixtures f
            LEFT JOIN fixture_statistics hs ON hs.fixture_id=f.fixture_id AND hs.type_id=? AND hs.location='home'
            LEFT JOIN fixture_statistics aws ON aws.fixture_id=f.fixture_id AND aws.type_id=? AND aws.location='away'
            WHERE f.starting_at IS NOT NULL
              AND f.state_short_name IN ('FT','AET','FT_PEN','FTP')
            ORDER BY f.league_id, f.starting_at, f.fixture_id
        """, [type_id, type_id]).fetchall()
        grouped: dict[int, list[tuple[datetime, bool]]] = defaultdict(list)
        for league_id, timestamp, covered in rows:
            grouped[league_id].append((timestamp, bool(covered)))
        return cls({lid: tuple(values) for lid, values in grouped.items()})


def is_stat_enabled_for_league(index: CoverageIndex, league_id: int, as_of: datetime, config: CoverageConfig = CoverageConfig()) -> bool:
    timestamps = index._timestamps.get(league_id, ())
    prefix = index._covered_prefix.get(league_id, (0,))
    prior_end = bisect_left(timestamps, as_of)  # strictly earlier, including timestamp batches
    days_start = bisect_left(timestamps, as_of - timedelta(days=config.days))
    days_n = prior_end - days_start
    recent_start = max(0, prior_end - config.recent_matches)
    recent_n = prior_end - recent_start
    # Both windows need observations; sparse/new leagues fail closed.
    if days_n == 0 or recent_n == 0:
        return False
    days_covered = prefix[prior_end] - prefix[days_start]
    recent_covered = prefix[prior_end] - prefix[recent_start]
    return (
        days_covered / days_n >= config.min_days_coverage
        and recent_covered / recent_n >= config.min_recent_coverage
    )
