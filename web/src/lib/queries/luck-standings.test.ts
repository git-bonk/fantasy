import { describe, expect, it } from "vitest";
import { rankLuckAdjusted, type LuckStandingInput } from "@/lib/queries/luck-standings";

const row = (overrides: Partial<LuckStandingInput> & { id: number }): LuckStandingInput => ({
  name: `Team ${overrides.id}`,
  abbrev: `T${overrides.id}`,
  color: "#10b981",
  actual_wins: 0,
  expected_wins: 0,
  luck_score: 0,
  wins: 0,
  losses: 0,
  ties: 0,
  median_wins: 0,
  median_losses: 0,
  median_ties: 0,
  points_for: 1000,
  ...overrides,
});

describe("rankLuckAdjusted", () => {
  it("orders by expected wins and computes positive shift for unlucky teams", () => {
    const out = rankLuckAdjusted([
      row({ id: 1, actual_wins: 10, expected_wins: 6.5, luck_score: 3.5, points_for: 1500 }),
      row({ id: 2, actual_wins: 7, expected_wins: 10.2, luck_score: -3.2, points_for: 1700 }),
      row({ id: 3, actual_wins: 8, expected_wins: 8.1, luck_score: -0.1, points_for: 1600 }),
    ]);

    expect(out.map((r) => r.id)).toEqual([2, 3, 1]);
    expect(out[0]).toMatchObject({ actualRank: 3, expectedRank: 1, rankShift: 2 });
    expect(out[1]).toMatchObject({ actualRank: 2, expectedRank: 2, rankShift: 0 });
    expect(out[2]).toMatchObject({ actualRank: 1, expectedRank: 3, rankShift: -2 });
  });

  it("breaks expected-win ties by points for", () => {
    const out = rankLuckAdjusted([
      row({ id: 1, actual_wins: 5, expected_wins: 5, points_for: 1200 }),
      row({ id: 2, actual_wins: 5, expected_wins: 5, points_for: 1400 }),
    ]);
    expect(out.map((r) => r.id)).toEqual([2, 1]);
  });
});
