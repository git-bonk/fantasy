import { describe, expect, it } from "vitest";
import {
  BASELINE_BRIER,
  brierSkillScore,
  computeCalibration,
  eloToProb,
} from "@/lib/model-calibration";

describe("eloToProb", () => {
  it("returns 0.5 for equal ratings", () => {
    expect(eloToProb(1500, 1500)).toBeCloseTo(0.5);
  });

  it("favors higher rated home team symmetrically", () => {
    const p = eloToProb(1600, 1500);
    expect(p).toBeGreaterThan(0.6);
    expect(p + eloToProb(1500, 1600)).toBeCloseTo(1);
  });
});

describe("computeCalibration", () => {
  it("handles empty games cleanly", () => {
    const res = computeCalibration([]);
    expect(res.games).toBe(0);
    expect(res.hitRate).toBeNull();
    expect(res.brier).toBeNull();
    expect(res.brierSkill).toBeNull();
    expect(res.buckets).toHaveLength(4);
    expect(res.byWeek).toEqual([]);
  });

  it("scores coin-flip games at baseline Brier 0.25", () => {
    const res = computeCalibration([
      { week_num: 1, home_elo: 1500, away_elo: 1500, home_won: true },
      { week_num: 1, home_elo: 1500, away_elo: 1500, home_won: false },
    ]);
    expect(res.brier).toBeCloseTo(BASELINE_BRIER);
    expect(res.brierSkill).toBeCloseTo(0);
    expect(res.hitRate).toBeCloseTo(0.5);
  });

  it("buckets favorites correctly and sorts weekly summaries ascending", () => {
    const res = computeCalibration([
      { week_num: 3, home_elo: 1650, away_elo: 1500, home_won: true }, // ~70.3%
      { week_num: 2, home_elo: 1500, away_elo: 1800, home_won: false }, // away ~84.9%
      { week_num: 2, home_elo: 1550, away_elo: 1500, home_won: false }, // home ~57.1% miss
    ]);
    expect(res.games).toBe(3);
    expect(res.hits).toBe(2);
    expect(res.hitRate).toBeCloseTo(2 / 3);
    expect(res.brier!).toBeLessThan(BASELINE_BRIER);
    expect(res.brierSkill).toBeCloseTo(brierSkillScore(res.brier!));
    expect(res.byWeek.map((w) => w.week_num)).toEqual([2, 3]);
    expect(res.buckets.find((b) => b.label === "50–60%")?.count).toBe(1);
    expect(res.buckets.find((b) => b.label === "70–80%")?.count).toBe(1);
    expect(res.buckets.find((b) => b.label === "80%+")?.count).toBe(1);
  });
});
