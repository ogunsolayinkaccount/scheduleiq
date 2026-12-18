// Run with:  npm run test:timeMachine   (compiles timeMachineFormat.ts, then node --test)
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  milestoneClassificationLabel, milestoneClassificationTone, formatMovementDays,
  sortMilestonesByMovement, filterMilestones, tagContractualMilestones,
  warningTone, VERIFIED_DRIVER_UNAVAILABLE_NOTE,
  completionMethodLabel, isCompletionMovementAvailable, longestPathCoverageLabel,
  hasAnyVerifiedLongestPathCoverage,
} from "../.tmp-test/timeMachineFormat.js";

test("milestoneClassificationLabel maps every known classification to clear text", () => {
  assert.equal(milestoneClassificationLabel("SLIPPED"), "Delayed");
  assert.equal(milestoneClassificationLabel("IMPROVED"), "Accelerated");
  assert.equal(milestoneClassificationLabel("NEWLY_ADDED"), "Newly Added");
  assert.equal(milestoneClassificationLabel("REMOVED"), "Removed");
  assert.equal(milestoneClassificationLabel("UNCHANGED"), "Unchanged");
  assert.equal(milestoneClassificationLabel(null), "Unavailable");
  assert.equal(milestoneClassificationLabel("SOMETHING_UNKNOWN"), "Unavailable");
});

test("milestoneClassificationTone maps delay/improve/risk distinctly", () => {
  assert.equal(milestoneClassificationTone("SLIPPED"), "delay");
  assert.equal(milestoneClassificationTone("IMPROVED"), "improve");
  assert.equal(milestoneClassificationTone("NEWLY_NEGATIVE_FLOAT"), "risk");
  assert.equal(milestoneClassificationTone("NEWLY_ADDED"), "added");
  assert.equal(milestoneClassificationTone("REMOVED"), "removed");
  assert.equal(milestoneClassificationTone("UNCHANGED"), "neutral");
});

test("formatMovementDays signs calendar-day movement clearly", () => {
  assert.equal(formatMovementDays(9), "+9d");
  assert.equal(formatMovementDays(-7), "-7d");
  assert.equal(formatMovementDays(0), "0d");
  assert.equal(formatMovementDays(null), "—");
  assert.equal(formatMovementDays(undefined), "—");
});

test("sortMilestonesByMovement orders by largest absolute movement first", () => {
  const rows = [
    { activityId: "M1", activityName: "a", classification: "SLIPPED", movementDays: 3 },
    { activityId: "M2", activityName: "b", classification: "IMPROVED", movementDays: -10 },
    { activityId: "M3", activityName: "c", classification: "UNCHANGED", movementDays: 0 },
  ];
  const sorted = sortMilestonesByMovement(rows);
  assert.deepEqual(sorted.map(r => r.activityId), ["M2", "M1", "M3"]);
});

test("sortMilestonesByMovement breaks ties by activity id, does not mutate input", () => {
  const rows = [
    { activityId: "M2", activityName: "b", classification: "SLIPPED", movementDays: 5 },
    { activityId: "M1", activityName: "a", classification: "SLIPPED", movementDays: 5 },
  ];
  const original = [...rows];
  const sorted = sortMilestonesByMovement(rows);
  assert.deepEqual(sorted.map(r => r.activityId), ["M1", "M2"]);
  assert.deepEqual(rows, original);
});

test("filterMilestones filters by classification, search, and contractual-only", () => {
  const rows = [
    { activityId: "M1", activityName: "Substation Energization", classification: "SLIPPED", isContractual: true },
    { activityId: "M2", activityName: "Foundation Complete", classification: "IMPROVED", isContractual: false },
  ];
  assert.equal(filterMilestones(rows, { classification: "SLIPPED" }).length, 1);
  assert.equal(filterMilestones(rows, { search: "foundation" }).length, 1);
  assert.equal(filterMilestones(rows, { contractualOnly: true }).length, 1);
  assert.equal(filterMilestones(rows, {}).length, 2);
});

test("filterMilestones search matches activity id too, case-insensitively", () => {
  const rows = [{ activityId: "MS-100", activityName: "Turnover", classification: "UNCHANGED" }];
  assert.equal(filterMilestones(rows, { search: "ms-100" }).length, 1);
  assert.equal(filterMilestones(rows, { search: "nonexistent" }).length, 0);
});

test("tagContractualMilestones tags only activities present in the verified set", () => {
  const rows = [
    { activityId: "M1", activityName: "a", classification: "SLIPPED" },
    { activityId: "M2", activityName: "b", classification: "SLIPPED" },
  ];
  const tagged = tagContractualMilestones(rows, new Set(["M1"]));
  assert.equal(tagged.find(r => r.activityId === "M1").isContractual, true);
  assert.equal(tagged.find(r => r.activityId === "M2").isContractual, false);
});

test("tagContractualMilestones never assumes every milestone is contractual by default", () => {
  const rows = [{ activityId: "M1", activityName: "a", classification: "SLIPPED" }];
  const tagged = tagContractualMilestones(rows, new Set());
  assert.equal(tagged[0].isContractual, false);
});

test("warningTone recognizes the unmatched-activities warning distinctly", () => {
  assert.equal(warningTone("12 activities could not be matched between versions"), "notice");
  assert.equal(warningTone("No detailed calendar data is stored for either version"), "info");
});

test("the Verified Driver tier has a fixed, honest unavailable note referencing Phase 3", () => {
  assert.match(VERIFIED_DRIVER_UNAVAILABLE_NOTE, /Phase 3/);
  assert.match(VERIFIED_DRIVER_UNAVAILABLE_NOTE, /never a proven cause/);
});

// ─── ScheduleIQ 2.0 Phase 2 Analytical Integrity Correction ──────────────

test("completionMethodLabel distinguishes verified from proxy from unavailable", () => {
  assert.match(completionMethodLabel("CONTRACTUAL_COMPLETION_MILESTONE"), /Verified/);
  assert.match(completionMethodLabel("LATEST_COMMON_MILESTONE_PROXY"), /Not Verified/);
  assert.equal(completionMethodLabel("UNAVAILABLE"), "Unavailable");
  assert.equal(completionMethodLabel(null), "Unavailable");
  assert.equal(completionMethodLabel("something-unexpected"), "Unavailable");
});

test("isCompletionMovementAvailable is true only for the two measured methods", () => {
  assert.equal(isCompletionMovementAvailable("CONTRACTUAL_COMPLETION_MILESTONE"), true);
  assert.equal(isCompletionMovementAvailable("LATEST_COMMON_MILESTONE_PROXY"), true);
  assert.equal(isCompletionMovementAvailable("UNAVAILABLE"), false);
  assert.equal(isCompletionMovementAvailable(null), false);
});

test("longestPathCoverageLabel reports verified count and percentage", () => {
  const label = longestPathCoverageLabel({ yes: 100, no: 42, unavailable: 0, unknownLegacy: 2156, total: 2298, verifiedCount: 142, coveragePct: 6.2 });
  assert.match(label, /142 of 2,298 verified \(6\.2%\)/);
});

test("longestPathCoverageLabel is explicit about zero coverage, never just '0%'", () => {
  const label = longestPathCoverageLabel({ yes: 0, no: 0, unavailable: 0, unknownLegacy: 2282, total: 2282, verifiedCount: 0, coveragePct: 0 });
  assert.match(label, /unavailable for this version/);
});

test("longestPathCoverageLabel handles an empty schedule without dividing by zero", () => {
  assert.equal(longestPathCoverageLabel({ yes: 0, no: 0, unavailable: 0, unknownLegacy: 0, total: 0, verifiedCount: 0, coveragePct: null }), "No activities to evaluate.");
  assert.equal(longestPathCoverageLabel(null), "No activities to evaluate.");
});

test("hasAnyVerifiedLongestPathCoverage requires BOTH versions to have verified data", () => {
  const verified = { yes: 1, no: 1, unavailable: 0, unknownLegacy: 0, total: 2, verifiedCount: 2, coveragePct: 100 };
  const unverified = { yes: 0, no: 0, unavailable: 0, unknownLegacy: 2, total: 2, verifiedCount: 0, coveragePct: 0 };
  assert.equal(hasAnyVerifiedLongestPathCoverage(verified, verified), true);
  assert.equal(hasAnyVerifiedLongestPathCoverage(verified, unverified), false);
  assert.equal(hasAnyVerifiedLongestPathCoverage(unverified, unverified), false);
  assert.equal(hasAnyVerifiedLongestPathCoverage(null, verified), false);
});
