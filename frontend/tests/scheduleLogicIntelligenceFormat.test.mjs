// Run with:  npm run test:scheduleLogicIntelligence
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  relationshipPairLabel, formatLagDays, relationshipChangeCounts, hasAnyRelationshipChanges,
  calendarAssignmentLabel, calendarFieldLabel, calendarFieldChangeLabel, workweekComparisonStatusLabel,
  wbsChangeCounts, hasAnyWbsChanges, wbsRenameLabel,
} from "../.tmp-test/scheduleLogicIntelligenceFormat.js";

test("relationshipPairLabel shows predecessor to successor direction", () => {
  assert.equal(relationshipPairLabel({ predecessorId: "A1", successorId: "A2" }), "A1 → A2");
});

test("formatLagDays signs like a movement figure", () => {
  assert.equal(formatLagDays(3), "+3d");
  assert.equal(formatLagDays(-2), "-2d");
  assert.equal(formatLagDays(0), "0d");
  assert.equal(formatLagDays(null), "—");
});

test("relationshipChangeCounts tallies every bucket", () => {
  const result = { added: [1], removed: [1, 2], typeChanged: [], lagChanged: [1], unmatchedReferences: [], danglingRelationships: [1, 2, 3] };
  const counts = relationshipChangeCounts(result);
  assert.deepEqual(counts, { added: 1, removed: 2, typeChanged: 0, lagChanged: 1, unmatched: 0, dangling: 3 });
});

test("hasAnyRelationshipChanges is false only when every bucket is empty", () => {
  const empty = { added: [], removed: [], typeChanged: [], lagChanged: [], unmatchedReferences: [], danglingRelationships: [] };
  assert.equal(hasAnyRelationshipChanges(empty), false);
  assert.equal(hasAnyRelationshipChanges({ ...empty, added: [1] }), true);
});

test("calendarAssignmentLabel shows previous to current calendar", () => {
  assert.equal(calendarAssignmentLabel({ activityId: "A1", previousCalendar: "5 Day", currentCalendar: "6 Day" }), "5 Day → 6 Day");
});

test("calendarFieldLabel maps known fields to readable names, falls back to the raw key", () => {
  assert.equal(calendarFieldLabel("hours_per_day"), "Hours/Day");
  assert.equal(calendarFieldLabel("is_default"), "Default Calendar");
  assert.equal(calendarFieldLabel("some_unknown_field"), "some_unknown_field");
});

test("calendarFieldChangeLabel never prints a bare null/undefined", () => {
  assert.equal(calendarFieldChangeLabel("hours_per_day", { previous: 8, current: 10 }), "Hours/Day: 8 → 10");
  assert.equal(calendarFieldChangeLabel("hours_per_day", { previous: null, current: 10 }), "Hours/Day: Unavailable → 10");
});

test("workweekComparisonStatusLabel is explicit about unavailable detail", () => {
  assert.equal(workweekComparisonStatusLabel("COMPARED"), "Compared");
  assert.match(workweekComparisonStatusLabel("UNAVAILABLE"), /Unavailable/);
  assert.match(workweekComparisonStatusLabel(null), /Unavailable/);
});

test("wbsChangeCounts tallies every bucket", () => {
  const result = { added: [1, 2], removed: [1], candidateRenames: [], parentHierarchyChanged: [1], activitiesMoved: [1, 2, 3] };
  assert.deepEqual(wbsChangeCounts(result), { added: 2, removed: 1, candidateRenames: 0, parentChanged: 1, activitiesMoved: 3 });
});

test("hasAnyWbsChanges is false only when every bucket is empty", () => {
  const empty = { added: [], removed: [], candidateRenames: [], parentHierarchyChanged: [], activitiesMoved: [] };
  assert.equal(hasAnyWbsChanges(empty), false);
  assert.equal(hasAnyWbsChanges({ ...empty, activitiesMoved: [1] }), true);
});

test("wbsRenameLabel always hedges as a candidate, never a confirmed rename", () => {
  const label = wbsRenameLabel({ previousCode: "ROOT.FOUNDATIONS", currentCode: "ROOT.FOOTINGS", sharedWbsId: "W77" });
  assert.match(label, /candidate/);
  assert.match(label, /verify against source schedule/);
});
