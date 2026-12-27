import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { PageHeader } from "@/components/PageHeader";
import { SectionHeader } from "@/components/SectionHeader";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Reveal } from "@/components/motion/Reveal";
import { EloLineChart } from "@/components/charts/EloLineChart";
import { CoachRatingsTable } from "@/components/rankings/CoachRatingsTable";
import { LuckStandingsTable } from "@/components/rankings/LuckStandingsTable";
import { RankingsTable } from "@/components/rankings/RankingsTable";
import { ReportCards } from "@/components/rankings/ReportCards";
import {
  getCoachLeaderboard,
  getEloHistory,
  getLuckAdjustedStandings,
  getMaxRegularWeek,
  getSeasonPowerRankings,
  getSeasonReportCards,
} from "@/lib/queries";
import { getRevealState } from "@/lib/reveal";
import { resolveSeason } from "@/lib/resolve-season";

export default async function RankingsPage({
  searchParams,
}: {
  searchParams: Promise<{ year?: string; week?: string }>;
}) {
  const ctx = await resolveSeason(searchParams);
  const seasonId = ctx.seasonId;
  const [rankings, history, luckStandings, coach, reportCards, revealed] = await Promise.all([
    getSeasonPowerRankings(seasonId),
    getEloHistory(seasonId),
    getLuckAdjustedStandings(seasonId),
    getCoachLeaderboard(seasonId),
    getSeasonReportCards(seasonId),
    getRevealState(),
  ]);

  const maxRegWeek = getMaxRegularWeek(seasonId);
  const prevWeek = maxRegWeek - 1;

  const deltas: Record<number, number> = {};
  const prevRating = new Map<number, number>();
  for (const h of history) {
    if (h.week_num === prevWeek) prevRating.set(h.id, h.rating);
  }
  for (const team of rankings) {
    const prev = prevRating.get(team.id);
    deltas[team.id] = prev !== undefined ? team.rating - prev : 0;
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="Season Power Rankings"
        subtitle="Per-team Elo, luck-adjusted standings, coach efficiency, and report cards"
      />

      <Reveal>
        <Tabs defaultValue="power">
          <TabsList className="flex-wrap">
            <TabsTrigger value="power">Power Rankings</TabsTrigger>
            <TabsTrigger value="luck">Luck-Adjusted</TabsTrigger>
            <TabsTrigger value="coach">Coach Ratings</TabsTrigger>
            <TabsTrigger value="cards">Report Cards</TabsTrigger>
          </TabsList>

          <TabsContent value="power" className="mt-4 space-y-6">
            <Card className="border border-zinc-800 bg-zinc-900/60 py-0 ring-0">
              <CardHeader className="border-b border-zinc-800 pb-3">
                <CardTitle className="font-display">Elo Movement</CardTitle>
              </CardHeader>
              <CardContent className="pt-4">
                <EloLineChart history={history} />
              </CardContent>
            </Card>

            <Card className="border border-zinc-800 bg-zinc-900/60 py-0 ring-0">
              <CardContent className="p-0">
                <RankingsTable rankings={rankings} deltas={deltas} revealed={revealed} />
              </CardContent>
            </Card>
          </TabsContent>

          <TabsContent value="luck" className="mt-4 space-y-4">
            <SectionHeader
              title="Luck-Adjusted Standings"
              description="Regular-season H2H wins vs. expected (all-play) wins. Positive shift means a team deserved a better H2H rank."
            />
            <Card className="border border-zinc-800 bg-zinc-900/60 py-0 ring-0">
              <CardContent className="p-0">
                <LuckStandingsTable rows={luckStandings} revealed={revealed} />
              </CardContent>
            </Card>
          </TabsContent>

          <TabsContent value="coach" className="mt-4 space-y-4">
            <SectionHeader
              title="Coach Ratings"
              description="Actual starter points vs. hindsight-optimal lineup each week."
            />
            <Card className="border border-zinc-800 bg-zinc-900/60 py-0 ring-0">
              <CardContent className="p-0">
                <CoachRatingsTable rows={coach} revealed={revealed} />
              </CardContent>
            </Card>
          </TabsContent>

          <TabsContent value="cards" className="mt-4 space-y-4">
            <SectionHeader
              title="Season Report Cards"
              description="Composite percentile grades across scoring, luck, activity, waivers, and consistency."
            />
            <Card className="border border-zinc-800 bg-zinc-900/60 py-0 ring-0">
              <CardContent className="p-0">
                <ReportCards cards={reportCards} />
              </CardContent>
            </Card>
          </TabsContent>
        </Tabs>
      </Reveal>
    </div>
  );
}
