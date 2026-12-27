import { ArrowDown, ArrowUp, Minus } from "lucide-react";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { AliasTag } from "@/components/cards/AliasTag";
import { EmptyState } from "@/components/EmptyState";
import { TeamLink } from "@/components/links/TeamLink";
import { AnimatedRow } from "@/components/motion/Reveal";
import { fmtMedianSplit, fmtRecord } from "@/lib/format";
import type { LuckStandingRow } from "@/lib/queries/luck-standings";
import { cn } from "@/lib/utils";

interface LuckStandingsTableProps {
  rows: LuckStandingRow[];
  revealed: boolean;
}

export function LuckStandingsTable({ rows, revealed }: LuckStandingsTableProps) {
  if (rows.length === 0) {
    return <EmptyState message="Luck-adjusted standings appear once regular-season games are played." />;
  }

  return (
    <div className="overflow-x-auto">
      <Table>
        <TableHeader>
          <TableRow className="border-zinc-800 hover:bg-transparent">
            <TableHead className="w-14 text-zinc-500">Rank</TableHead>
            <TableHead className="text-zinc-500">Team</TableHead>
            <TableHead className="text-right text-zinc-500">Actual H2H</TableHead>
            <TableHead className="text-right text-zinc-500">Expected</TableHead>
            <TableHead className="text-right text-zinc-500">Luck</TableHead>
            <TableHead className="pr-4 text-right text-zinc-500">Shift</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {rows.map((r, i) => {
            const isLucky = r.luck_score >= 0;
            const medSplit = fmtMedianSplit(
              r.wins,
              r.losses,
              r.ties,
              r.median_wins,
              r.median_losses,
              r.median_ties
            );
            return (
              <AnimatedRow
                key={r.id}
                delay={i * 0.03}
                className="border-zinc-800/70 transition-colors hover:bg-foreground/[0.03]"
              >
                <TableCell className="py-3">
                  <span
                    className={cn(
                      "flex h-7 w-7 items-center justify-center rounded-lg font-mono text-xs font-bold tabular-nums",
                      i === 0 ? "bg-amber-400/15 text-amber-400" : "bg-zinc-800 text-zinc-400"
                    )}
                  >
                    {r.expectedRank}
                  </span>
                </TableCell>
                <TableCell className="py-3">
                  <TeamLink
                    teamId={r.id}
                    className="group flex items-center gap-2.5"
                  >
                    <span
                      className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg font-display text-[10px] font-bold"
                      style={{ backgroundColor: `${r.color}1f`, color: r.color }}
                    >
                      {r.abbrev}
                    </span>
                    {revealed ? (
                      <span className="font-semibold transition-colors group-hover:text-emerald-400">
                        {r.name}
                      </span>
                    ) : (
                      <AliasTag label={r.name} />
                    )}
                  </TeamLink>
                </TableCell>
                <TableCell className="py-3 text-right font-mono text-sm tabular-nums text-zinc-300">
                  <div>{r.actual_wins.toFixed(1)} W</div>
                  <div className="text-[10px] text-zinc-500">
                    H2H #{r.actualRank}
                    {medSplit ? ` · Off. ${fmtRecord(r.wins, r.losses, r.ties)}` : ""}
                  </div>
                </TableCell>
                <TableCell className="py-3 text-right font-mono text-sm font-semibold tabular-nums text-sky-400">
                  {r.expected_wins.toFixed(1)}
                </TableCell>
                <TableCell
                  className={cn(
                    "py-3 text-right font-mono text-sm font-semibold tabular-nums",
                    isLucky ? "text-emerald-500" : "text-rose-500"
                  )}
                >
                  {isLucky ? "+" : ""}
                  {r.luck_score.toFixed(2)}
                </TableCell>
                <TableCell className="py-3 pr-4 text-right">
                  <span
                    className={cn(
                      "inline-flex items-center gap-1 font-mono text-xs font-semibold tabular-nums",
                      r.rankShift > 0
                        ? "text-rose-400"
                        : r.rankShift < 0
                          ? "text-emerald-400"
                          : "text-zinc-500"
                    )}
                    title={`H2H rank #${r.actualRank} → Expected rank #${r.expectedRank}`}
                  >
                    {r.rankShift > 0 ? (
                      <ArrowUp className="h-3.5 w-3.5" />
                    ) : r.rankShift < 0 ? (
                      <ArrowDown className="h-3.5 w-3.5" />
                    ) : (
                      <Minus className="h-3.5 w-3.5" />
                    )}
                    {r.rankShift === 0 ? "0" : `${r.rankShift > 0 ? "+" : ""}${r.rankShift}`}
                  </span>
                </TableCell>
              </AnimatedRow>
            );
          })}
        </TableBody>
      </Table>
    </div>
  );
}
