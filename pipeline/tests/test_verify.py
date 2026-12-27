"""Tests for offline and live integrity verification."""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

from fantasynfl.config import Config
from fantasynfl.db import connect, init_db
from fantasynfl.models import Matchup, RosterPlayer, Team, WeekInfo, WeekRoster
from fantasynfl.verify import verify_live, verify_offline


def _make_config(db_path: Path) -> Config:
    return Config(league_id="1", espn_s2="x", swid="y", seasons=(2026,), db_path=db_path)


def _seed_db(conn) -> None:
    init_db(conn)
    conn.execute(
        "INSERT INTO seasons (id, year, league_id, settings_json, created_at, status) "
        "VALUES (1, 2026, '1', '{\"playoff\":{\"regular_season_weeks\":14}}', '2026', 'active')"
    )
    conn.execute(
        "INSERT INTO teams (id, season_id, espn_team_id, name, abbrev, owner_name, color, "
        "standing, final_standing, wins, losses, ties, points_for, points_against) "
        "VALUES (1, 1, 10, 'A', 'A', 'OA', '#fff', 1, NULL, 1, 0, 0, 100.0, 80.0)"
    )
    conn.execute(
        "INSERT INTO teams (id, season_id, espn_team_id, name, abbrev, owner_name, color, "
        "standing, final_standing, wins, losses, ties, points_for, points_against) "
        "VALUES (2, 1, 20, 'B', 'B', 'OB', '#000', 2, NULL, 0, 1, 0, 80.0, 100.0)"
    )
    conn.execute(
        "INSERT INTO weeks (id, season_id, week_num, label, is_playoff, finalized) "
        "VALUES (1, 1, 1, 'Week 1', 0, 1)"
    )
    conn.execute(
        "INSERT INTO matchups (week_id, home_team_id, away_team_id, home_score, away_score, "
        "winner_team_id, is_playoff) VALUES (1, 1, 2, 100.0, 80.0, 1, 0)"
    )
    conn.execute(
        "INSERT INTO rosters (week_id, team_id, espn_player_id, player_name, position, "
        "nfl_team, lineup_slot, points) VALUES (1, 1, 1, 'P1', 'QB', 'KC', 'QB', 100.0)"
    )
    conn.execute(
        "INSERT INTO rosters (week_id, team_id, espn_player_id, player_name, position, "
        "nfl_team, lineup_slot, points) VALUES (1, 2, 2, 'P2', 'QB', 'KC', 'QB', 80.0)"
    )
    conn.execute(
        "INSERT INTO playoff_snapshots (season_id, week_num, team_id, wins, losses, ties, "
        "points_for, points_against, playoff_seed, playoff_odds) "
        "VALUES (1, 1, 1, 1, 0, 0, 100.0, 80.0, 1, 1.0)"
    )
    conn.execute(
        "INSERT INTO playoff_snapshots (season_id, week_num, team_id, wins, losses, ties, "
        "points_for, points_against, playoff_seed, playoff_odds) "
        "VALUES (1, 1, 2, 0, 1, 0, 80.0, 100.0, 2, 0.0)"
    )
    conn.commit()


def test_verify_offline_clean():
    d = tempfile.mkdtemp()
    try:
        db = Path(d) / "t.db"
        conn = connect(db)
        _seed_db(conn)
        report = verify_offline(conn)
        assert report.ok
        assert not report.warnings
        conn.close()
    finally:
        shutil.rmtree(d)


def test_verify_offline_detects_missing_week_and_snapshot_mismatch():
    d = tempfile.mkdtemp()
    try:
        db = Path(d) / "t.db"
        conn = connect(db)
        _seed_db(conn)
        conn.execute(
            "INSERT INTO weeks (id, season_id, week_num, label, is_playoff, finalized) "
            "VALUES (3, 1, 3, 'Week 3', 0, 0)"
        )
        conn.execute("UPDATE playoff_snapshots SET wins = 5 WHERE team_id = 1")
        conn.commit()
        report = verify_offline(conn)
        assert not report.ok
        assert any("missing week" in e for e in report.errors)
        assert any("!= snapshot" in e for e in report.errors)
        conn.close()
    finally:
        shutil.rmtree(d)


class _FakeClient:
    def __init__(self, home_score: float, starter_pts: float):
        self._home_score = home_score
        self._starter_pts = starter_pts

    def current_week(self) -> int:
        return 2

    def fetch_teams(self):
        teams = [
            Team(
                10,
                "A",
                "A",
                "OA",
                "#fff",
                standing=1,
                wins=1,
                losses=0,
                ties=0,
                points_for=self._home_score,
                points_against=80.0,
            ),
            Team(
                20,
                "B",
                "B",
                "OB",
                "#000",
                standing=2,
                wins=0,
                losses=1,
                ties=0,
                points_for=80.0,
                points_against=self._home_score,
            ),
        ]
        return teams, []

    def fetch_week(self, week_num: int):
        if week_num != 1:
            return None
        return (
            WeekInfo(1, "Week 1", None, None, False),
            [Matchup(1, 10, 20, self._home_score, 80.0, False, "NONE")],
            [
                WeekRoster(1, 10, [RosterPlayer(1, "P1", "QB", "KC", "QB", self._starter_pts)]),
                WeekRoster(1, 20, [RosterPlayer(2, "P2", "QB", "KC", "QB", 80.0)]),
            ],
        )


def test_verify_live_downgrades_espn_confirmed_adjustment_to_info():
    d = tempfile.mkdtemp()
    try:
        db = Path(d) / "t.db"
        conn = connect(db)
        _seed_db(conn)
        # Simulate commissioner score adjustment matching ESPN (box=100, starters=76.1).
        conn.execute("UPDATE rosters SET points = 76.1 WHERE team_id = 1")
        conn.commit()
        report = verify_live(
            conn,
            _make_config(db),
            client_factory=lambda _year: _FakeClient(home_score=100.0, starter_pts=76.1),
        )
        assert report.ok
        assert not report.warnings
        assert any("ESPN-confirmed score adjustment" in m for m in report.info)
        conn.close()
    finally:
        shutil.rmtree(d)


def test_verify_live_fails_on_stale_finalized_week_scores():
    d = tempfile.mkdtemp()
    try:
        db = Path(d) / "t.db"
        conn = connect(db)
        _seed_db(conn)
        report = verify_live(
            conn,
            _make_config(db),
            client_factory=lambda _year: _FakeClient(home_score=112.5, starter_pts=112.5),
        )
        assert not report.ok
        assert any("matchup mismatch vs ESPN" in e for e in report.errors)
        conn.close()
    finally:
        shutil.rmtree(d)
