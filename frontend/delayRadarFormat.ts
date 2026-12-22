// Predictive Delay Radar's own small formatting/filtering helpers —
// pulled out of DelayRadar.tsx so they are unit-testable without a
// React/DOM harness, matching the dashboardFormat.ts/recoveryGanttFormat.ts
// pattern. Every warning value these functions operate on still comes
// verbatim from delay_radar_engine.py's build_early_warnings — nothing
// here recalculates a score, severity, or confidence.

export type DelayRadarWarning = {
  warningId: string;
  category: string;
  severity: string;
  confidence: string;
  entityId: string;
  riskScore: number;
  entityType?: string;
  activityStatus?: string | null;
};

export type WarningFilters = {
  severity?: string;
  category?: string;
  confidence?: string;
  entityType?: string;
  activityStatus?: string;
};

// Applies every supplied filter as an AND — an empty/undefined filter
// value means "no restriction on this dimension", never "match
// nothing". activityStatus is only ever populated on FLOAT_EROSION/
// PROCUREMENT_RISK warnings (update_intelligence's own _activity_status)
// — filtering to a specific status on a warning category that never
// carries one (e.g. LOGIC_CHANGE) correctly excludes it, since this
// mechanism never fabricates a status that was never observed.
export function filterWarnings(warnings: DelayRadarWarning[], filters: WarningFilters): DelayRadarWarning[] {
  return warnings.filter(w =>
    (!filters.severity || w.severity === filters.severity) &&
    (!filters.category || w.category === filters.category) &&
    (!filters.confidence || w.confidence === filters.confidence) &&
    (!filters.entityType || w.entityType === filters.entityType) &&
    (!filters.activityStatus || w.activityStatus === filters.activityStatus)
  );
}

// Warning COUNT vs. unique ENTITY count — one entity can legitimately
// carry warnings in more than one category (e.g. FLOAT_EROSION and a
// separate MILESTONE_FORECAST_DETERIORATION on the same id), so these
// two numbers are never interchangeable; this computes the second from
// a raw warnings list the same way the backend's own uniqueEntityCount
// does, for client-side displays that only have a filtered subset.
export function countUniqueEntities(warnings: DelayRadarWarning[]): number {
  return new Set(warnings.map(w => w.entityId)).size;
}

// Server statuses are SCREAMING_SNAKE_CASE (e.g. "MITIGATION_PLANNED")
// — never shown raw in the UI.
export function formatRiskStatusLabel(status: string | null | undefined): string {
  if (!status) return "Not acknowledged";
  return status.replace(/_/g, " ");
}

// A confidence level of INFERRED (never VERIFIED/OBSERVED) means the
// entity's own classification — not necessarily the underlying evidence
// — came from a heuristic (e.g. activity-name keyword matching) and
// should be flagged for human review before being relied on.
export function needsClassificationReview(confidence: string): boolean {
  return confidence === "INFERRED";
}

// Sorts by risk score descending, same convention the backend's own
// `warnings` list already uses — provided so a client-side re-sort
// (e.g. after a filter) never silently drifts from that convention.
export function sortByRiskScoreDescending<T extends { riskScore: number }>(warnings: T[]): T[] {
  return [...warnings].sort((a, b) => b.riskScore - a.riskScore);
}

export type NavigationTarget = { key: "timeMachine" | "qualityGate" | "criticalPath" | "riskRegister"; label: string };

// Cross-module navigation (ScheduleIQ 2.0 Phase 4C item 6) — pure
// decision logic for which EXISTING destination page(s) make sense for
// a given warning, pulled out of DelayRadar.tsx so this routing
// decision is unit-testable without a React/DOM harness (no component
// test runner exists in this environment). A warning's own entityType/
// category/severity ALONE decide the targets — never a new per-warning
// field, never a guess about identity the warning doesn't already carry.
export function navigationTargetsFor(w: { entityType: string; category: string; severity: string }): NavigationTarget[] {
  const targets: NavigationTarget[] = [];
  if (w.entityType === "MILESTONE" || w.entityType === "ACTIVITY") {
    targets.push({ key: "timeMachine", label: "Time Machine" });
  }
  if (w.category === "SCHEDULE_QUALITY_DETERIORATION") {
    targets.push({ key: "qualityGate", label: "Quality Gate" });
  }
  if (w.category === "FLOAT_EROSION" && (w.severity === "CRITICAL" || w.severity === "HIGH")) {
    targets.push({ key: "criticalPath", label: "Critical Path" });
  }
  if (w.entityType !== "PROJECT") {
    targets.push({ key: "riskRegister", label: "Risk Register" });
  }
  return targets;
}
