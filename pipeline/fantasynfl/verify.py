"""Integrity verification: offline DB invariants and live ESPN cross-checks.

Exits clean (returns True) only when there are zero real errors. Commissioner
manual score adjustments where live ESPN's own box score differs from its own
starter sum are reported as INFO rather than failures.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field

from .config import Config
from .db import connect, init_db


@dataclass
class VerifyReport:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    info: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def _starter_sum_mismatches(
    conn: sqlite3.Connection, season_id: int
) -> dict[tuple[int, int], tuple[float, float]]:
    """Return {(week_num, espn_team_id): (matchup_score, starter_sum)} for diffs > 0.05."""
    rows = conn.execute(
        """
        WITH starter_sums AS (
          SELECT r.week_id, r.team_id, ROUND(SUM(r.points), 2) AS sp
          FROM rosters r
          WHERE r.lineup_slot NOT IN ('BN', 'IR')
          GROUP BY r.week_id, r.team_id
        )
        SELECT w.week_num, t.espn_team_id, m.home_score AS score, COALESCE(ss.sp, 0.0) AS sp
        FROM matchups m
        JOIN weeks w ON w.id = m.week_id
        JOIN teams t ON t.id = m.home_team_id
        LEFT JOIN starter_sums ss ON ss.week_id = m.week_id AND ss.team_id = m.home_team_id
        WHERE w.season_id = ? AND ABS(m.home_score - COALESCE(ss.sp, 0.0)) > 0.05
        UNION ALL
        SELECT w.week_num, t.espn_team_id, m.away_score AS score, COALESCE(ss.sp, 0.0) AS sp
        FROM matchups m
        JOIN weeks w ON w.id = m.week_id
        JOIN teams t ON t.id = m.away_team_id
        LEFT JOIN starter_sums ss ON ss.week_id = m.week_id AND ss.team_id = m.away_team_id
        WHERE w.season_id = ? AND ABS(m.away_score - COALESCE(ss.sp, 0.0)) > 0.05
        """,
        (season_id, season_id),
    ).fetchall()
    return {
        (int(r["week_num"]), int(r["espn_team_id"])): (float(r["score"]), float(r["sp"]))
        for r in rows
    }


def verify_offline(
    conn: sqlite3.Connection,
    only_year: int | None = None,
    emit_starter_warnings: bool = True,
) -> VerifyReport:
    """Validate internal DB invariants without hitting the network."""
    report = VerifyReport()
    seasons = conn.execute(
        "SELECT id, year, league_id, status, settings_json FROM seasons ORDER BY year"
    ).fetchall()
    if only_year is not None:
        seasons = [s for s in seasons if s["year"] == only_year]
    if not seasons:
        report.errors.append("No matching seasons found in database.")
        return report

    for s in seasons:
        sid = s["id"]
        year = s["year"]
        settings = json.loads(s["settings_json"] or "{}")
        playoff = settings.get("playoff") if isinstance(settings.get("playoff"), dict) else {}
        reg_weeks = playoff.get("regular_season_weeks")

        weeks = conn.execute(
            "SELECT week_num, is_playoff, finalized FROM weeks "
            "WHERE season_id = ? ORDER BY week_num",
            (sid,),
        ).fetchall()
        if not weeks:
            report.warnings.append(f"{year}: no weeks stored")
            continue

        week_nums = [int(w["week_num"]) for w in weeks]
        expected_weeks = list(range(1, max(week_nums) + 1))
        missing = sorted(set(expected_weeks) - set(week_nums))
        if missing:
            report.errors.append(f"{year}: missing week(s) {missing}")

        if s["status"] == "complete":
            unfin = [int(w["week_num"]) for w in weeks if not w["finalized"]]
            if unfin:
                report.errors.append(f"{year}: complete season has unfinalized week(s) {unfin}")

        if isinstance(reg_weeks, int):
            for w in weeks:
                wk = int(w["week_num"])
                if wk <= reg_weeks and w["is_playoff"]:
                    report.warnings.append(
                        f"{year} W{wk}: marked playoff within regular season (<= {reg_weeks})"
                    )

        zero_rows = conn.execute(
            "SELECT w.week_num, COUNT(*) AS cnt FROM matchups m "
            "JOIN weeks w ON w.id = m.week_id "
            "WHERE w.season_id = ? AND m.home_score = 0 AND m.away_score = 0 "
            "GROUP BY w.week_num",
            (sid,),
        ).fetchall()
        for zr in zero_rows:
            wk = int(zr["week_num"])
            fin = any(int(w["week_num"]) == wk and w["finalized"] for w in weeks)
            msg = f"{year} W{wk}: {zr['cnt']} matchup(s) with 0.0-0.0 score"
            if fin:
                report.errors.append(msg + " (finalized)")
            else:
                report.info.append(msg + " (live/in-progress)")

        # Latest playoff_snapshots vs authoritative teams.* totals
        ps_max = conn.execute(
            "SELECT MAX(week_num) FROM playoff_snapshots WHERE season_id = ?", (sid,)
        ).fetchone()[0]
        if ps_max is not None:
            ps_rows = conn.execute(
                """
                SELECT t.espn_team_id, t.wins AS tw, t.losses AS tl, t.ties AS tt,
                       t.points_for AS tpf, t.points_against AS tpa, t.standing,
                       ps.wins AS pw, ps.losses AS pl, ps.ties AS pt,
                       ps.points_for AS ppf, ps.points_against AS ppa, ps.playoff_seed
                FROM teams t
                JOIN playoff_snapshots ps ON ps.team_id = t.id AND ps.week_num = ?
                WHERE t.season_id = ?
                """,
                (ps_max, sid),
            ).fetchall()
            for r in ps_rows:
                if r["tw"] is None:
                    continue
                if int(r["tw"]) + int(r["tl"] or 0) + int(r["tt"] or 0) == 0:
                    continue
                if (int(r["tw"]), int(r["tl"] or 0), int(r["tt"] or 0)) != (
                    int(r["pw"]),
                    int(r["pl"]),
                    int(r["pt"]),
                ):
                    report.errors.append(
                        f"{year} team#{r['espn_team_id']}: teams W-L-T "
                        f"{r['tw']}-{r['tl']}-{r['tt']} != snapshot(w{ps_max}) "
                        f"{r['pw']}-{r['pl']}-{r['pt']}"
                    )
                if r["tpf"] is not None and abs(float(r["tpf"]) - float(r["ppf"])) > 0.05:
                    report.errors.append(
                        f"{year} team#{r['espn_team_id']}: teams PF {r['tpf']:.2f} "
                        f"!= snapshot(w{ps_max}) PF {r['ppf']:.2f}"
                    )

        if emit_starter_warnings:
            mismatches = _starter_sum_mismatches(conn, sid)
            if mismatches:
                sample = list(mismatches.items())[:5]
                report.warnings.append(
                    f"{year}: {len(mismatches)} starter-sum mismatch(es) (>0.05), e.g. {sample}"
                )

    return report


def verify_live(
    conn: sqlite3.Connection,
    config: Config,
    only_year: int | None = None,
    client_factory: Callable[[int], object] | None = None,
) -> VerifyReport:
    """Compare stored DB state against live ESPN official standings and box scores."""
    from .espn import ESPNClient

    report = verify_offline(conn, only_year=only_year, emit_starter_warnings=False)
    factory = client_factory or (
        lambda year: ESPNClient(config.league_id, year, config.espn_s2, config.swid)
    )

    years = [only_year] if only_year is not None else list(config.seasons)
    for year in years:
        s_row = conn.execute("SELECT id, status FROM seasons WHERE year = ?", (year,)).fetchone()
        if s_row is None:
            report.errors.append(f"{year}: configured in SEASONS but missing in DB")
            continue
        sid = s_row["id"]
        client = factory(year)
        espn_teams, _ = client.fetch_teams()
        current_week = client.current_week()
        ps_max = conn.execute(
            "SELECT MAX(week_num) FROM playoff_snapshots WHERE season_id = ?", (sid,)
        ).fetchone()[0]

        db_by_espn: dict[int, sqlite3.Row] = {}
        for r in conn.execute(
            """
            SELECT t.espn_team_id, t.standing, t.final_standing,
                   t.wins AS tw, t.losses AS tl, t.ties AS tt,
                   ps.wins AS pw, ps.losses AS pl, ps.ties AS pt,
                   ps.points_for AS ppf, ps.points_against AS ppa
            FROM teams t
            LEFT JOIN playoff_snapshots ps
              ON ps.team_id = t.id AND ps.week_num = ?
            WHERE t.season_id = ?
            """,
            (ps_max, sid),
        ):
            db_by_espn[int(r["espn_team_id"])] = r

        for t in espn_teams:
            d = db_by_espn.get(t.espn_team_id)
            if d is None:
                report.errors.append(f"{year} team#{t.espn_team_id}: missing in DB")
                continue
            if t.wins is not None and d["pw"] is not None:
                espn_rec = (t.wins, t.losses or 0, t.ties or 0)
                db_rec = (int(d["pw"]), int(d["pl"]), int(d["pt"]))
                if espn_rec != db_rec:
                    report.errors.append(
                        f"{year} team#{t.espn_team_id}: ESPN W-L-T {espn_rec} "
                        f"!= DB snapshot {db_rec}"
                    )
            if (
                t.points_for is not None
                and d["ppf"] is not None
                and abs(t.points_for - float(d["ppf"])) > 0.05
            ):
                report.errors.append(
                    f"{year} team#{t.espn_team_id}: ESPN PF {t.points_for:.2f} "
                    f"!= DB {float(d['ppf']):.2f}"
                )
            if (
                t.points_against is not None
                and d["ppa"] is not None
                and abs(t.points_against - float(d["ppa"])) > 0.05
            ):
                report.errors.append(
                    f"{year} team#{t.espn_team_id}: ESPN PA {t.points_against:.2f} "
                    f"!= DB {float(d['ppa']):.2f}"
                )
            if t.standing != d["standing"]:
                report.errors.append(
                    f"{year} team#{t.espn_team_id}: ESPN standing {t.standing} "
                    f"!= DB {d['standing']}"
                )
            if t.final_standing != d["final_standing"]:
                report.errors.append(
                    f"{year} team#{t.espn_team_id}: ESPN final_standing {t.final_standing} "
                    f"!= DB {d['final_standing']}"
                )

        # For active seasons (or explicitly targeted years), compare weekly box scores too.
        if s_row["status"] != "complete" or only_year is not None:
            mismatches = _starter_sum_mismatches(conn, sid)
            for wk in range(1, max(current_week, 0) + 1):
                fetched = client.fetch_week(wk)
                if fetched is None:
                    continue
                _, espn_matchups, espn_rosters = fetched
                espn_map = {
                    (m.home_team_id, m.away_team_id): (
                        round(m.home_score, 2),
                        round(m.away_score, 2),
                        bool(m.is_playoff),
                        m.playoff_tier,
                    )
                    for m in espn_matchups
                }
                db_map = {
                    (int(r["hid"]), int(r["aid"])): (
                        round(float(r["home_score"]), 2),
                        round(float(r["away_score"]), 2),
                        bool(r["is_playoff"]),
                        r["playoff_tier"],
                    )
                    for r in conn.execute(
                        """
                        SELECT h.espn_team_id AS hid, a.espn_team_id AS aid,
                               m.home_score, m.away_score, m.is_playoff, m.playoff_tier
                        FROM matchups m
                        JOIN weeks w ON w.id = m.week_id
                        JOIN teams h ON h.id = m.home_team_id
                        JOIN teams a ON a.id = m.away_team_id
                        WHERE w.season_id = ? AND w.week_num = ?
                        """,
                        (sid, wk),
                    )
                }
                if wk == current_week:
                    # Live week may advance between ingest and verify; report as info.
                    if espn_map != db_map:
                        report.info.append(
                            f"{year} W{wk} (live): ESPN scores changed since last ingest "
                            f"(espn={len(espn_map)}, db={len(db_map)})"
                        )
                elif espn_map != db_map:
                    report.errors.append(
                        f"{year} W{wk}: matchup mismatch vs ESPN "
                        f"(espn={len(espn_map)}, db={len(db_map)})"
                    )

                # Downgrade starter-sum mismatches that match live ESPN (commish adjustments).
                espn_starter_sums = {
                    r.team_id: round(
                        sum(p.points for p in r.players if p.lineup_slot not in ("BN", "IR")), 2
                    )
                    for r in espn_rosters
                }
                for m in espn_matchups:
                    for etid, score in (
                        (m.home_team_id, m.home_score),
                        (m.away_team_id, m.away_score),
                    ):
                        if (wk, etid) in mismatches:
                            espn_sp = espn_starter_sums.get(etid, 0.0)
                            if abs(score - espn_sp) > 0.05:
                                report.info.append(
                                    f"{year} W{wk} team#{etid}: ESPN-confirmed score adjustment "
                                    f"(box={score:.2f} vs starters={espn_sp:.2f})"
                                )
                                # Confirmed real ESPN adjustment — remove from unresolved warnings.
                                mismatches.pop((wk, etid), None)
            if mismatches:
                sample = list(mismatches.items())[:5]
                report.warnings.append(
                    f"{year}: {len(mismatches)} unresolved starter-sum mismatch(es) (>0.05), "
                    f"e.g. {sample}"
                )
        else:
            mismatches = _starter_sum_mismatches(conn, sid)
            if mismatches:
                sample = list(mismatches.items())[:5]
                report.warnings.append(
                    f"{year}: {len(mismatches)} starter-sum mismatch(es) (>0.05), e.g. {sample}"
                )

    return report


def run_verify(
    config: Config,
    live: bool = True,
    only_year: int | None = None,
    client_factory: Callable[[int], object] | None = None,
) -> bool:
    conn = connect(config.db_path, readonly=True)
    try:
        init_db(conn)
        if live:
            report = verify_live(conn, config, only_year=only_year, client_factory=client_factory)
        else:
            report = verify_offline(conn, only_year=only_year)
    finally:
        conn.close()

    for line in report.info:
        print(f"[INFO] {line}")
    for line in report.warnings:
        print(f"[WARN] {line}")
    for line in report.errors:
        print(f"[FAIL] {line}")

    if report.ok:
        mode = "live" if live else "offline"
        print(
            f"VERIFY OK ({mode}): 0 errors, {len(report.warnings)} warning(s), "
            f"{len(report.info)} info"
        )
    else:
        print(f"VERIFY FAILED: {len(report.errors)} error(s)")
    return report.ok
