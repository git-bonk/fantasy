export function fmtPts(n: number | null | undefined): string {
  if (n == null) return "—";
  return n.toFixed(2);
}

export function fmtRecord(w: number, l: number, t: number): string {
  if (t > 0) return `${w}-${l}-${t}`;
  return `${w}-${l}`;
}

export function fmtMedianSplit(
  wins: number | null | undefined,
  losses: number | null | undefined,
  ties: number | null | undefined,
  medianWins: number | null | undefined,
  medianLosses: number | null | undefined,
  medianTies: number | null | undefined
): string | null {
  const mw = medianWins ?? 0;
  const ml = medianLosses ?? 0;
  const mt = medianTies ?? 0;
  if (mw + ml + mt === 0) return null;
  const hw = (wins ?? 0) - mw;
  const hl = (losses ?? 0) - ml;
  const ht = (ties ?? 0) - mt;
  return `H2H ${fmtRecord(hw, hl, ht)} · Med ${fmtRecord(mw, ml, mt)}`;
}

export function fmtPct(n: number | null | undefined): string {
  if (n == null) return "—";
  return `${Math.round(n * 100)}%`;
}

export function fmtDate(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  return d.toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });
}

export function fmtWeekRange(
  startIso: string | null | undefined,
  endIso: string | null | undefined
): string | null {
  if (!startIso) return null;
  const fmt = new Intl.DateTimeFormat("en-US", {
    month: "short",
    day: "numeric",
    timeZone: "America/Chicago",
  });
  const start = new Date(startIso);
  if (Number.isNaN(start.getTime())) return null;
  if (!endIso) return fmt.format(start);
  const end = new Date(endIso);
  if (Number.isNaN(end.getTime())) return fmt.format(start);
  const s = fmt.format(start);
  const e = fmt.format(end);
  return s === e ? s : `${s} – ${e}`;
}

const OWNER_PALETTE = ["#10b981", "#fbbf24", "#38bdf8", "#a855f7", "#f43f5e", "#14b8a6", "#f97316"];

export function ownerColor(id: string): string {
  let hash = 0;
  for (let i = 0; i < id.length; i++) hash = (hash * 31 + id.charCodeAt(i)) | 0;
  return OWNER_PALETTE[Math.abs(hash) % OWNER_PALETTE.length];
}

export function initials(name: string): string {
  return name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((p) => p[0]?.toUpperCase() ?? "")
    .join("");
}
