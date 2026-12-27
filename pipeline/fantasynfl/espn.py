"""ESPN client: wraps espn_api with retry, timeouts, and incremental fetching.

Each fetch function returns data for one logical unit (teams, one week, etc.)
so the ingester can write to the DB incrementally and resume after interruption.
"""

from __future__ import annotations

import logging
import time
from typing import Any

from .models import (
    DraftPick,
    Matchup,
    Owner,
    RosterPlayer,
    ScheduledMatchup,
    Team,
    Transaction,
    WeekInfo,
    WeekRoster,
)
from .nfl_stats import extract_real_stats
from .overrides import apply_override

log = logging.getLogger("fantasynfl.espn")

_PALETTE = [
    "#22c55e",
    "#f59e0b",
    "#38bdf8",
    "#ef4444",
    "#a855f7",
    "#ec4899",
    "#14b8a6",
    "#f97316",
    "#84cc16",
    "#6366f1",
    "#0ea5e9",
    "#eab308",
]

MAX_RETRIES = 3
RETRY_BASE_DELAY = 5
API_TIMEOUT = 60


def _norm_position(pos: str) -> str:
    return "DEF" if pos in ("D/ST", "DST", "DP") else pos


def _norm_slot(slot: str) -> str:
    mapping = {"D/ST": "DEF", "DST": "DEF", "Bench": "BN", "BE": "BN", "IR": "IR", "OP": "FLEX"}
    return mapping.get(slot, slot)


_ACTIVITY_TYPE_MAP = {
    "ADDED": "ADD",
    "FA ADDED": "ADD",
    "WAIVER ADDED": "ADD",
    "DROPPED": "DROP",
    "TRADE_SENT": "TRADE_OUT",
    "TRADE_RECEIVED": "TRADE_IN",
    "TRADED_IN": "TRADE_IN",
    "TRADED_OUT": "TRADE_OUT",
}


def _parse_activity_action(
    entry: Any, team_by_name: dict[str, int]
) -> tuple[int | None, str, int | None, str | None] | None:
    """Normalize one espn_api ``Activity.actions`` entry.

    Current espn_api yields ``(team, action, player, bid_amount)`` where ``team``
    is a ``Team`` object; older versions yielded a 3-tuple with a team-name
    string. Action labels also differ across releases, so accept both shapes and
    map the labels to our ADD/DROP/TRADE_IN/TRADE_OUT vocabulary. Returns
    ``None`` for entries we don't understand (never raises).
    """
    if not entry or len(entry) < 3:
        return None
    team, action, player = entry[0], entry[1], entry[2]
    ttype = _ACTIVITY_TYPE_MAP.get(action)
    if not ttype:
        return None

    if isinstance(team, str):
        espn_team_id = team_by_name.get(team)
    else:
        raw_team_id = getattr(team, "team_id", None)
        espn_team_id = int(raw_team_id) if raw_team_id is not None else None

    espn_player_id: int | None = None
    player_name: str | None = None
    if isinstance(player, bool):
        pass
    elif isinstance(player, int):
        espn_player_id = player
    elif isinstance(player, str):
        player_name = player
    else:
        raw_pid = getattr(player, "playerId", None)
        espn_player_id = int(raw_pid) if raw_pid is not None else None
        player_name = getattr(player, "name", None)

    return espn_team_id, ttype, espn_player_id, player_name


def _owner_from_member(member: dict[str, Any]) -> Owner:
    """Build an Owner from an ESPN member dict (stable `id` + name fields)."""
    first = member.get("firstName")
    last = member.get("lastName")
    raw_id = member.get("id")
    display = member.get("displayName")
    if not display:
        display = " ".join(part for part in (first, last) if part)
    if not display:
        display = str(raw_id) if raw_id is not None else "Unknown"
    owner_id = str(raw_id) if raw_id is not None else ""
    display = apply_override(owner_id, display)
    return Owner(
        owner_id=owner_id,
        display_name=display,
        first_name=first,
        last_name=last,
    )


def _retry(fn: Any, *args: Any, label: str = "", **kwargs: Any) -> Any:
    """Call fn with exponential-backoff retry. Raises after MAX_RETRIES failures."""
    last_exc: Exception | None = None
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            t0 = time.monotonic()
            result = fn(*args, **kwargs)
            elapsed = time.monotonic() - t0
            if elapsed > API_TIMEOUT:
                log.warning("%s took %.1fs (slow but succeeded)", label or fn.__name__, elapsed)
            return result
        except Exception as exc:
            last_exc = exc
            delay = RETRY_BASE_DELAY * (2 ** (attempt - 1))
            log.warning(
                "%s failed (attempt %d/%d): %s - retrying in %ds",
                label or fn.__name__,
                attempt,
                MAX_RETRIES,
                exc,
                delay,
            )
            if attempt < MAX_RETRIES:
                time.sleep(delay)
    raise RuntimeError(
        f"{label or 'API call'} failed after {MAX_RETRIES} attempts: {last_exc}"
    ) from last_exc


class ESPNClient:
    """Stateful ESPN API client for one league/year.

    Usage:
        client = ESPNClient(league_id, year, espn_s2, swid)
        teams, owners = client.fetch_teams()
        for week_num in range(1, 20):
            data = client.fetch_week(week_num)
            if data is None:
                break  # no more weeks
    """

    def __init__(self, league_id: str, year: int, espn_s2: str, swid: str) -> None:
        self.league_id = league_id
        self.year = year
        self._espn_s2 = espn_s2
        self._swid = swid
        self._league: Any = None
        self._last_fingerprint: str | None = None
        self._week_dates: dict[int, tuple[str, str]] | None = None

    def _get_league(self) -> Any:
        if self._league is None:
            from espn_api.football import League

            log.info(
                "Initializing ESPN League(league_id=%s, year=%d)...", self.league_id, self.year
            )
            self._league = _retry(
                League,
                league_id=int(self.league_id),
                year=self.year,
                espn_s2=self._espn_s2,
                swid=self._swid,
                label=f"League init ({self.year})",
            )
            log.info("League initialized: %s", getattr(self._league, "settings", None))
        return self._league

    def fetch_teams(self) -> tuple[list[Team], list[Owner]]:
        """Fetch team metadata + deduped owners. Call once per season.

        Returns ``(teams, owners)`` where each ``Team.owner_id`` references the
        primary owner and ``owners`` is the deduped list of league members that
        own at least one team.
        """
        league = self._get_league()
        owners_by_id: dict[str, Owner] = {}
        teams: list[Team] = []
        for i, t in enumerate(league.teams):
            member_owners = list(getattr(t, "owners", None) or [])
            owner_id: str | None = None
            owner_name = ""
            if member_owners:
                if len(member_owners) > 1:
                    log.info(
                        "Team %r has %d owners; using primary owner only",
                        t.team_name,
                        len(member_owners),
                    )
                owner = _owner_from_member(member_owners[0])
                if owner.owner_id:
                    owners_by_id.setdefault(owner.owner_id, owner)
                    owner_id = owner.owner_id
                    owner_name = owner.display_name or ""
            standing = int(getattr(t, "standing", 0) or 0) or None
            final_standing = int(getattr(t, "final_standing", 0) or 0) or None
            wins = int(t.wins) if hasattr(t, "wins") and t.wins is not None else None
            losses = int(t.losses) if hasattr(t, "losses") and t.losses is not None else None
            ties = int(t.ties) if hasattr(t, "ties") and t.ties is not None else None
            pf = (
                round(float(t.points_for), 2)
                if hasattr(t, "points_for") and t.points_for is not None
                else None
            )
            pa = (
                round(float(t.points_against), 2)
                if hasattr(t, "points_against") and t.points_against is not None
                else None
            )
            teams.append(
                Team(
                    espn_team_id=t.team_id,
                    name=t.team_name,
                    abbrev=getattr(t, "team_abbrev", "") or t.team_name[:3].upper(),
                    owner_name=owner_name,
                    color=_PALETTE[i % len(_PALETTE)],
                    logo_url=getattr(t, "logo_url", None),
                    owner_id=owner_id,
                    standing=standing,
                    final_standing=final_standing,
                    wins=wins,
                    losses=losses,
                    ties=ties,
                    points_for=pf,
                    points_against=pa,
                )
            )
        owners = list(owners_by_id.values())
        log.info("Fetched %d teams and %d owners for %d", len(teams), len(owners), self.year)
        return teams, owners

    def fetch_schedule(self) -> list[ScheduledMatchup]:
        """Return deduped regular-season pairings read from each team's schedule.

        ``team.schedule[w]`` is the week-``w`` opponent ``Team`` (espn_api resolves
        opponent ids to Team objects at league init), so this needs no extra API
        calls. Both teams report every pairing, so rows are normalized to a canonical
        ``(week_num, min(espn_id), max(espn_id))`` key and emitted once. Bye weeks
        (opponent is the team itself) and playoff weeks are excluded.
        """
        league = self._get_league()
        reg_weeks = int(getattr(league.settings, "reg_season_count", 0) or 0)
        seen: set[tuple[int, int, int]] = set()
        rows: list[ScheduledMatchup] = []
        for team in league.teams:
            for w, opponent in enumerate(team.schedule):
                if reg_weeks and w >= reg_weeks:
                    break
                opp_id = getattr(opponent, "team_id", None)
                if opp_id is None or opp_id == team.team_id:
                    continue
                a, b = sorted((int(team.team_id), int(opp_id)))
                key = (w + 1, a, b)
                if key in seen:
                    continue
                seen.add(key)
                rows.append(ScheduledMatchup(w + 1, a, b))
        log.info("Fetched %d scheduled matchups for %d", len(rows), self.year)
        return rows

    def fetch_week_dates(self) -> dict[int, tuple[str, str]]:
        """Return ``{week_num: (first_kickoff_utc, last_kickoff_utc)}`` from ESPN.

        Uses ``league._get_all_pro_schedule()`` (one request, cached on the client).
        Returns an empty dict on failure so ingest falls back gracefully to static rules.
        """
        if self._week_dates is not None:
            return self._week_dates
        from datetime import UTC, datetime

        league = self._get_league()
        dates: dict[int, tuple[str, str]] = {}
        try:
            pro_schedule = _retry(
                league._get_all_pro_schedule,
                label=f"pro_schedule(year={self.year})",
            )
            by_week: dict[int, list[int]] = {}
            for by_wk in (pro_schedule or {}).values():
                if not isinstance(by_wk, dict):
                    continue
                for wk, games in by_wk.items():
                    if not isinstance(games, list):
                        continue
                    for g in games:
                        if isinstance(g, dict) and g.get("date"):
                            by_week.setdefault(int(wk), []).append(int(g["date"]))
            for wk, ts_list in by_week.items():
                first_iso = datetime.fromtimestamp(min(ts_list) / 1000, tz=UTC).isoformat()
                last_iso = datetime.fromtimestamp(max(ts_list) / 1000, tz=UTC).isoformat()
                dates[wk] = (first_iso, last_iso)
        except Exception as exc:
            log.warning("Could not fetch NFL week dates for %d: %s", self.year, exc)
        self._week_dates = dates
        return dates

    def fetch_week(self, week_num: int) -> tuple[WeekInfo, list[Matchup], list[WeekRoster]] | None:
        """Fetch one week of box scores. Returns None when no more weeks exist."""
        league = self._get_league()
        try:
            boxes = _retry(
                league.box_scores,
                week_num,
                label=f"box_scores(week={week_num}, year={self.year})",
            )
        except RuntimeError:
            raise
        except Exception:
            return None

        if not boxes:
            return None

        is_playoff = any(getattr(b, "is_playoff", False) for b in boxes)
        label = f"Playoff {week_num}" if is_playoff else f"Week {week_num}"
        week_dates = self.fetch_week_dates().get(week_num)
        start_date, end_date = week_dates if week_dates else (None, None)
        week_info = WeekInfo(week_num, label, start_date, end_date, is_playoff)

        matchups: list[Matchup] = []
        rosters: list[WeekRoster] = []

        for b in boxes:
            if b.home_team is None or b.away_team is None:
                continue
            home_id = b.home_team.team_id
            away_id = b.away_team.team_id
            home_score = float(b.home_score or 0.0)
            away_score = float(b.away_score or 0.0)
            box_playoff = bool(getattr(b, "is_playoff", False))
            tier = getattr(b, "matchup_type", None) or "NONE"
            matchups.append(
                Matchup(week_num, home_id, away_id, home_score, away_score, box_playoff, tier)
            )
            rosters.append(WeekRoster(week_num, home_id, _lineup(b.home_lineup)))
            rosters.append(WeekRoster(week_num, away_id, _lineup(b.away_lineup)))

        # Dedup: ESPN returns the last real week's data for nonexistent weeks.
        # If matchups+scores are identical to the previous week, it's a phantom.
        fingerprint = str(
            sorted((m.home_team_id, m.away_team_id, m.home_score, m.away_score) for m in matchups)
        )
        if fingerprint == self._last_fingerprint:
            log.info(
                "Week %d: identical to previous week - phantom duplicate, stopping",
                week_num,
            )
            return None
        self._last_fingerprint = fingerprint

        log.info(
            "Week %d: %d matchups, %d rosters%s",
            week_num,
            len(matchups),
            len(rosters),
            " (playoff)" if is_playoff else "",
        )
        return week_info, matchups, rosters

    def fetch_transactions(self, teams: list[Team]) -> list[Transaction]:
        """Best-effort recent activity -> transactions."""
        league = self._get_league()
        team_by_name = {t.name: t.espn_team_id for t in teams}
        txs: list[Transaction] = []
        try:
            activities = _retry(
                league.recent_activity,
                label=f"recent_activity(year={self.year})",
            )
        except Exception as exc:
            log.warning("Could not fetch transactions for %d: %s", self.year, exc)
            return txs

        for act in activities or []:
            date_iso = ""
            try:
                from datetime import UTC, datetime

                date_iso = datetime.fromtimestamp(act.date / 1000, tz=UTC).isoformat()
            except Exception:
                pass
            for entry in getattr(act, "actions", None) or []:
                parsed = _parse_activity_action(entry, team_by_name)
                if parsed is None:
                    continue
                espn_team_id, ttype, espn_player_id, player_name = parsed
                txs.append(
                    Transaction(
                        team_id=espn_team_id,
                        espn_player_id=espn_player_id,
                        player_name=player_name,
                        type=ttype,
                        occurred_at=date_iso,
                    )
                )
        log.info("Fetched %d transactions for %d", len(txs), self.year)
        return txs

    def fetch_draft(self) -> list[DraftPick]:
        """Return the league's draft picks, already populated at league init.

        espn_api builds ``league.draft`` (a list of pick objects exposing ``team``,
        ``playerId``, ``playerName``, ``position``, ``round_num``, ``round_pick``,
        ``keeper_status``, and ``nominatingTeam``) during ``League``
        construction, so this makes no extra API calls. Returns an empty list when
        ESPN has no draft detail (e.g. very old seasons) so ingest never fails on a
        missing draft.
        """
        league = self._get_league()
        picks: list[DraftPick] = []
        for p in getattr(league, "draft", None) or []:
            team = getattr(p, "team", None)
            espn_team_id = int(getattr(team, "team_id", 0) or 0)
            if not espn_team_id:
                continue
            nominating = getattr(p, "nominatingTeam", None)
            nominating_id = int(getattr(nominating, "team_id", 0) or 0) or None
            picks.append(
                DraftPick(
                    espn_team_id=espn_team_id,
                    round_num=int(getattr(p, "round_num", 0) or 0),
                    round_pick=int(getattr(p, "round_pick", 0) or 0),
                    overall_pick=int(getattr(p, "overall_pick", 0) or 0) or None,
                    espn_player_id=int(getattr(p, "playerId", 0) or 0) or None,
                    player_name=getattr(p, "playerName", "") or "",
                    position=_norm_position(getattr(p, "position", "") or ""),
                    nfl_team=None,
                    keeper_status=int(getattr(p, "keeper_status", 0) or 0),
                    nominating_espn_team_id=nominating_id,
                )
            )
        log.info("Fetched %d draft picks for %d", len(picks), self.year)
        return picks

    def get_settings(self) -> dict[str, object]:
        league = self._get_league()
        s = getattr(league, "settings", None)
        raw = getattr(s, "_raw_schedule_settings", None) or {}
        raw_scoring = getattr(s, "_raw_scoring_settings", None) or {}
        team_count = int(getattr(s, "playoff_team_count", 6) or 6)
        reg_weeks = getattr(s, "reg_season_count", None)
        divisions = [d.get("name") for d in raw.get("divisions", []) if isinstance(d, dict)]
        seeding_rule = raw.get("playoffSeedingRule") or getattr(s, "playoff_seed_tie_rule", None)
        median_scoring = bool(
            getattr(s, "median_scoring", False)
            or raw_scoring.get("scoringEnhancementType") == "WIN_BONUS_TOP_HALF"
        )
        playoff = {
            "team_count": team_count,
            "regular_season_weeks": reg_weeks if isinstance(reg_weeks, int) else None,
            "start_week": reg_weeks + 1 if isinstance(reg_weeks, int) else None,
            "rounds": (team_count - 1).bit_length() if team_count > 1 else 0,
            "reseeding": bool(raw.get("playoffReseed", False)),
            "seeding_rule": seeding_rule,
            "round_length_weeks": int(getattr(s, "playoff_matchup_period_length", 1) or 1),
            "consolation_ladder": not bool(raw.get("consolationLadderDisabled", False)),
            "divisions": divisions,
        }
        return {
            "scoring": getattr(s, "scoring_format", "unknown"),
            "playoff_teams": team_count,
            "median_scoring": median_scoring,
            "playoff": playoff,
        }

    def current_week(self) -> int:
        """Latest scoring period ESPN reports for this league/year.

        Free once the league is initialized. For an in-progress season this is the
        current week; for a finished season it is the final week. Used to bound
        incremental fetches so we never request weeks that do not exist yet.
        """
        league = self._get_league()
        return int(getattr(league, "current_week", 0) or 0)


def _lineup(lineup: list[object]) -> list[RosterPlayer]:
    players = []
    for p in lineup or []:
        players.append(
            RosterPlayer(
                espn_player_id=int(p.playerId),
                name=p.name,
                position=_norm_position(getattr(p, "position", "") or ""),
                nfl_team=getattr(p, "proTeam", "") or "",
                lineup_slot=_norm_slot(getattr(p, "lineupSlot", "") or "BN"),
                points=float(getattr(p, "points", 0.0) or 0.0),
                raw_stats=extract_real_stats(getattr(p, "breakdown", None)),
            )
        )
    return players
