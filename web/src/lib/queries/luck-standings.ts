import { db } from "../db";
import { maskRows, maskedTeamAbbrev, maskedTeamName } from "./shared";

export interface LuckStandingInput {
  id: number;
  name: string;
  abbrev: string;
  color: string;
  actual_wins: number;
  expected_wins: number;
  luck_score: number;
  wins: number;
  losses: number;
  ties: number;
  median_wins: number;
  median_losses: number;
  median_ties: number;
  points_for: number;
  owner_alias_num?: number | null;
}

export interface LuckStandingRow extends LuckStandingInput {
  actualRank: number;
  expectedRank: number;
  /** Positive means the team's expected rank is better than its H2H rank. */
  rankShift: number;
}

export function rankLuckAdjusted(rows: readonly LuckStandingInput[]): LuckStandingRow[] {
  const byActual = [...rows].sort(
    (a, b) =>
      b.actual_wins - a.actual_wins || b.points_for - a.points_for || a.id - b.id
  );
  const actualRank = new Map(byActual.map((r, i) => [r.id, i + 1]));

  const byExpected = [...rows].sort(
    (a, b) =>
      b.expected_wins - a.expected_wins || b.points_for - a.points_for || a.id - b.id
  );

  return byExpected.map((r, i) => {
    const aRank = actualRank.get(r.id) ?? i + 1;
    const eRank = i + 1;
    return {
      ...r,
      actualRank: aRank,
      expectedRank: eRank,
      rankShift: aRank - eRank,
    };
  });
}

export async function getLuckAdjustedStandings(seasonId: number): Promise<LuckStandingRow[]> {
  const raw = db
    .prepare(
      `SELECT t.id, t.name, t.abbrev, t.color,
              l.actual_wins, l.expected_wins, l.luck_score,
              COALESCE(ps.wins, 0) AS wins,
              COALESCE(ps.losses, 0) AS losses,
              COALESCE(ps.ties, 0) AS ties,
              COALESCE(ps.median_wins, 0) AS median_wins,
              COALESCE(ps.median_losses, 0) AS median_losses,
              COALESCE(ps.median_ties, 0) AS median_ties,
              COALESCE(ps.points_for, 0) AS points_for,
              o.alias_num AS owner_alias_num
       FROM luck l
       JOIN teams t ON t.id = l.team_id
       LEFT JOIN owners o ON o.id = t.owner_id
       LEFT JOIN playoff_snapshots ps
         ON ps.season_id = l.season_id AND ps.team_id = l.team_id AND ps.week_num = l.week_num
       WHERE l.season_id = @seasonId
         AND l.week_num = (
           SELECT MAX(week_num) FROM luck WHERE season_id = @seasonId
         )`
    )
    .all({ seasonId }) as LuckStandingInput[];

  if (raw.length === 0) return [];
  const ranked = rankLuckAdjusted(raw);
  return maskRows(ranked, (r) => ({
    name: maskedTeamName(r.owner_alias_num),
    abbrev: maskedTeamAbbrev(r.owner_alias_num),
  }));
}
