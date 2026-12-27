import { db } from "../db";
import {
  computeCalibration,
  type CalibrationGame,
  type CalibrationSummary,
} from "../model-calibration";

interface RawModelGameRow {
  week_num: number;
  winner_team_id: number;
  home_team_id: number;
  h_elo: number | null;
  a_elo: number | null;
}

const DEFAULT_ELO = 1500;

function loadCalibrationGames(seasonId?: number): CalibrationGame[] {
  const filter = seasonId !== undefined ? "AND w.season_id = @seasonId" : "";
  const sql = `
    SELECT w.week_num, m.winner_team_id, m.home_team_id,
           eh.rating AS h_elo, ea.rating AS a_elo
    FROM matchups m
    JOIN weeks w ON w.id = m.week_id
    LEFT JOIN elo_ratings eh
      ON eh.season_id = w.season_id AND eh.team_id = m.home_team_id AND eh.week_num = w.week_num - 1
    LEFT JOIN elo_ratings ea
      ON ea.season_id = w.season_id AND ea.team_id = m.away_team_id AND ea.week_num = w.week_num - 1
    WHERE m.winner_team_id IS NOT NULL
      AND NOT (m.home_score = 0 AND m.away_score = 0)
      AND w.week_num >= 2
      ${filter}
    ORDER BY w.season_id, w.week_num
  `;
  const rows = (
    seasonId !== undefined
      ? db.prepare(sql).all({ seasonId })
      : db.prepare(sql).all()
  ) as RawModelGameRow[];

  return rows.map((r) => ({
    week_num: r.week_num,
    home_elo: r.h_elo ?? DEFAULT_ELO,
    away_elo: r.a_elo ?? DEFAULT_ELO,
    home_won: r.winner_team_id === r.home_team_id,
  }));
}

export interface ModelCalibrationData {
  season: CalibrationSummary;
  allTime: CalibrationSummary;
}

export function getModelCalibration(seasonId: number): ModelCalibrationData {
  return {
    season: computeCalibration(loadCalibrationGames(seasonId)),
    allTime: computeCalibration(loadCalibrationGames()),
  };
}
