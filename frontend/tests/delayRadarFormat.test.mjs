// Run with:  npm run test:delayRadar   (compiles delayRadarFormat.ts, then node --test)
//
// Predictive Delay Radar's own filtering/labeling helpers — pins the
// rule that warning counts and unique-entity counts are never
// conflated, and that an INFERRED classification is always flagged for
// review rather than silently trusted.
import test from "node:test";
import assert from "node:assert/strict";
import {
  filterWarnings, countUniqueEntities, formatRiskStatusLabel, needsClassificationReview, sortByRiskScoreDescending,
  navigationTargetsFor,
} from "../.tmp-test/delayRadarFormat.js";

function w(overrides) {
  return { warningId: "w1", category: "FLOAT_EROSION", severity: "LOW", confidence: "OBSERVED", entityId: "A1", riskScore: 10, ...overrides };
}

test("filterWarnings with no filters returns everything", () => {
  const warnings = [w({ warningId: "w1" }), w({ warningId: "w2" })];
  assert.equal(filterWarnings(warnings, {}).length, 2);
});

test("filterWarnings applies severity, category, and confidence as an AND", () => {
  const warnings = [
    w({ warningId: "w1", severity: "HIGH", category: "FLOAT_EROSION", confidence: "OBSERVED" }),
    w({ warningId: "w2", severity: "HIGH", category: "PROCUREMENT_RISK", confidence: "INFERRED" }),
    w({ warningId: "w3", severity: "LOW", category: "FLOAT_EROSION", confidence: "OBSERVED" }),
  ];
  const result = filterWarnings(warnings, { severity: "HIGH", category: "FLOAT_EROSION" });
  assert.deepEqual(result.map(r => r.warningId), ["w1"]);
});

test("filterWarnings never matches nothing when a filter is an empty string", () => {
  const warnings = [w({ warningId: "w1" })];
  assert.equal(filterWarnings(warnings, { severity: "", category: "", confidence: "" }).length, 1);
});

test("filterWarnings can restrict by entityType", () => {
  const warnings = [
    w({ warningId: "w1", entityType: "ACTIVITY" }),
    w({ warningId: "w2", entityType: "MILESTONE" }),
  ];
  assert.deepEqual(filterWarnings(warnings, { entityType: "MILESTONE" }).map(r => r.warningId), ["w2"]);
});

test("filterWarnings by activityStatus excludes warnings that never carry one, never fabricating a match", () => {
  const warnings = [
    w({ warningId: "w1", activityStatus: "COMPLETE" }),
    w({ warningId: "w2", activityStatus: null }),
    w({ warningId: "w3", activityStatus: "IN_PROGRESS" }),
  ];
  assert.deepEqual(filterWarnings(warnings, { activityStatus: "COMPLETE" }).map(r => r.warningId), ["w1"]);
});

test("countUniqueEntities deduplicates entities carrying multiple warnings", () => {
  const warnings = [
    w({ warningId: "w1", entityId: "A1", category: "FLOAT_EROSION" }),
    w({ warningId: "w2", entityId: "A1", category: "MILESTONE_FORECAST_DETERIORATION" }),
    w({ warningId: "w3", entityId: "A2" }),
  ];
  assert.equal(countUniqueEntities(warnings), 2);
  assert.equal(warnings.length, 3); // warning count and entity count genuinely differ
});

test("formatRiskStatusLabel converts SCREAMING_SNAKE_CASE to readable text", () => {
  assert.equal(formatRiskStatusLabel("MITIGATION_PLANNED"), "MITIGATION PLANNED");
});

test("formatRiskStatusLabel shows a clear not-acknowledged state for null/undefined", () => {
  assert.equal(formatRiskStatusLabel(null), "Not acknowledged");
  assert.equal(formatRiskStatusLabel(undefined), "Not acknowledged");
});

test("needsClassificationReview flags INFERRED and only INFERRED", () => {
  assert.equal(needsClassificationReview("INFERRED"), true);
  assert.equal(needsClassificationReview("VERIFIED"), false);
  assert.equal(needsClassificationReview("OBSERVED"), false);
});

test("sortByRiskScoreDescending orders highest risk first without mutating the input", () => {
  const warnings = [w({ warningId: "w1", riskScore: 10 }), w({ warningId: "w2", riskScore: 90 }), w({ warningId: "w3", riskScore: 50 })];
  const sorted = sortByRiskScoreDescending(warnings);
  assert.deepEqual(sorted.map(s => s.warningId), ["w2", "w3", "w1"]);
  assert.equal(warnings[0].warningId, "w1"); // original order untouched
});

test("navigationTargetsFor sends a milestone warning to Time Machine and the Risk Register only", () => {
  const targets = navigationTargetsFor({ entityType: "MILESTONE", category: "MILESTONE_FORECAST_DETERIORATION", severity: "HIGH" });
  assert.deepEqual(targets.map(t => t.key), ["timeMachine", "riskRegister"]);
});

test("navigationTargetsFor adds Critical Path only for CRITICAL/HIGH float erosion", () => {
  const high = navigationTargetsFor({ entityType: "ACTIVITY", category: "FLOAT_EROSION", severity: "HIGH" });
  assert.ok(high.some(t => t.key === "criticalPath"));
  const low = navigationTargetsFor({ entityType: "ACTIVITY", category: "FLOAT_EROSION", severity: "LOW" });
  assert.ok(!low.some(t => t.key === "criticalPath"));
});

test("navigationTargetsFor sends a schedule quality warning to the Quality Gate, not Time Machine", () => {
  const targets = navigationTargetsFor({ entityType: "PROJECT", category: "SCHEDULE_QUALITY_DETERIORATION", severity: "HIGH" });
  assert.deepEqual(targets.map(t => t.key), ["qualityGate"]);
});

test("navigationTargetsFor never offers the Risk Register for a PROJECT-level warning", () => {
  const targets = navigationTargetsFor({ entityType: "PROJECT", category: "SCHEDULE_QUALITY_DETERIORATION", severity: "LOW" });
  assert.ok(!targets.some(t => t.key === "riskRegister"));
});
