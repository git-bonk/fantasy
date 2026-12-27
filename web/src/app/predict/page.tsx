import Link from "next/link";
import { Activity, Check, Gauge, Target, TrendingUp, X } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState } from "@/components/EmptyState";
import { PageHeader } from "@/components/PageHeader";
import { SectionHeader } from "@/components/SectionHeader";
import { StatCard } from "@/components/cards/StatCard";
import { CalibrationChart } from "@/components/charts/CalibrationChart";
import { WinProbBar } from "@/components/charts/WinProbBar";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Reveal, Stagger, StaggerItem } from "@/components/motion/Reveal";
import { getModelCalibration, getPredictData, getSeasons } from "@/lib/queries";
import { resolveSeason } from "@/lib/resolve-season";
import { BASELINE_BRIER, eloToProb, type CalibrationSummary } from "@/lib/model-calibration";
import { fmtPct, fmtPts, fmtWeekRange } from "@/lib/format";
import { cn } from "@/lib/utils";
import type { PredictMatchupRow } from "@/lib/types";

interface PredictPageProps {
  searchParams: Promise<{ year?: string; week?: string }>;
}

function CalibrationPanel({ summary, label }: { summary: CalibrationSummary; label: string }) {
  const skillPct = summary.brierSkill != null ? Math.round(summary.brierSkill * 1000) / 10 : 0;
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 xl:grid-cols-4">
        <StatCard
          label="Hit Rate"
          value={summary.hitRate != null ? summary.hitRate * 100 : 0}
          decimals={1}
          suffix="%"
          icon={Target}
          accent="#10b981"
          sub={`${summary.hits}/${summary.games} favorites won`}
        />
        <StatCard
          label="Brier Score"
          value={summary.brier ?? 0}
          decimals={3}
          icon={Gauge}
          accent="#38bdf8"
          sub={`baseline ${BASELINE_BRIER.toFixed(2)} (lower is better)`}
        />
        <StatCard
          label="Skill vs Coin Flip"
          value={skillPct}
          decimals={1}
          suffix="%"
          icon={TrendingUp}
          accent={skillPct >= 0 ? "#10b981" : "#f43f5e"}
          sub={skillPct >= 0 ? "beats 50/50 baseline" : "below 50/50 baseline"}
        />
        <StatCard
          label="Avg Confidence"
          value={summary.avgConfidence != null ? summary.avgConfidence * 100 : 0}
          decimals={1}
          suffix="%"
          icon={Activity}
          accent="#a855f7"
          sub={`${summary.games} decided games (${label})`}
        />
      </div>

      <Card className="border border-zinc-800 bg-zinc-900/60 py-0 ring-0">
        <CardHeader className="border-b border-zinc-800 pb-3">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <CardTitle className="font-display">Calibration Curve</CardTitle>
            <p className="text-xs text-zinc-500">
              Bars = actual win % · Line = avg predicted %
            </p>
          </div>
        </CardHeader>
        <CardContent className="pt-4">
          <CalibrationChart buckets={summary.buckets} />
        </CardContent>
      </Card>
    </div>
  );
}

export default async function PredictPage({ searchParams }: PredictPageProps) {
  const ctx = await resolveSeason(searchParams);
  const { seasonId, weeks, year, weekNum } = ctx;

  const prevSeason = getSeasons().find((s) => s.year < year);
  const prevSeasonAction = prevSeason ? (
    <Link
      href={`/predict?year=${prevSeason.year}`}
      className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-900/60 px-3 py-1.5 text-xs font-semibold text-zinc-300 transition-colors hover:border-zinc-700 hover:text-emerald-400"
    >
      View {prevSeason.year} instead
    </Link>
  ) : undefined;

  const calibration = getModelCalibration(seasonId);
  const selectedWeek = weeks.find((w) => w.week_num === weekNum);
  const weekLabel = selectedWeek?.label ?? `Week ${weekNum}`;
  const weekRange = fmtWeekRange(selectedWeek?.start_date, selectedWeek?.end_date);

  const rawMatchups = await getPredictData(seasonId, weekNum);
  const withProbs = rawMatchups
    .filter((m) => m.winner_team_id !== null && !(m.home_score === 0 && m.away_score === 0))
    .map((m: PredictMatchupRow) => {
      const hElo = m.h_elo ?? 1500;
      const aElo = m.a_elo ?? 1500;
      const homeProb = eloToProb(hElo, aElo);
      const favoriteIsHome = homeProb >= 0.5;
      const favoriteId = favoriteIsHome ? m.hid : m.aid;
      const correct = m.winner_team_id === favoriteId;
      return { ...m, h_elo: hElo, a_elo: aElo, homeProb, correct };
    });

  const correctCount = withProbs.filter((m) => m.correct).length;

  return (
    <div className="space-y-8">
      <PageHeader
        title="Model"
        subtitle={`${weekLabel}${weekRange ? ` · ${weekRange}` : ""} · Elo win-probability accuracy & calibration`}
      />

      <Reveal>
        <Tabs defaultValue="season">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <SectionHeader
              title="Calibration"
              description="Pre-game Elo probabilities vs. realized outcomes (Weeks 2+)."
            />
            <TabsList>
              <TabsTrigger value="season">{year}</TabsTrigger>
              <TabsTrigger value="all-time">All-Time</TabsTrigger>
            </TabsList>
          </div>
          <TabsContent value="season" className="mt-4">
            <CalibrationPanel summary={calibration.season} label={`${year}`} />
          </TabsContent>
          <TabsContent value="all-time" className="mt-4">
            <CalibrationPanel summary={calibration.allTime} label="All-Time" />
          </TabsContent>
        </Tabs>
      </Reveal>

      {calibration.season.byWeek.length > 0 && (
        <Reveal delay={0.05}>
          <section className="space-y-3">
            <SectionHeader title="Weekly Accuracy" />
            <div className="grid grid-cols-3 gap-2 sm:grid-cols-5 lg:grid-cols-7">
              {calibration.season.byWeek.map((wk) => (
                <Link
                  key={wk.week_num}
                  href={`/predict?year=${year}&week=${wk.week_num}`}
                  className={cn(
                    "rounded-lg border px-2.5 py-2 text-center transition-colors hover:border-zinc-600",
                    wk.week_num === weekNum
                      ? "border-emerald-500/50 bg-emerald-500/10"
                      : "border-zinc-800 bg-zinc-900/60"
                  )}
                >
                  <p className="font-mono text-[10px] text-zinc-500">W{wk.week_num}</p>
                  <p className="mt-0.5 font-mono text-sm font-bold tabular-nums text-zinc-200">
                    {wk.hits}/{wk.games}
                  </p>
                  <p className="font-mono text-[10px] tabular-nums text-sky-400">
                    {fmtPct(wk.hitRate)} · {wk.brier.toFixed(2)}
                  </p>
                </Link>
              ))}
            </div>
          </section>
        </Reveal>
      )}

      <section className="space-y-4">
        <SectionHeader
          title={`${weekLabel} Matchups`}
          description={
            weekNum === 1
              ? "Week 1 starts every team at 1500 Elo (50/50 baseline) and is excluded from calibration."
              : undefined
          }
        />
        {withProbs.length === 0 ? (
          <Reveal>
            <EmptyState
              message="No decided matchup data available for this week."
              action={prevSeasonAction}
            />
          </Reveal>
        ) : (
          <>
            <Reveal>
              <div className="flex items-center gap-3 rounded-xl border border-zinc-800 bg-zinc-900/60 px-4 py-3">
                <span className="font-display text-2xl font-bold tabular-nums text-emerald-500">
                  {correctCount}/{withProbs.length}
                </span>
                <p className="text-sm text-zinc-400">
                  favorites correctly predicted by the Elo model this week
                </p>
              </div>
            </Reveal>

            <Stagger className="grid grid-cols-1 gap-4 lg:grid-cols-2" stagger={0.05}>
              {withProbs.map((m) => (
                <StaggerItem key={m.id}>
                  <Card className="border border-zinc-800 bg-zinc-900/60 py-0 ring-0 transition-colors hover:border-zinc-700">
                    <CardContent className="p-4">
                      <div className="mb-3 flex items-center justify-between">
                        <div className="flex items-center gap-2 text-sm font-semibold">
                          <span style={{ color: m.acolor }}>{m.aabb}</span>
                          <span className="text-zinc-600">@</span>
                          <span style={{ color: m.hcolor }}>{m.habb}</span>
                        </div>
                        <span
                          className={cn(
                            "flex items-center gap-1 rounded-md px-2 py-0.5 text-[11px] font-semibold",
                            m.correct
                              ? "bg-emerald-500/10 text-emerald-500"
                              : "bg-rose-500/10 text-rose-500"
                          )}
                        >
                          {m.correct ? (
                            <Check className="h-3 w-3" />
                          ) : (
                            <X className="h-3 w-3" />
                          )}
                          {m.correct ? "Hit" : "Miss"}
                        </span>
                      </div>

                      <WinProbBar
                        homeProb={m.homeProb}
                        homeColor={m.hcolor}
                        awayColor={m.acolor}
                        homeAbbrev={m.habb}
                        awayAbbrev={m.aabb}
                      />

                      <div className="mt-3 flex items-center justify-between border-t border-zinc-800 pt-3">
                        <span className="text-[11px] tracking-wider text-zinc-500 uppercase">
                          Final
                        </span>
                        <span className="font-mono text-sm font-bold tabular-nums">
                          <span style={{ color: m.acolor }}>{fmtPts(m.away_score)}</span>
                          <span className="mx-2 text-zinc-600">–</span>
                          <span style={{ color: m.hcolor }}>{fmtPts(m.home_score)}</span>
                        </span>
                      </div>
                    </CardContent>
                  </Card>
                </StaggerItem>
              ))}
            </Stagger>
          </>
        )}
      </section>
    </div>
  );
}
