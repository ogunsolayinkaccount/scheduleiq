// Pure, testable helpers for Project Time Machine — multi-version history
// (ScheduleIQ 2.0 Phase 2C, first increment: version trend, milestone
// evolution, activity history). Every count/classification/date here is
// computed server-side by scheduler/time_machine_history.py (which itself
// reuses classify_total_float_criticality / classify_longest_path_status
// verbatim — see the Phase 2 Analytical Integrity Correction). This file
// only labels, shapes-for-charting, and tags what the API already
// returned. Nothing here recalculates a movement, float, or criticality
// value, and nothing here derives Longest Path from Total Float or vice
// versa.

import { formatMovementDays, type LongestPathCoverage } from "./timeMachineFormat.js";

// ─── Version trend (Criticality & Float Trends tab) ───────────────────────

export type VersionTrendPoint = {
  versionId: string;
  versionLabel: string;
  dataDate: string | null;
  totalActivityCount: number;
  criticalCount: number;
  negativeFloatCount: number;
  longestPathCoverage: LongestPathCoverage;
};

export type VersionTrendStep = {
  fromVersionId: string;
  toVersionId: string;
  activitiesAdded: number;
  activitiesRemoved: number;
  newlyCritical: number;
  noLongerCritical: number;
  becameOnLongestPath: number;
  leftLongestPath: number;
  bothSidesVerifiedLongestPathCount: number;
};

export type VersionTrendResult = {
  engineVersion: string;
  criticalityBasis: string;
  points: VersionTrendPoint[];
  steps: VersionTrendStep[];
};

/** A version's x-axis label — its Data Date when known, otherwise its
 * version label. Never the raw version id, and never a fabricated date
 * for a version that has none. */
export function versionPointLabel(point: { dataDate?: string | null; versionLabel: string }): string {
  return point.dataDate || point.versionLabel;
}

export type TrendChartRow = {
  versionId: string;
  label: string;
  totalActivityCount: number;
  criticalCount: number;
  negativeFloatCount: number;
  /** null when this version has zero verified (YES/NO) Longest Path
   * activities — charted as a gap, never as a drawn zero, which could be
   * misread as "confirmed nothing is on the longest path". */
  longestPathVerifiedCount: number | null;
  longestPathCoveragePct: number | null;
};

export function buildTrendChartRows(points: VersionTrendPoint[]): TrendChartRow[] {
  return points.map((p) => {
    const verified = p.longestPathCoverage.verifiedCount > 0;
    return {
      versionId: p.versionId,
      label: versionPointLabel(p),
      totalActivityCount: p.totalActivityCount,
      criticalCount: p.criticalCount,
      negativeFloatCount: p.negativeFloatCount,
      longestPathVerifiedCount: verified ? p.longestPathCoverage.verifiedCount : null,
      longestPathCoveragePct: verified ? p.longestPathCoverage.coveragePct : null,
    };
  });
}

/** True only when at least one version in the trend has any verified
 * Longest Path coverage at all — governs whether the Longest Path series
 * is drawn or replaced with an explicit "Unavailable" notice. */
export function hasAnyVerifiedLongestPathCoverageInTrend(points: VersionTrendPoint[]): boolean {
  return points.some((p) => p.longestPathCoverage.verifiedCount > 0);
}

/** "+12" / "-4" / "0" — a signed transition count, never implying
 * direction through color alone. */
export function formatSignedCount(n: number): string {
  if (n === 0) return "0";
  return n > 0 ? `+${n}` : `${n}`;
}

export function stepRangeLabel(step: VersionTrendStep, points: VersionTrendPoint[]): string {
  const from = points.find((p) => p.versionId === step.fromVersionId);
  const to = points.find((p) => p.versionId === step.toVersionId);
  const fromLabel = from ? versionPointLabel(from) : step.fromVersionId;
  const toLabel = to ? versionPointLabel(to) : step.toVersionId;
  return `${fromLabel} → ${toLabel}`;
}

/** Longest Path became/left counts are only meaningful once both sides of
 * a step have at least one verified activity — otherwise they'd be
 * silently comparing against legacy/unavailable data. */
export function isLongestPathStepMeaningful(step: VersionTrendStep): boolean {
  return step.bothSidesVerifiedLongestPathCount > 0;
}

// ─── Milestone evolution (Milestone Evolution tab) ────────────────────────

export type MilestoneHistoryRow = {
  versionId: string;
  versionLabel: string;
  dataDate: string | null;
  present: boolean;
  finish?: string | null;
  totalFloat?: number | null;
  baselineVarianceDays?: number | null;
  movementFromPreviousDays?: number | null;
};

export type MilestoneHistoryEntry = {
  activityId: string;
  activityName: string;
  rows: MilestoneHistoryRow[];
  peakDelayDays: number | null;
  currentDelayDays: number | null;
  latestRecoveryDays: number | null;
  hasBaseline: boolean;
  isContractual?: boolean;
};

export function milestoneCategoryLabel(isContractual: boolean | undefined): string {
  return isContractual ? "Contractual Milestone" : "Schedule Milestone";
}

/** The milestone's finish/absence for one version's table cell — never
 * infers completion or a date from an absent row. */
export function milestoneFinishLabel(row: MilestoneHistoryRow): string {
  if (!row.present) return "Not present in this version";
  return row.finish || "—";
}

export function milestoneMovementLabel(row: MilestoneHistoryRow): string {
  if (!row.present) return "—";
  return formatMovementDays(row.movementFromPreviousDays);
}

export type MilestoneStatCard = { label: string; value: string };

/** Peak Delay / Current Delay / Latest Recovery — the three headline
 * figures from the mockup. Peak/Current are only ever rendered as day
 * counts when a baseline was actually supplied; "Latest Recovery" is
 * independent of baseline (it only needs two consecutive present rows). */
export function milestoneStatCards(entry: MilestoneHistoryEntry): MilestoneStatCard[] {
  return [
    { label: "Peak Delay", value: entry.hasBaseline ? formatMovementDays(entry.peakDelayDays) : "No baseline set" },
    { label: "Current Delay", value: entry.hasBaseline ? formatMovementDays(entry.currentDelayDays) : "No baseline set" },
    {
      label: "Latest Recovery",
      value: entry.latestRecoveryDays != null ? `-${entry.latestRecoveryDays}d` : "None observed",
    },
  ];
}

// ─── Activity history (Activity History tab) ──────────────────────────────

export type ActivityHistoryRow = {
  versionId: string;
  versionLabel: string;
  dataDate: string | null;
  present: boolean;
  activityName?: string;
  wbs?: string;
  originalDuration?: number | null;
  remainingDuration?: number | null;
  start?: string | null;
  finish?: string | null;
  actualStart?: string | null;
  actualFinish?: string | null;
  status?: string;
  pctComplete?: number | null;
  pctCompleteType?: string | null;
  totalFloat?: number | null;
  totalFloatCriticality?: boolean | null;
  longestPathStatus?: string;
  calendarId?: string;
  calendarName?: string;
  constraintType?: string;
  constraintDate?: string | null;
  predecessorCount?: number;
  successorCount?: number;
};

export type ActivityHistoryResult = {
  activityId: string;
  firstAppearedIndex: number | null;
  everDisappeared: boolean;
  reappeared: boolean;
  rows: ActivityHistoryRow[];
};

export function activityPresenceLabel(row: ActivityHistoryRow): string {
  return row.present ? "Present" : "Not present in this version";
}

export const LONGEST_PATH_STATUS_LABEL: Record<string, string> = {
  YES: "On Longest Path (verified)",
  NO: "Not on Longest Path (verified)",
  UNAVAILABLE: "Unavailable",
  UNKNOWN_LEGACY: "Unknown (legacy/unverified data)",
};

export function longestPathStatusLabel(status: string | null | undefined): string {
  return LONGEST_PATH_STATUS_LABEL[status || ""] || "Unavailable";
}

export function totalFloatCriticalityLabel(critical: boolean | null | undefined): string {
  if (critical === null || critical === undefined) return "Unavailable";
  return critical ? "Critical (Total Float ≤ 0)" : "Not Critical";
}

/** A one-sentence flag for the appear/disappear/reappear signal — null
 * when the activity was present throughout, so the UI never shows an
 * empty warning banner. */
export function activityLifecycleNote(result: ActivityHistoryResult): string | null {
  if (result.reappeared) {
    return "This activity disappeared from the schedule and later reappeared — verify against the source schedule before relying on its history across the gap.";
  }
  if (result.everDisappeared) {
    return "This activity is missing from at least one version in this range.";
  }
  return null;
}

// ─── Activity search (picker for the Activity History tab) ────────────────

export type ActivitySearchResult = { activityId: string; activityName: string };

export function formatSearchResultLabel(r: ActivitySearchResult): string {
  return `${r.activityId} — ${r.activityName || "(unnamed)"}`;
}
