"""Leakage-safe starting XI features built from confirmed historical lineups."""
from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import datetime

from features.temporal_window import decay_weight, shrinkage_blend

XI_FEATURE_NAMES = ("xi_continuity", "xi_delta", "xi_effective_sample", "xi_n_valid", "xi_attenuation", "xi_usual_absent_weight", "xi_new_starters_count", "xi_available")


@dataclass(frozen=True)
class LineupRow:
    fixture_id: int
    team_id: int
    player_id: int
    type_id: int | None
    minutes_played: int | None


@dataclass(frozen=True)
class LineupQualityRow:
    fixture_id: int
    team_id: int
    n_starters: int
    n_distinct_starters: int
    n_starters_with_minutes: int
    lineup_confirmed_valid: bool


@dataclass(frozen=True)
class FixtureRow:
    fixture_id: int
    league_id: int
    season_id: int | None
    starting_at: datetime
    home_team_id: int
    away_team_id: int


@dataclass(frozen=True)
class XIConfig:
    max_history: int = 10
    half_life_days: float = 60.0
    min_sample: float = 3.0
    prior_mean: float = 0.50


@dataclass(frozen=True)
class XIFeatureRow:
    fixture_id: int
    league_id: int
    starting_at: datetime
    team_id: int
    xi_continuity: float | None
    xi_delta: float | None
    xi_effective_sample: float | None
    xi_n_valid: int | None
    xi_attenuation: float | None
    xi_usual_absent_weight: float | None
    xi_new_starters_count: int | None
    xi_available: bool


def load_lineup_inputs(conn) -> tuple[list[LineupRow], list[LineupQualityRow], list[FixtureRow]]:
    lineup_rows = [LineupRow(*r) for r in conn.execute(
        "SELECT fixture_id, team_id, player_id, type_id, minutes_played FROM lineups WHERE player_id IS NOT NULL"
    ).fetchall()]
    quality_rows = [LineupQualityRow(*r) for r in conn.execute(
        "SELECT fixture_id, team_id, n_starters, n_distinct_starters, n_starters_with_minutes, lineup_confirmed_valid FROM lineup_quality"
    ).fetchall()]
    fixture_rows = [FixtureRow(*r) for r in conn.execute(
        "SELECT fixture_id, league_id, season_id, starting_at, home_team_id, away_team_id FROM fixtures WHERE home_team_id IS NOT NULL AND away_team_id IS NOT NULL AND starting_at IS NOT NULL"
    ).fetchall()]
    return lineup_rows, quality_rows, fixture_rows


def build_xi_features(lineup_rows: list[LineupRow], quality_rows: list[LineupQualityRow], fixture_rows: list[FixtureRow], config: XIConfig = XIConfig()) -> list[XIFeatureRow]:
    if config.max_history <= 0 or config.half_life_days <= 0:
        raise ValueError("XIConfig max_history y half_life_days deben ser positivos")
    players: dict[tuple[int, int], set[int]] = defaultdict(set)
    minutes: dict[tuple[int, int, int], float | None] = {}
    for r in lineup_rows:
        if r.type_id == 11:
            players[r.fixture_id, r.team_id].add(r.player_id)
            minutes[r.fixture_id, r.team_id, r.player_id] = float(r.minutes_played) if r.minutes_played is not None else None
    quality = {(q.fixture_id, q.team_id): q for q in quality_rows}
    fixtures = sorted(fixture_rows, key=lambda f: (f.starting_at, f.fixture_id))
    history: dict[int, deque[tuple[datetime, bool, frozenset[int], int]]] = {}
    out: list[XIFeatureRow] = []
    i = 0
    while i < len(fixtures):
        j = i + 1
        while j < len(fixtures) and fixtures[j].starting_at == fixtures[i].starting_at:
            j += 1
        batch = fixtures[i:j]
        for f in batch:
            for team_id in (f.home_team_id, f.away_team_id):
                hist = history.setdefault(team_id, deque(maxlen=config.max_history))
                valid_now = quality.get((f.fixture_id, team_id))
                valid_now = bool(valid_now and valid_now.lineup_confirmed_valid and len(players[f.fixture_id, team_id]) == 11)
                valid_hist = [x for x in hist if x[1]]
                if not valid_now:
                    out.append(XIFeatureRow(f.fixture_id, f.league_id, f.starting_at, team_id, None, None, None, None, None, None, None, False))
                    continue
                sw = sw2 = 0.0
                for ts, _, _, _ in valid_hist:
                    w = decay_weight(max(0.0, (f.starting_at - ts).total_seconds() / 86400), config.half_life_days)
                    sw += w
                    sw2 += w * w
                n_eff = sw * sw / sw2 if sw2 else 0.0
                players_seen = {p for _, _, xi, _ in valid_hist for p in xi}
                weighted: dict[int, float] = {}
                for p in players_seen:
                    observations = [(ts, fid) for ts, _, xi, fid in valid_hist if p in xi]
                    starter_rate = sum(decay_weight(max(0.0, (f.starting_at-ts).total_seconds()/86400), config.half_life_days) for ts, _ in observations) / sw if sw else None
                    s_p = shrinkage_blend(n_eff, starter_rate, config.prior_mean, config.min_sample)
                    minute_obs = [(ts, fid, minutes[(fid, team_id, p)]) for ts, fid in observations if (fid, team_id, p) in minutes and minutes[(fid, team_id, p)] is not None]
                    if minute_obs:
                        minute_weights = [decay_weight(max(0.0, (f.starting_at-ts).total_seconds()/86400), config.half_life_days) for ts, _, _ in minute_obs]
                        minute_rate = sum(w * min(float(m)/90.0, 1.0) for w, (_, _, m) in zip(minute_weights, minute_obs)) / sum(minute_weights)
                        minute_neff = sum(minute_weights) ** 2 / sum(w * w for w in minute_weights)
                        m_p = shrinkage_blend(minute_neff, minute_rate, config.prior_mean, config.min_sample)
                    else:
                        m_p = s_p
                    weighted[p] = (s_p + m_p) / 2.0
                habitual = set(sorted(players_seen, key=lambda p: (-weighted[p], p))[:11])
                n_team = len(hist)
                n_valid = len(valid_hist)
                attenuation = min(n_team / 5.0, 1.0) * min(n_valid / 5.0, 1.0)
                current_xi = players[f.fixture_id, team_id]
                current_weight = sum(weighted.get(p, config.prior_mean) for p in current_xi)
                usual_weight = sum(weighted[p] for p in habitual)
                xi_delta = ((current_weight - usual_weight) / 11.0) * attenuation
                continuity = current_weight / 11.0
                absent_weight = sum(weighted[p] for p in habitual - current_xi)
                new_starters = sum(p not in players_seen for p in current_xi)
                out.append(XIFeatureRow(f.fixture_id, f.league_id, f.starting_at, team_id, continuity, xi_delta, n_eff, n_valid, attenuation, absent_weight, new_starters, True))
        # Queue every fixture (including invalid lineups) only after all equal-time rows are computed.
        for f in batch:
            for team_id in (f.home_team_id, f.away_team_id):
                q = quality.get((f.fixture_id, team_id))
                valid = bool(q and q.lineup_confirmed_valid and len(players[f.fixture_id, team_id]) == 11)
                history.setdefault(team_id, deque(maxlen=config.max_history)).append((f.starting_at, valid, frozenset(players[f.fixture_id, team_id]) if valid else frozenset(), f.fixture_id))
        i = j
    return out
