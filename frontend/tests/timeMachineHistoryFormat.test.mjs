// Run with:  npm run test:timeMachineHistory   (compiles timeMachineHistoryFormat.ts + timeMachineFormat.ts, then node --test)
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  versionPointLabel, buildTrendChartRows, hasAnyVerifiedLongestPathCoverageInTrend,
  formatSignedCount, stepRangeLabel, isLongestPathStepMeaningful,
  milestoneCategoryLabel, milestoneFinishLabel, milestoneMovementLabel, milestoneStatCards,
  activityPresenceLabel, longestPathStatusLabel, totalFloatCriticalityLabel, activityLifecycleNote,
  formatSearchResultLabel,
} from "../.tmp-test/timeMachineHistoryFormat.js";

function coverage(verifiedCount, total, extra = {}) {
  return { yes: 0, no: 0, unavailable: 0, unknownLegacy: total - verifiedCount, total, verifiedCount, coveragePct: total ? Math.round((verifiedCount / total) * 1000) / 10 : null, ...extra };
}

test("versionPointLabel prefers dataDate, falls back to versionLabel", () => {
  assert.equal(versionPointLabel({ dataDate: "2026-02-01", versionLabel: "v2.xer" }), "2026-02-01");
  assert.equal(versionPointLabel({ dataDate: null, versionLabel: "v2.xer" }), "v2.xer");
});

test("buildTrendChartRows carries counts through and labels by dataDate", () => {
  const rows = buildTrendChartRows([
    { versionId: "v1", versionLabel: "v1.xer", dataDate: "2026-01-01", totalActivityCount: 10, criticalCount: 3, negativeFloatCount: 1, longestPathCoverage: coverage(5, 10) },
  ]);
  assert.equal(rows[0].label, "2026-01-01");
  assert.equal(rows[0].totalActivityCount, 10);
  assert.equal(rows[0].criticalCount, 3);
  assert.equal(rows[0].longestPathVerifiedCount, 5);
  assert.equal(rows[0].longestPathCoveragePct, 50);
});

test("buildTrendChartRows renders zero verified coverage as null, never a drawn zero", () => {
  const rows = buildTrendChartRows([
    { versionId: "v1", versionLabel: "v1.xer", dataDate: "2026-01-01", totalActivityCount: 10, criticalCount: 0, negativeFloatCount: 0, longestPathCoverage: coverage(0, 10) },
  ]);
  assert.equal(rows[0].longestPathVerifiedCount, null);
  assert.equal(rows[0].longestPathCoveragePct, null);
});

test("hasAnyVerifiedLongestPathCoverageInTrend is true if any single point has verified data", () => {
  const points = [
    { versionId: "v1", versionLabel: "v1.xer", dataDate: null, totalActivityCount: 1, criticalCount: 0, negativeFloatCount: 0, longestPathCoverage: coverage(0, 1) },
    { versionId: "v2", versionLabel: "v2.xer", dataDate: null, totalActivityCount: 1, criticalCount: 0, negativeFloatCount: 0, longestPathCoverage: coverage(1, 1) },
  ];
  assert.equal(hasAnyVerifiedLongestPathCoverageInTrend(points), true);
  assert.equal(hasAnyVerifiedLongestPathCoverageInTrend([points[0]]), false);
});

test("formatSignedCount signs non-zero values, leaves zero bare", () => {
  assert.equal(formatSignedCount(12), "+12");
  assert.equal(formatSignedCount(-4), "-4");
  assert.equal(formatSignedCount(0), "0");
});

test("stepRangeLabel resolves both endpoints to their display label", () => {
  const points = [
    { versionId: "v1", versionLabel: "v1.xer", dataDate: "2026-01-01", totalActivityCount: 1, criticalCount: 0, negativeFloatCount: 0, longestPathCoverage: coverage(0, 1) },
    { versionId: "v2", versionLabel: "v2.xer", dataDate: "2026-02-01", totalActivityCount: 1, criticalCount: 0, negativeFloatCount: 0, longestPathCoverage: coverage(0, 1) },
  ];
  const step = { fromVersionId: "v1", toVersionId: "v2", activitiesAdded: 0, activitiesRemoved: 0, newlyCritical: 0, noLongerCritical: 0, becameOnLongestPath: 0, leftLongestPath: 0, bothSidesVerifiedLongestPathCount: 0 };
  assert.equal(stepRangeLabel(step, points), "2026-01-01 → 2026-02-01");
});

test("isLongestPathStepMeaningful requires at least one mutually-verified activity", () => {
  const step = (n) => ({ fromVersionId: "a", toVersionId: "b", activitiesAdded: 0, activitiesRemoved: 0, newlyCritical: 0, noLongerCritical: 0, becameOnLongestPath: 0, leftLongestPath: 0, bothSidesVerifiedLongestPathCount: n });
  assert.equal(isLongestPathStepMeaningful(step(0)), false);
  assert.equal(isLongestPathStepMeaningful(step(3)), true);
});

test("milestoneCategoryLabel distinguishes contractual from ordinary", () => {
  assert.equal(milestoneCategoryLabel(true), "Contractual Milestone");
  assert.equal(milestoneCategoryLabel(false), "Schedule Milestone");
  assert.equal(milestoneCategoryLabel(undefined), "Schedule Milestone");
});

test("milestoneFinishLabel never infers a date for an absent row", () => {
  assert.equal(milestoneFinishLabel({ versionId: "v1", versionLabel: "v1", dataDate: null, present: false }), "Not present in this version");
  assert.equal(milestoneFinishLabel({ versionId: "v1", versionLabel: "v1", dataDate: null, present: true, finish: "2026-06-01" }), "2026-06-01");
  assert.equal(milestoneFinishLabel({ versionId: "v1", versionLabel: "v1", dataDate: null, present: true, finish: null }), "—");
});

test("milestoneMovementLabel is blank for absent rows, signed otherwise", () => {
  assert.equal(milestoneMovementLabel({ versionId: "v1", versionLabel: "v1", dataDate: null, present: false }), "—");
  assert.equal(milestoneMovementLabel({ versionId: "v1", versionLabel: "v1", dataDate: null, present: true, movementFromPreviousDays: 5 }), "+5d");
});

test("milestoneStatCards reports 'No baseline set' rather than a fabricated figure", () => {
  const cards = milestoneStatCards({ activityId: "MS1", activityName: "x", rows: [], peakDelayDays: null, currentDelayDays: null, latestRecoveryDays: null, hasBaseline: false });
  assert.equal(cards[0].value, "No baseline set");
  assert.equal(cards[1].value, "No baseline set");
  assert.equal(cards[2].value, "None observed");
});

test("milestoneStatCards reports real figures when available", () => {
  const cards = milestoneStatCards({ activityId: "MS1", activityName: "x", rows: [], peakDelayDays: 14, currentDelayDays: 9, latestRecoveryDays: 5, hasBaseline: true });
  assert.equal(cards[0].value, "+14d");
  assert.equal(cards[1].value, "+9d");
  assert.equal(cards[2].value, "-5d");
});

test("activityPresenceLabel is explicit about absence", () => {
  assert.equal(activityPresenceLabel({ versionId: "v1", versionLabel: "v1", dataDate: null, present: true }), "Present");
  assert.equal(activityPresenceLabel({ versionId: "v1", versionLabel: "v1", dataDate: null, present: false }), "Not present in this version");
});

test("longestPathStatusLabel covers all four verified/unverified states", () => {
  assert.match(longestPathStatusLabel("YES"), /verified/);
  assert.match(longestPathStatusLabel("NO"), /verified/);
  assert.equal(longestPathStatusLabel("UNAVAILABLE"), "Unavailable");
  assert.match(longestPathStatusLabel("UNKNOWN_LEGACY"), /Unknown/);
  assert.equal(longestPathStatusLabel(null), "Unavailable");
});

test("totalFloatCriticalityLabel never collapses null into 'Not Critical'", () => {
  assert.equal(totalFloatCriticalityLabel(true), "Critical (Total Float ≤ 0)");
  assert.equal(totalFloatCriticalityLabel(false), "Not Critical");
  assert.equal(totalFloatCriticalityLabel(null), "Unavailable");
  assert.equal(totalFloatCriticalityLabel(undefined), "Unavailable");
});

test("activityLifecycleNote flags reappearance distinctly from a plain disappearance", () => {
  assert.match(activityLifecycleNote({ activityId: "A1", firstAppearedIndex: 0, everDisappeared: true, reappeared: true, rows: [] }), /reappeared/);
  assert.match(activityLifecycleNote({ activityId: "A1", firstAppearedIndex: 0, everDisappeared: true, reappeared: false, rows: [] }), /missing from at least one version/);
  assert.equal(activityLifecycleNote({ activityId: "A1", firstAppearedIndex: 0, everDisappeared: false, reappeared: false, rows: [] }), null);
});

test("formatSearchResultLabel falls back to '(unnamed)' rather than a blank label", () => {
  assert.equal(formatSearchResultLabel({ activityId: "A1", activityName: "Pour Foundation" }), "A1 — Pour Foundation");
  assert.equal(formatSearchResultLabel({ activityId: "A1", activityName: "" }), "A1 — (unnamed)");
});
