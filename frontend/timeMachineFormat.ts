// Pure, testable helpers for Project Time Machine (ScheduleIQ 2.0 Phase 2).
// Every count/classification/date here is computed server-side by
// update_intelligence.build_update_intelligence() (reused verbatim) — this
// file only labels, sorts, filters, and tags what the API already
// returned. Nothing here recalculates a movement, float, or criticality
// value.

export type MilestoneClassification =
  | "NEWLY_ADDED" | "REMOVED" | "COMPLETED_THIS_PERIOD"
  | "NEWLY_NEGATIVE_FLOAT" | "SLIPPED" | "IMPROVED" | "UNCHANGED";

export const MILESTONE_CLASSIFICATION_LABEL: Record<MilestoneClassification, string> = {
  NEWLY_ADDED: "Newly Added",
  REMOVED: "Removed",
  COMPLETED_THIS_PERIOD: "Completed This Period",
  NEWLY_NEGATIVE_FLOAT: "Newly Negative Float",
  SLIPPED: "Delayed",
  IMPROVED: "Accelerated",
  UNCHANGED: "Unchanged",
};

/** A semantic tone key, not a color — the component maps this to its own
 * theme tokens, so this file never needs to know about colors/theme. */
export type MilestoneTone = "risk" | "delay" | "improve" | "neutral" | "added" | "removed";

export function milestoneClassificationTone(classification: string | null | undefined): MilestoneTone {
  switch (classification) {
    case "SLIPPED": return "delay";
    case "IMPROVED": return "improve";
    case "NEWLY_NEGATIVE_FLOAT": return "risk";
    case "NEWLY_ADDED": return "added";
    case "REMOVED": return "removed";
    default: return "neutral";
  }
}

export function milestoneClassificationLabel(classification: string | null | undefined): string {
  return MILESTONE_CLASSIFICATION_LABEL[(classification as MilestoneClassification)] || "Unavailable";
}

/** "+9d" (later/delayed) / "-7d" (earlier/accelerated) / "—" (unavailable).
 * Calendar days only — this file never fabricates a working-day figure. */
export function formatMovementDays(days: number | null | undefined): string {
  if (days == null) return "—";
  if (days === 0) return "0d";
  return days > 0 ? `+${days}d` : `${days}d`;
}

export type MilestoneRow = {
  activityId: string;
  activityName: string;
  wbs?: string;
  classification: string;
  previousDate?: string | null;
  currentDate?: string | null;
  movementDays?: number | null;
  previousTotalFloat?: number | null;
  currentTotalFloat?: number | null;
  isContractual?: boolean;
};

/** Most-moved first (largest |movementDays|); ties broken by activity id,
 * for a stable, deterministic order the UI never has to second-guess. */
export function sortMilestonesByMovement(rows: MilestoneRow[]): MilestoneRow[] {
  return [...rows].sort((a, b) => {
    const da = Math.abs(a.movementDays ?? 0);
    const db = Math.abs(b.movementDays ?? 0);
    if (db !== da) return db - da;
    return a.activityId.localeCompare(b.activityId);
  });
}

export type MilestoneFilter = {
  search?: string;
  classification?: string;        // "" = all
  contractualOnly?: boolean;
};

export function filterMilestones(rows: MilestoneRow[], filter: MilestoneFilter): MilestoneRow[] {
  const q = (filter.search || "").trim().toLowerCase();
  return rows.filter(r => {
    if (filter.classification && r.classification !== filter.classification) return false;
    if (filter.contractualOnly && !r.isContractual) return false;
    if (q && !(r.activityId.toLowerCase().includes(q) || r.activityName.toLowerCase().includes(q))) return false;
    return true;
  });
}

/** Tags each milestone row with whether it's a user-designated contractual
 * milestone (MilestoneDefinition.activity_id, from the EXISTING
 * Contractual Milestone Tracker) vs. an ordinary schedule milestone — a
 * verified distinction, never inferred from the milestone's name or
 * position. Never assumes every milestone is contractual. */
export function tagContractualMilestones(rows: MilestoneRow[], contractualActivityIds: Set<string>): MilestoneRow[] {
  return rows.map(r => ({ ...r, isContractual: contractualActivityIds.has(r.activityId) }));
}

export type ContributorTier = "observed" | "potentialContributor" | "verifiedDriver";

export const CONTRIBUTOR_TIER_LABEL: Record<ContributorTier, string> = {
  observed: "Observed",
  potentialContributor: "Potential Contributor",
  verifiedDriver: "Verified Driver",
};

/** The one honest sentence for the "Verified Driver" tier in this
 * increment — there is no validated deterministic CPM causation engine
 * yet (that's Phase 3), so this tier is never populated from a heuristic
 * driving-chain result or from correlation alone. */
export const VERIFIED_DRIVER_UNAVAILABLE_NOTE =
  "No verified drivers in this increment — causal validation requires a deterministic CPM analysis (planned for Phase 3: Recovery Simulator). Potential Contributors below are correlated changes only, never a proven cause.";

export type WarningSeverity = "info" | "notice";

/** Every backend warning string is already human-readable; this just picks
 * a display tone for the handful of known phrasings, defaulting to a
 * neutral "notice" for anything else so an unrecognized warning is never
 * silently dropped or mis-colored as an error. */
export function warningTone(warning: string): WarningSeverity {
  return warning.toLowerCase().includes("could not be matched") ? "notice" : "info";
}

// ─── ScheduleIQ 2.0 Phase 2 Analytical Integrity Correction ───────────────
// Criticality (Total-Float-based), verified Longest Path membership, and
// project completion movement are three independent measures from the
// API — these helpers only label what each one already says, never
// re-derive one from another.

export type CompletionMethod = "CONTRACTUAL_COMPLETION_MILESTONE" | "LATEST_COMMON_MILESTONE_PROXY" | "UNAVAILABLE";

export const COMPLETION_METHOD_LABEL: Record<CompletionMethod, string> = {
  CONTRACTUAL_COMPLETION_MILESTONE: "Verified — Contractual Completion Milestone",
  LATEST_COMMON_MILESTONE_PROXY: "Not Verified — Latest Common Milestone (proxy)",
  UNAVAILABLE: "Unavailable",
};

export function completionMethodLabel(method: string | null | undefined): string {
  return COMPLETION_METHOD_LABEL[(method as CompletionMethod)] || "Unavailable";
}

/** Whether a completion-movement result should ever be shown as a signed
 * day count — only when a measure was actually found (never for
 * UNAVAILABLE, which must render as the word "Unavailable", not "0d" or
 * "—" that could be misread as a verified zero). */
export function isCompletionMovementAvailable(method: string | null | undefined): boolean {
  return method === "CONTRACTUAL_COMPLETION_MILESTONE" || method === "LATEST_COMMON_MILESTONE_PROXY";
}

export type LongestPathCoverage = { yes: number; no: number; unavailable: number; unknownLegacy: number; total: number; verifiedCount: number; coveragePct: number | null };

/** "142 of 2,298 verified (6.2%)" / "0 of 2,298 verified — Longest Path
 * data unavailable for this version" — never a bare percentage that could
 * be mistaken for a quality score. */
export function longestPathCoverageLabel(coverage: LongestPathCoverage | null | undefined): string {
  if (!coverage || coverage.total === 0) return "No activities to evaluate.";
  if (coverage.verifiedCount === 0) return `0 of ${coverage.total.toLocaleString()} verified — Longest Path data unavailable for this version.`;
  return `${coverage.verifiedCount.toLocaleString()} of ${coverage.total.toLocaleString()} verified (${coverage.coveragePct}%)`;
}

/** True only when BOTH versions have at least one verified (YES/NO)
 * activity — the minimum bar for a becameOnLongestPath/leftLongestPath
 * count to mean anything at all. Used to decide whether those counts
 * should render as a number or as "Unavailable". */
export function hasAnyVerifiedLongestPathCoverage(previousCoverage?: LongestPathCoverage | null, currentCoverage?: LongestPathCoverage | null): boolean {
  return !!previousCoverage && !!currentCoverage && previousCoverage.verifiedCount > 0 && currentCoverage.verifiedCount > 0;
}
