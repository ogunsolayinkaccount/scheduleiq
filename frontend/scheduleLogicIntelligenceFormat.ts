// Pure, testable helpers for Schedule Logic Intelligence — relationship,
// calendar, and WBS deep comparison (ScheduleIQ 2.0 Phase 2D). Every
// classification here comes straight from scheduler/schedule_logic_
// intelligence.py via the three new endpoints; this file only labels,
// counts, and shapes what the API already returned.

import { formatMovementDays } from "./timeMachineFormat.js";

// ─── Relationship deep comparison ──────────────────────────────────────────

export type RelationshipEndpointPair = { predecessorId: string; successorId: string };

export function relationshipPairLabel(r: RelationshipEndpointPair): string {
  return `${r.predecessorId} → ${r.successorId}`;
}

/** Lag is a signed day count exactly like a movement figure — reuses the
 * same "+Nd / -Nd / 0d" convention rather than inventing a second one. */
export const formatLagDays = formatMovementDays;

export type RelationshipChangesResult = {
  added: unknown[]; removed: unknown[]; typeChanged: unknown[]; lagChanged: unknown[];
  unmatchedReferences: unknown[]; danglingRelationships: unknown[];
};

export function relationshipChangeCounts(result: RelationshipChangesResult) {
  return {
    added: result.added.length, removed: result.removed.length,
    typeChanged: result.typeChanged.length, lagChanged: result.lagChanged.length,
    unmatched: result.unmatchedReferences.length, dangling: result.danglingRelationships.length,
  };
}

export function hasAnyRelationshipChanges(result: RelationshipChangesResult): boolean {
  const c = relationshipChangeCounts(result);
  return c.added + c.removed + c.typeChanged + c.lagChanged + c.unmatched + c.dangling > 0;
}

// ─── Calendar intelligence ──────────────────────────────────────────────────

export type CalendarAssignmentChange = { activityId: string; previousCalendar: string; currentCalendar: string };

export function calendarAssignmentLabel(row: CalendarAssignmentChange): string {
  return `${row.previousCalendar} → ${row.currentCalendar}`;
}

const _CALENDAR_FIELD_LABEL: Record<string, string> = {
  hours_per_day: "Hours/Day", hours_per_week: "Hours/Week",
  hours_per_month: "Hours/Month", hours_per_year: "Hours/Year",
  is_default: "Default Calendar", calendar_type: "Calendar Type",
};

export function calendarFieldLabel(field: string): string {
  return _CALENDAR_FIELD_LABEL[field] || field;
}

export function calendarFieldChangeLabel(field: string, change: { previous: unknown; current: unknown }): string {
  const prev = change.previous == null ? "Unavailable" : String(change.previous);
  const curr = change.current == null ? "Unavailable" : String(change.current);
  return `${calendarFieldLabel(field)}: ${prev} → ${curr}`;
}

/** Workweek/exception-level comparison is only ever "COMPARED" when BOTH
 * calendars had a confidently-decoded definition — otherwise explicitly
 * "Unavailable", never a guess from the mere existence of hours/day. */
export function workweekComparisonStatusLabel(status: string | null | undefined): string {
  return status === "COMPARED" ? "Compared" : "Unavailable — insufficient calendar detail on one or both sides";
}

// ─── WBS intelligence ───────────────────────────────────────────────────────

export type WbsAddedOrRemoved = { wbsCode: string; name: string; path: string };
export type WbsCandidateRename = { previousCode: string; currentCode: string; sharedWbsId: string };
export type WbsParentChange = { wbsId: string; wbsCode: string; previousParentWbsId: string | null; currentParentWbsId: string | null };
export type WbsActivityMoved = { activityId: string; previousWbsCode: string; currentWbsCode: string };

export type WbsChangesResult = {
  added: WbsAddedOrRemoved[]; removed: WbsAddedOrRemoved[];
  candidateRenames: WbsCandidateRename[]; parentHierarchyChanged: WbsParentChange[];
  activitiesMoved: WbsActivityMoved[];
};

export function wbsChangeCounts(result: WbsChangesResult) {
  return {
    added: result.added.length, removed: result.removed.length,
    candidateRenames: result.candidateRenames.length,
    parentChanged: result.parentHierarchyChanged.length,
    activitiesMoved: result.activitiesMoved.length,
  };
}

export function hasAnyWbsChanges(result: WbsChangesResult): boolean {
  const c = wbsChangeCounts(result);
  return c.added + c.removed + c.candidateRenames + c.parentChanged + c.activitiesMoved > 0;
}

/** A candidate rename is NEVER asserted as confirmed (module docstring on
 * the backend: raw wbsId is a per-import, never-independently-verified
 * heuristic) — this label keeps that same hedge visible in the UI. */
export function wbsRenameLabel(r: WbsCandidateRename): string {
  return `${r.previousCode} → ${r.currentCode} (candidate — same internal WBS id, verify against source schedule)`;
}
