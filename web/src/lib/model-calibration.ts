export interface CalibrationGame {
  week_num: number;
  home_elo: number;
  away_elo: number;
  home_won: boolean;
}

export interface CalibrationBucket {
  label: string;
  low: number;
  high: number;
  count: number;
  avgPredicted: number;
  actualRate: number;
}

export interface WeeklyCalibration {
  week_num: number;
  games: number;
  hits: number;
  hitRate: number;
  brier: number;
}

export interface CalibrationSummary {
  games: number;
  hits: number;
  hitRate: number | null;
  brier: number | null;
  /** 1 - (brier / 0.25): >0 beats a 50/50 coin flip, <0 is worse. */
  brierSkill: number | null;
  avgConfidence: number | null;
  buckets: CalibrationBucket[];
  byWeek: WeeklyCalibration[];
}

export const BASELINE_BRIER = 0.25;

const BUCKET_DEFS: ReadonlyArray<{ label: string; low: number; high: number }> = [
  { label: "50–60%", low: 0.5, high: 0.6 },
  { label: "60–70%", low: 0.6, high: 0.7 },
  { label: "70–80%", low: 0.7, high: 0.8 },
  { label: "80%+", low: 0.8, high: 1.0001 },
];

export function eloToProb(homeElo: number, awayElo: number): number {
  return 1 / (1 + 10 ** ((awayElo - homeElo) / 400));
}

export function brierSkillScore(brier: number): number {
  return 1 - brier / BASELINE_BRIER;
}

export function computeCalibration(games: readonly CalibrationGame[]): CalibrationSummary {
  if (games.length === 0) {
    return {
      games: 0,
      hits: 0,
      hitRate: null,
      brier: null,
      brierSkill: null,
      avgConfidence: null,
      buckets: BUCKET_DEFS.map((b) => ({
        label: b.label,
        low: b.low,
        high: b.high,
        count: 0,
        avgPredicted: (b.low + Math.min(b.high, 1)) / 2,
        actualRate: 0,
      })),
      byWeek: [],
    };
  }

  let hits = 0;
  let brierSum = 0;
  let confSum = 0;
  const bucketAcc = BUCKET_DEFS.map((b) => ({ ...b, count: 0, predSum: 0, wonSum: 0 }));
  const weekAcc = new Map<number, { games: number; hits: number; brierSum: number }>();

  for (const g of games) {
    const pHome = eloToProb(g.home_elo, g.away_elo);
    const y = g.home_won ? 1 : 0;
    const sqErr = (pHome - y) ** 2;
    brierSum += sqErr;

    const favIsHome = pHome >= 0.5;
    const favProb = favIsHome ? pHome : 1 - pHome;
    const favWon = favIsHome ? g.home_won : !g.home_won;
    if (favWon) hits += 1;
    confSum += favProb;

    for (const bucket of bucketAcc) {
      if (favProb >= bucket.low && favProb < bucket.high) {
        bucket.count += 1;
        bucket.predSum += favProb;
        if (favWon) bucket.wonSum += 1;
        break;
      }
    }

    const wk = weekAcc.get(g.week_num) ?? { games: 0, hits: 0, brierSum: 0 };
    wk.games += 1;
    if (favWon) wk.hits += 1;
    wk.brierSum += sqErr;
    weekAcc.set(g.week_num, wk);
  }

  const n = games.length;
  const brier = brierSum / n;

  return {
    games: n,
    hits,
    hitRate: hits / n,
    brier,
    brierSkill: brierSkillScore(brier),
    avgConfidence: confSum / n,
    buckets: bucketAcc.map((b) => ({
      label: b.label,
      low: b.low,
      high: b.high,
      count: b.count,
      avgPredicted: b.count > 0 ? b.predSum / b.count : (b.low + Math.min(b.high, 1)) / 2,
      actualRate: b.count > 0 ? b.wonSum / b.count : 0,
    })),
    byWeek: [...weekAcc.entries()]
      .sort((a, b) => a[0] - b[0])
      .map(([week_num, wk]) => ({
        week_num,
        games: wk.games,
        hits: wk.hits,
        hitRate: wk.hits / wk.games,
        brier: wk.brierSum / wk.games,
      })),
  };
}
