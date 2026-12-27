"""Playoff standings, seeding, and Monte-Carlo qualification odds."""

from __future__ import annotations

import json
import random
import sqlite3
from collections import defaultdict
from dataclasses import dataclass

from .elo import win_probability
from .types import GameResult


@dataclass(frozen=True)
class Standing:
    team_id: int
    wins: int
    losses: int
    ties: int
    points_for: float
    points_against: float
    median_wins: int = 0
    median_losses: int = 0
    median_ties: int = 0

    @property
    def games(self) -> int:
        return self.wins + self.losses + self.ties


@dataclass(frozen=True)
class ScenarioRow:
    """Per-team playoff scenario summary for one snapshot week."""

    team_id: int
    week_num: int
    p_wins_out: float
    p_lose_out: float
    min_wins_fifty: int | None
    win_dist_json: str


def _is_unplayed(g: GameResult) -> bool:
    return g.home_score == 0.0 and g.away_score == 0.0


def _median_value(scores: list[float]) -> float:
    ordered = sorted(scores)
    n = len(ordered)
    mid = n // 2
    if n % 2 == 0:
        return (ordered[mid - 1] + ordered[mid]) / 2.0
    return ordered[mid]


def compute_standings(
    games: list[GameResult],
    team_ids: list[int],
    through_week: int | None = None,
    median_scoring: bool = False,
) -> dict[int, Standing]:
    wins = {t: 0 for t in team_ids}
    losses = {t: 0 for t in team_ids}
    ties = {t: 0 for t in team_ids}
    med_wins = {t: 0 for t in team_ids}
    med_losses = {t: 0 for t in team_ids}
    med_ties = {t: 0 for t in team_ids}
    pf = {t: 0.0 for t in team_ids}
    pa = {t: 0.0 for t in team_ids}
    week_scores: dict[int, list[tuple[int, float]]] = defaultdict(list)

    for g in games:
        if through_week is not None and g.week_num > through_week:
            continue
        if _is_unplayed(g):
            continue
        pf[g.home_id] += g.home_score
        pa[g.home_id] += g.away_score
        pf[g.away_id] += g.away_score
        pa[g.away_id] += g.home_score
        if g.home_score > g.away_score:
            wins[g.home_id] += 1
            losses[g.away_id] += 1
        elif g.away_score > g.home_score:
            wins[g.away_id] += 1
            losses[g.home_id] += 1
        else:
            ties[g.home_id] += 1
            ties[g.away_id] += 1
        if median_scoring and not g.is_playoff:
            week_scores[g.week_num].append((g.home_id, g.home_score))
            week_scores[g.week_num].append((g.away_id, g.away_score))

    if median_scoring:
        for entries in week_scores.values():
            if len(entries) < 2:
                continue
            median = _median_value([score for _, score in entries])
            for tid, score in entries:
                if score > median:
                    med_wins[tid] += 1
                    wins[tid] += 1
                elif score < median:
                    med_losses[tid] += 1
                    losses[tid] += 1
                else:
                    med_ties[tid] += 1
                    ties[tid] += 1

    return {
        t: Standing(
            t,
            wins[t],
            losses[t],
            ties[t],
            pf[t],
            pa[t],
            med_wins[t],
            med_losses[t],
            med_ties[t],
        )
        for t in team_ids
    }


def rank_standings(standings: dict[int, Standing]) -> list[int]:
    """Order team ids best-first: wins, then ties, then points-for."""
    return sorted(
        standings,
        key=lambda t: (standings[t].wins, standings[t].ties, standings[t].points_for),
        reverse=True,
    )


def _sim_context(
    games: list[GameResult],
    team_ids: list[int],
    ratings: dict[int, float],
    through_week: int,
    scheduled: list[tuple[int, int, int]] | None = None,
    median_scoring: bool = False,
) -> tuple[
    dict[int, Standing],
    list[tuple[int, int, int]],
    dict[int, float],
]:
    """Shared pre-computation: current standings, remaining pairings, and per-team PPG."""
    base = compute_standings(games, team_ids, through_week, median_scoring=median_scoring)
    if scheduled:
        remaining = [(wk, h, a) for (wk, h, a) in scheduled if wk > through_week]
    else:
        remaining = [
            (g.week_num, g.home_id, g.away_id)
            for g in games
            if g.week_num > through_week and not g.is_playoff
        ]

    played = {t: base[t].games for t in team_ids}
    divisor = 2.0 if median_scoring else 1.0
    total_weeks = sum(p / divisor for p in played.values())
    league_ppg = sum(base[t].points_for for t in team_ids) / total_weeks if total_weeks else 90.0
    ppg = {
        t: (base[t].points_for / (played[t] / divisor) if played[t] else league_ppg)
        for t in team_ids
    }
    return base, remaining, ppg


def _prepare_indexed(
    team_ids: list[int],
    base: dict[int, Standing],
    remaining: list[tuple[int, int, int]],
    ppg: dict[int, float],
    ratings: dict[int, float],
):
    """Pre-index remaining games into compact integer tuples for the hot sim loop."""
    idx_of = {t: i for i, t in enumerate(team_ids)}
    base_wins = [base[t].wins for t in team_ids]
    base_ties = [base[t].ties for t in team_ids]
    base_pf = [base[t].points_for for t in team_ids]

    by_week: dict[int, list[tuple[int, int, float, float]]] = defaultdict(list)
    for wk, h, a in remaining:
        hi = idx_of[h]
        ai = idx_of[a]
        ph = win_probability(ratings[h], ratings[a])
        mean_ppg = (ppg[h] + ppg[a]) * 0.5
        by_week[wk].append((hi, ai, ph, mean_ppg))
    weeks_games = [by_week[wk] for wk in sorted(by_week)]
    return base_wins, base_ties, base_pf, weeks_games


def _run_one_season(
    rng: random.Random,
    n: int,
    base_wins: list[int],
    base_ties: list[int],
    base_pf: list[float],
    weeks_games: list[list[tuple[int, int, float, float]]],
    median_scoring: bool,
    force_idx: int = -1,
    force_win: bool = True,
) -> tuple[list[int], list[int], list[float]]:
    wins = base_wins[:]
    ties = base_ties[:]
    pf = base_pf[:]
    gauss = rng.gauss
    rand = rng.random
    for week_games in weeks_games:
        wk_scores: list[tuple[int, float]] | None = [] if median_scoring else None
        for hi, ai, ph, mean_ppg in week_games:
            if force_idx >= 0 and (hi == force_idx or ai == force_idx):
                home_win = (hi == force_idx) if force_win else (ai == force_idx)
                rand()
            else:
                home_win = rand() < ph
            base_pts = gauss(mean_ppg, 12.0)
            if base_pts < 50.0:
                base_pts = 50.0
            half_margin = (abs(gauss(9.0, 9.0)) + 0.5) * 0.5
            win_pts = base_pts + half_margin
            lose_pts = base_pts - half_margin
            if lose_pts < 40.0:
                lose_pts = 40.0
            if home_win:
                pf[hi] += win_pts
                pf[ai] += lose_pts
                wins[hi] += 1
                if wk_scores is not None:
                    wk_scores.append((hi, win_pts))
                    wk_scores.append((ai, lose_pts))
            else:
                pf[ai] += win_pts
                pf[hi] += lose_pts
                wins[ai] += 1
                if wk_scores is not None:
                    wk_scores.append((ai, win_pts))
                    wk_scores.append((hi, lose_pts))
        if wk_scores is not None and len(wk_scores) >= 2:
            median = _median_value([s for _, s in wk_scores])
            for idx, sc in wk_scores:
                if sc > median:
                    wins[idx] += 1
                elif sc == median:
                    ties[idx] += 1
    return wins, ties, pf


def _top_n_indices(
    n: int, wins: list[int], ties: list[int], pf: list[float], n_playoff: int
) -> list[int]:
    return sorted(range(n), key=lambda i: (wins[i], ties[i], pf[i]), reverse=True)[:n_playoff]


def _in_top_n(
    target: int, n: int, wins: list[int], ties: list[int], pf: list[float], n_playoff: int
) -> bool:
    """O(n) check without sorting — avoids allocating sorted lists in forced sims."""
    tw = wins[target]
    tt = ties[target]
    tp = pf[target]
    ahead = 0
    for i in range(n):
        if i == target:
            continue
        wi = wins[i]
        if wi > tw or (wi == tw and (ties[i] > tt or (ties[i] == tt and pf[i] > tp))):
            ahead += 1
            if ahead >= n_playoff:
                return False
    return True


def simulate_week(
    games: list[GameResult],
    team_ids: list[int],
    ratings: dict[int, float],
    through_week: int,
    n_playoff: int = 6,
    sims: int = 1000,
    seed: int | None = None,
    scheduled: list[tuple[int, int, int]] | None = None,
    median_scoring: bool = False,
) -> tuple[dict[int, float], list[ScenarioRow]]:
    """Single Monte-Carlo pass returning both unconditional odds and conditional scenarios.

    Eliminates the duplicate unconditional sim pass that previously ran once for
    ``playoff_odds`` and once inside ``playoff_scenarios``. Returns an empty
    scenario list when no regular-season games remain, while still returning
    1.0/0.0 clinched odds for every team.
    """
    rng = random.Random(seed)
    base, remaining, ppg = _sim_context(
        games,
        team_ids,
        ratings,
        through_week,
        scheduled=scheduled,
        median_scoring=median_scoring,
    )
    n = len(team_ids)
    if not remaining:
        order = rank_standings(base)
        clinched = set(order[:n_playoff])
        return {t: (1.0 if t in clinched else 0.0) for t in team_ids}, []

    base_wins, base_ties, base_pf, weeks_games = _prepare_indexed(
        team_ids, base, remaining, ppg, ratings
    )
    made = [0] * n
    bucket_made: list[dict[int, int]] = [{} for _ in range(n)]
    bucket_total: list[dict[int, int]] = [{} for _ in range(n)]

    for _ in range(sims):
        wins, ties, pf = _run_one_season(
            rng, n, base_wins, base_ties, base_pf, weeks_games, median_scoring
        )
        made_set = set(_top_n_indices(n, wins, ties, pf, n_playoff))
        for i in range(n):
            k = wins[i]
            bucket_total[i][k] = bucket_total[i].get(k, 0) + 1
            if i in made_set:
                made[i] += 1
                bucket_made[i][k] = bucket_made[i].get(k, 0) + 1

    odds = {team_ids[i]: made[i] / sims for i in range(n)}
    rows: list[ScenarioRow] = []

    for i, t in enumerate(team_ids):
        forced_rng_w = random.Random(rng.randint(0, 2**63))
        forced_rng_l = random.Random(rng.randint(0, 2**63))

        wins_out_made = 0
        lose_out_made = 0
        for _ in range(sims):
            ww, wt, wp = _run_one_season(
                forced_rng_w,
                n,
                base_wins,
                base_ties,
                base_pf,
                weeks_games,
                median_scoring,
                force_idx=i,
                force_win=True,
            )
            if _in_top_n(i, n, ww, wt, wp, n_playoff):
                wins_out_made += 1
            lw, lt, lp = _run_one_season(
                forced_rng_l,
                n,
                base_wins,
                base_ties,
                base_pf,
                weeks_games,
                median_scoring,
                force_idx=i,
                force_win=False,
            )
            if _in_top_n(i, n, lw, lt, lp, n_playoff):
                lose_out_made += 1

        dist: dict[str, list[float]] = {}
        all_k = sorted(bucket_total[i])
        for k in all_k:
            total_k = bucket_total[i][k]
            made_k = bucket_made[i].get(k, 0)
            dist[str(k)] = [made_k / total_k, total_k / sims]

        min_fifty: int | None = None
        for k in all_k:
            ge_total = sum(bucket_total[i][j] for j in all_k if j >= k)
            ge_made = sum(bucket_made[i].get(j, 0) for j in all_k if j >= k)
            if ge_total > 0 and ge_made / ge_total >= 0.5:
                min_fifty = k
                break

        rows.append(
            ScenarioRow(
                team_id=t,
                week_num=through_week,
                p_wins_out=wins_out_made / sims,
                p_lose_out=lose_out_made / sims,
                min_wins_fifty=min_fifty,
                win_dist_json=json.dumps(dist),
            )
        )

    return odds, rows


def playoff_odds(
    games: list[GameResult],
    team_ids: list[int],
    ratings: dict[int, float],
    through_week: int,
    n_playoff: int = 6,
    sims: int = 1000,
    seed: int | None = None,
    scheduled: list[tuple[int, int, int]] | None = None,
    median_scoring: bool = False,
) -> dict[int, float]:
    """Probability each team makes the top `n_playoff`, via Monte-Carlo."""
    odds, _ = simulate_week(
        games,
        team_ids,
        ratings,
        through_week=through_week,
        n_playoff=n_playoff,
        sims=sims,
        seed=seed,
        scheduled=scheduled,
        median_scoring=median_scoring,
    )
    return odds


def playoff_scenarios(
    games: list[GameResult],
    team_ids: list[int],
    ratings: dict[int, float],
    through_week: int,
    n_playoff: int = 6,
    sims: int = 1000,
    seed: int | None = None,
    scheduled: list[tuple[int, int, int]] | None = None,
    median_scoring: bool = False,
) -> list[ScenarioRow]:
    """Per-team conditional playoff probabilities for a given snapshot week."""
    _, rows = simulate_week(
        games,
        team_ids,
        ratings,
        through_week=through_week,
        n_playoff=n_playoff,
        sims=sims,
        seed=seed,
        scheduled=scheduled,
        median_scoring=median_scoring,
    )
    return rows


def store_playoff_scenarios(
    conn: sqlite3.Connection, season_id: int, rows: list[ScenarioRow]
) -> None:
    """Persist scenario rows; re-running is idempotent via the
    UNIQUE(season_id, week_num, team_id) constraint.  Does not commit."""
    conn.executemany(
        "INSERT OR REPLACE INTO playoff_scenarios "
        "(season_id, week_num, team_id, p_wins_out, p_lose_out, min_wins_fifty, win_dist_json) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        [
            (
                season_id,
                r.week_num,
                r.team_id,
                r.p_wins_out,
                r.p_lose_out,
                r.min_wins_fifty,
                r.win_dist_json,
            )
            for r in rows
        ],
    )
