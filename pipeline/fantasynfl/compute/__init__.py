"""Orchestrates all compute modules against the database for a season."""

from __future__ import annotations

import logging
import sqlite3

from .awards import compute_awards
from .coach import compute_coach_ratings, store_coach_ratings
from .elo import INITIAL, compute_elo
from .loaders import (
    load_games,
    load_rosters,
    load_scheduled_matchups,
    load_team_ids,
    load_team_official_stats,
)
from .luck import compute_luck
from .owner_elo import compute_owner_elo_all
from .players import compute_players
from .playoffs import (
    ScenarioRow,
    compute_standings,
    rank_standings,
    simulate_week,
    store_playoff_scenarios,
)
from .predict import predict_games
from .records import compute_records
from .sos import compute_sos
from .trades import compute_trades, store_trades
from .transactions import store_derived_transactions
from .waiver import compute_waiver_impact, store_waiver_impact

log = logging.getLogger("fantasynfl.compute")

__all__ = [
    "compute_all",
    "compute_owner_elo_all",
    "compute_players",
    "load_games",
    "load_team_ids",
    "predict_games",
]


def _team_names(conn: sqlite3.Connection, season_id: int) -> dict[int, str]:
    rows = conn.execute("SELECT id, name FROM teams WHERE season_id = ?", (season_id,)).fetchall()
    return {r["id"]: r["name"] for r in rows}


def _week_ids(conn: sqlite3.Connection, season_id: int) -> dict[int, int]:
    rows = conn.execute(
        "SELECT week_num, id FROM weeks WHERE season_id = ?", (season_id,)
    ).fetchall()
    return {r["week_num"]: r["id"] for r in rows}


def _top_players(conn: sqlite3.Connection, season_id: int) -> dict[int, tuple[str, int, float]]:
    sql = """
    SELECT w.week_num AS week_num, r.player_name AS name, r.team_id AS team_id, r.points AS points
    FROM rosters r
    JOIN weeks w ON w.id = r.week_id
    WHERE w.season_id = ?
    """
    best: dict[int, tuple[str, int, float]] = {}
    for r in conn.execute(sql, (season_id,)).fetchall():
        cur = best.get(r["week_num"])
        if cur is None or r["points"] > cur[2]:
            best[r["week_num"]] = (r["name"], r["team_id"], r["points"])
    return best


def compute_all(
    conn: sqlite3.Connection,
    season_id: int,
    n_playoff: int = 6,
    sims: int = 1000,
    median_scoring: bool = False,
) -> None:
    games = load_games(conn, season_id)
    team_ids = load_team_ids(conn, season_id)
    if not games or not team_ids:
        return

    names = _team_names(conn, season_id)
    week_ids = _week_ids(conn, season_id)
    weeks = sorted({g.week_num for g in games})
    regular_weeks = sorted({g.week_num for g in games if not g.is_playoff})
    scheduled = load_scheduled_matchups(conn, season_id)
    official_teams = load_team_official_stats(conn, season_id)
    latest_reg = regular_weeks[-1] if regular_weeks else None

    # --- Elo ---
    _, snapshots = compute_elo(games, team_ids)
    conn.executemany(
        "INSERT OR REPLACE INTO elo_ratings (season_id, team_id, week_num, rating) "
        "VALUES (?, ?, ?, ?)",
        [(season_id, t, w, snapshots[(t, w)]) for (t, w) in snapshots],
    )
    elo_before: dict[tuple[int, int], float] = {}
    for i, w in enumerate(weeks):
        prev = weeks[i - 1] if i > 0 else None
        for t in team_ids:
            elo_before[(t, w)] = snapshots[(t, prev)] if prev is not None else INITIAL

    # --- Luck ---
    luck_rows = compute_luck(games, team_ids)
    conn.execute("DELETE FROM luck WHERE season_id = ?", (season_id,))
    conn.executemany(
        "INSERT OR REPLACE INTO luck (season_id, team_id, week_num, actual_wins, expected_wins, "
        "luck_score) VALUES (?, ?, ?, ?, ?, ?)",
        [
            (season_id, r.team_id, r.week_num, r.actual_wins, r.expected_wins, r.luck_score)
            for r in luck_rows
        ],
    )

    # --- Strength of schedule ---
    sos_rows = compute_sos(games, team_ids)
    conn.executemany(
        "INSERT OR REPLACE INTO sos (season_id, team_id, week_num, opp_avg_points, sos_rank) "
        "VALUES (?, ?, ?, ?, ?)",
        [(season_id, r.team_id, r.week_num, r.opp_avg_points, r.sos_rank) for r in sos_rows],
    )

    # --- Awards ---
    top_players = _top_players(conn, season_id)
    awards = compute_awards(games, names, elo_before, top_players)
    season_week_ids = [week_ids[w] for w in week_ids]
    if season_week_ids:
        placeholders = ",".join("?" * len(season_week_ids))
        conn.execute(f"DELETE FROM awards WHERE week_id IN ({placeholders})", season_week_ids)
    conn.executemany(
        "INSERT INTO awards (week_id, type, team_id, player_name, value, detail) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        [
            (week_ids[a.week_num], a.type, a.team_id, a.player_name, a.value, a.detail)
            for a in awards
        ],
    )

    # --- Playoff snapshots + scenarios (per regular-season week, single MC pass) ---
    snapshot_rows = []
    scenario_rows: list[ScenarioRow] = []
    for w in regular_weeks:
        ratings = {t: snapshots[(t, w)] for t in team_ids}
        standings = compute_standings(
            games, team_ids, through_week=w, median_scoring=median_scoring
        )
        order = rank_standings(standings)
        seed_of = {t: (i + 1) for i, t in enumerate(order) if i < n_playoff}
        odds, wk_scenarios = simulate_week(
            games,
            team_ids,
            ratings,
            through_week=w,
            n_playoff=n_playoff,
            sims=sims,
            seed=1337 + w,
            scheduled=scheduled,
            median_scoring=median_scoring,
        )
        for t in team_ids:
            s = standings[t]
            wins, losses, ties = s.wins, s.losses, s.ties
            pf, pa = s.points_for, s.points_against
            seed = seed_of.get(t)
            # On the latest regular-season snapshot, authoritative ESPN team totals
            # always win (if populated and non-empty), logging any discrepancy.
            if w == latest_reg:
                off = official_teams.get(t)
                if off and off.get("wins") is not None:
                    ow = int(off["wins"])
                    ol = int(off.get("losses") or 0)
                    ot = int(off.get("ties") or 0)
                    opf = float(off["points_for"]) if off.get("points_for") is not None else pf
                    opa = (
                        float(off["points_against"])
                        if off.get("points_against") is not None
                        else pa
                    )
                    if ow + ol + ot > 0:
                        if (ow, ol, ot) != (wins, losses, ties):
                            log.warning(
                                "Season %d W%d team %d: ESPN official %d-%d-%d overrides "
                                "computed %d-%d-%d",
                                season_id,
                                w,
                                t,
                                ow,
                                ol,
                                ot,
                                wins,
                                losses,
                                ties,
                            )
                        wins, losses, ties = ow, ol, ot
                        pf, pa = opf, opa
                off_st = off.get("standing") if off else None
                if isinstance(off_st, int) and off_st > 0:
                    seed = off_st if off_st <= n_playoff else None
            snapshot_rows.append(
                (
                    season_id,
                    w,
                    t,
                    wins,
                    losses,
                    ties,
                    s.median_wins,
                    s.median_losses,
                    s.median_ties,
                    pf,
                    pa,
                    seed,
                    odds[t],
                )
            )
        scenario_rows.extend(wk_scenarios)
    conn.executemany(
        "INSERT OR REPLACE INTO playoff_snapshots "
        "(season_id, week_num, team_id, wins, losses, ties, median_wins, median_losses, "
        "median_ties, points_for, points_against, playoff_seed, playoff_odds) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        snapshot_rows,
    )

    # --- Playoff scenarios (wins-out / loses-out / win-count odds) ---
    store_playoff_scenarios(conn, season_id, scenario_rows)

    # --- Records (global; recompute across all seasons) ---
    conn.execute("DELETE FROM records")
    records = compute_records(conn)
    conn.executemany(
        "INSERT INTO records (category, rank, season_id, team_id, player_name, value, detail) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        [
            (r.category, r.rank, r.season_id, r.team_id, r.player_name, r.value, r.detail)
            for r in records
        ],
    )

    # --- Derived transactions (week-over-week roster diffs) ---
    store_derived_transactions(conn, season_id)

    # --- Coach ratings (optimal vs. actual lineup per team-week) ---
    store_coach_ratings(conn, season_id, compute_coach_ratings(load_rosters(conn, season_id)))

    # --- Trade grades + waiver impact (read the derived transactions above) ---
    store_trades(conn, season_id, compute_trades(conn, season_id))
    store_waiver_impact(conn, season_id, compute_waiver_impact(conn, season_id))

    conn.commit()
