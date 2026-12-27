import Link from "next/link";
import { Card, CardContent } from "@/components/ui/card";
import { EmptyState } from "@/components/EmptyState";
import { PageHeader } from "@/components/PageHeader";
import { SectionHeader } from "@/components/SectionHeader";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { AwardBadge } from "@/components/cards/AwardBadge";
import { LuckMeter } from "@/components/cards/LuckMeter";
import { MatchupCard } from "@/components/cards/MatchupCard";
import { RecapCard } from "@/components/cards/RecapCard";
import { PowerBlurbs, type PowerBlurbRow } from "@/components/recap/PowerBlurbs";
import { Reveal, Stagger, StaggerItem } from "@/components/motion/Reveal";
import {
  getEloHistory,
  getRecapAwards,
  getRecapLuck,
  getSeasonPowerRankings,
  getSeasons,
  getStreaks,
  getTopPerformers,
} from "@/lib/queries";
import { fmtWeekRange } from "@/lib/format";
import { getRevealState } from "@/lib/reveal";
import { resolveSeason } from "@/lib/resolve-season";
import { getRecapMatchups } from "@/lib/recap";
import { powerBlurb, type PowerBlurbInput } from "@/lib/power-blurbs";
import type { RecapMatchupRow } from "@/lib/types";

interface RecapPageProps {
  searchParams: Promise<{ year?: string; week?: string }>;
}

export default async function RecapPage({ searchParams }: RecapPageProps) {
  const ctx = await resolveSeason(searchParams);
  const { seasonId, weekNum, weeks, year } = ctx;

  const seasons = getSeasons();
  const prevSeason = seasons.find((s) => s.year < year);
  const prevSeasonAction = prevSeason ? (
    <Link
      href={`/recap?year=${prevSeason.year}`}
      className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-900/60 px-3 py-1.5 text-xs font-semibold text-zinc-300 transition-colors hover:border-zinc-700 hover:text-emerald-400"
    >
      View {prevSeason.year} instead
    </Link>
  ) : undefined;

  const results = await getRecapMatchups(seasonId, weekNum);
  const playedResults = results.filter((m) => !(m.home_score === 0 && m.away_score === 0));
  const revealed = await getRevealState();
  const awards = await getRecapAwards(seasonId, weekNum);
  const luck = await getRecapLuck(seasonId, weekNum);
  const maxAbs = Math.max(...luck.map((l) => Math.abs(l.luck_score)), 0.01);
  const selectedWeek = weeks.find((w) => w.week_num === weekNum);
  const weekLabel = selectedWeek?.label ?? `Week ${weekNum}`;
  const weekRange = fmtWeekRange(selectedWeek?.start_date, selectedWeek?.end_date);
  const isPlayoffWeek = selectedWeek?.is_playoff === 1;

  const featured = playedResults.reduce<RecapMatchupRow | null>((best, m) => {
    const combined = m.home_score + m.away_score;
    const bestCombined = best ? best.home_score + best.away_score : -1;
    return combined > bestCombined ? m : best;
  }, null);
  const allScores = playedResults.flatMap((m) => [m.home_score, m.away_score]);
  const leagueAvg = allScores.length
    ? allScores.reduce((sum, s) => sum + s, 0) / allScores.length
    : 0;
  const topScorer = (await getTopPerformers(seasonId, weekNum))[0] ?? null;
  const biggestBust = awards.find((a) => a.type === "BIGGEST_BUST") ?? null;
  const seasonYear =
    seasons.find((s) => s.id === seasonId)?.year ?? new Date().getFullYear();

  const rankings = await getSeasonPowerRankings(seasonId);
  const history = await getEloHistory(seasonId);
  const streaks = await getStreaks(seasonId, weekNum);

  const ratingAtWeek = (wk: number) =>
    new Map(history.filter((h) => h.week_num === wk).map((h) => [h.id, h.rating]));
  const curRatings = ratingAtWeek(weekNum);
  const prevRatings = ratingAtWeek(weekNum - 1);

  const prevOrder = [...rankings]
    .filter((t) => prevRatings.has(t.id))
    .sort((a, b) => (prevRatings.get(b.id) ?? 0) - (prevRatings.get(a.id) ?? 0));
  const prevRankByTeam = new Map(prevOrder.map((t, i) => [t.id, i + 1]));

  const streakByTeam = new Map(
    streaks.map((s) => [s.team_id, { kind: s.type, count: s.streak }])
  );
  const luckByTeam = new Map(luck.map((l) => [l.id, l.luck_score]));
  const weeklyPoints = new Map<number, number>();
  for (const m of playedResults) {
    weeklyPoints.set(m.hid, m.home_score);
    weeklyPoints.set(m.aid, m.away_score);
  }

  const powerOrder = [...rankings].sort((a, b) => {
    const ra = curRatings.get(a.id);
    const rb = curRatings.get(b.id);
    if (ra === undefined && rb === undefined) return 0;
    if (ra === undefined) return 1;
    if (rb === undefined) return -1;
    return rb - ra;
  });

  const powerRows: PowerBlurbRow[] = powerOrder.map((team, i) => {
    const rank = i + 1;
    const blurbInput: PowerBlurbInput = {
      rank,
      prevRank: prevRankByTeam.get(team.id) ?? null,
      points: weeklyPoints.get(team.id) ?? team.points_for,
      streak: streakByTeam.get(team.id) ?? { kind: "W", count: 0 },
      luckScore: luckByTeam.get(team.id) ?? null,
    };
    return {
      teamId: team.id,
      name: team.name,
      color: team.color,
      rank,
      blurb: powerBlurb(blurbInput),
    };
  });

  return (
    <div className="space-y-6">
      <PageHeader
        title="Weekly Recap"
        subtitle={`${weekLabel}${weekRange ? ` · ${weekRange}` : ""}${isPlayoffWeek ? " · Playoffs" : ""}`}
      />

      <Reveal>
        <Tabs defaultValue="highlights">
          <TabsList className="flex-wrap">
            <TabsTrigger value="highlights">Highlights</TabsTrigger>
            <TabsTrigger value="results">Results</TabsTrigger>
            {powerRows.length > 0 && (
              <TabsTrigger value="rankings">Power Rankings</TabsTrigger>
            )}
            <TabsTrigger value="luck">Luck Meter</TabsTrigger>
          </TabsList>

          <TabsContent value="highlights" className="mt-4 space-y-6">
            <section>
              <div className="mb-3">
                <SectionHeader title="Share This Week" />
              </div>
              <div className="flex justify-center rounded-2xl border border-zinc-800/60 bg-zinc-950/40 p-6 sm:p-8">
                <RecapCard
                  weekLabel={weekLabel}
                  seasonYear={seasonYear}
                  leagueName="Fantasy NFL"
                  featured={featured}
                  awards={awards}
                  topScorer={topScorer}
                  biggestBust={biggestBust}
                  leagueAvg={leagueAvg}
                />
              </div>
            </section>

            <section>
              <div className="mb-3">
                <SectionHeader title="Awards" />
              </div>
              {awards.length === 0 ? (
                <EmptyState
                  message="No awards recorded for this week."
                  action={prevSeasonAction}
                />
              ) : (
                <Stagger className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3" stagger={0.05}>
                  {awards.map((a, i) => (
                    <StaggerItem key={`${a.type}-${i}`}>
                      <AwardBadge award={a} />
                    </StaggerItem>
                  ))}
                </Stagger>
              )}
            </section>
          </TabsContent>

          <TabsContent value="results" className="mt-4 space-y-3">
            <SectionHeader
              title="Results"
              description="Final scores with matchup narrative tags."
            />
            {results.length === 0 ? (
              <EmptyState
                message="No matchups recorded for this week."
                action={prevSeasonAction}
              />
            ) : (
              <Stagger className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3" stagger={0.05}>
                {results.map((m) => (
                  <StaggerItem key={m.id}>
                    <MatchupCard matchup={m} tag={m.tag} revealed={revealed} />
                  </StaggerItem>
                ))}
              </Stagger>
            )}
          </TabsContent>

          {powerRows.length > 0 && (
            <TabsContent value="rankings" className="mt-4 space-y-3">
              <SectionHeader
                title="Power Rankings"
                description="Auto-generated Elo takeaways for the week."
              />
              <PowerBlurbs rows={powerRows} />
            </TabsContent>
          )}

          <TabsContent value="luck" className="mt-4 space-y-3">
            <SectionHeader
              title="Luck Meter"
              description="Actual wins minus expected (all-play) wins. Positive means a team outperformed its projected win total."
            />
            {luck.length === 0 ? (
              <EmptyState
                message={
                  isPlayoffWeek
                    ? "Luck scores are calculated for regular-season weeks only."
                    : "No luck data recorded for this week."
                }
              />
            ) : (
              <Card className="border border-zinc-800 bg-zinc-900/60 py-0 ring-0">
                <CardContent className="pt-4 pb-4">
                  <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
                    {luck.map((l) => (
                      <LuckMeter key={l.id} luck={l} maxAbs={maxAbs} />
                    ))}
                  </div>
                </CardContent>
              </Card>
            )}
          </TabsContent>
        </Tabs>
      </Reveal>
    </div>
  );
}
