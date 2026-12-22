// Run with: npm run test:aiCopilot (compiles aiCopilotFormat.ts, then node --test)
//
// AI Project Controls Copilot's own pure formatting/routing helpers —
// pins that a genuinely missing metric is never confused with a real
// falsy value (0), and that evidence navigation routing is grounded in
// the actual navigationContext shape copilot_evidence.py produces.
import test from "node:test";
import assert from "node:assert/strict";
import {
  formatConfidenceLabel, isEvidenceUnavailable, evidenceNavigationTarget,
  summarizeEvidenceCoverage, summarizeRejectedClaimReasons,
  humanizeSectionKey, formatSectionAsText, formatStructuredReportAsText,
} from "../.tmp-test/aiCopilotFormat.js";

test("formatConfidenceLabel maps known tiers to readable text", () => {
  assert.equal(formatConfidenceLabel("DETERMINISTIC_CALCULATED_RESULT"), "Calculated Result");
  assert.equal(formatConfidenceLabel("INFERRED_RISK_INDICATOR"), "Inferred (Review Before Relying On)");
});

test("formatConfidenceLabel falls back to the raw string for an unknown tier, never blank", () => {
  assert.equal(formatConfidenceLabel("SOMETHING_NEW"), "SOMETHING_NEW");
});

test("isEvidenceUnavailable is true for the UNAVAILABLE tier or the literal string Unavailable", () => {
  assert.equal(isEvidenceUnavailable({ confidence: "UNAVAILABLE", metricValue: null }), true);
  assert.equal(isEvidenceUnavailable({ confidence: "DETERMINISTIC_CALCULATED_RESULT", metricValue: "Unavailable" }), true);
});

test("isEvidenceUnavailable is false for a real falsy value like 0 -- never confused with missing", () => {
  assert.equal(isEvidenceUnavailable({ confidence: "DETERMINISTIC_CALCULATED_RESULT", metricValue: 0 }), false);
});

test("evidenceNavigationTarget routes a milestone item to timeMachineMilestone using entityId", () => {
  const item = { navigationContext: { destination: "milestoneEvolution", entityId: "MS1" } };
  assert.deepEqual(evidenceNavigationTarget(item), { destination: "timeMachineMilestone", activityOrMilestoneId: "MS1" });
});

test("evidenceNavigationTarget routes a delay-radar/critical-path item to timeMachineActivity", () => {
  const item = { navigationContext: { category: "FLOAT_EROSION", entityId: "A1" } };
  assert.deepEqual(evidenceNavigationTarget(item), { destination: "timeMachineActivity", activityOrMilestoneId: "A1" });
});

test("evidenceNavigationTarget returns null when there is no navigationContext at all", () => {
  assert.equal(evidenceNavigationTarget({ navigationContext: null }), null);
});

test("summarizeEvidenceCoverage counts items per module and tracks unavailable separately", () => {
  const items = [
    { sourceModule: "delay_radar", confidence: "DETERMINISTIC_CALCULATED_RESULT", metricValue: 5 },
    { sourceModule: "delay_radar", confidence: "UNAVAILABLE", metricValue: null },
    { sourceModule: "quality_gate", confidence: "DETERMINISTIC_CALCULATED_RESULT", metricValue: 70 },
  ];
  const summary = summarizeEvidenceCoverage(items);
  assert.equal(summary.totalItems, 3);
  assert.equal(summary.unavailableCount, 1);
  assert.deepEqual(summary.byModule, { delay_radar: 2, quality_gate: 1 });
});

test("summarizeRejectedClaimReasons splits combined reason codes and counts each separately", () => {
  const rejected = [
    { rejectionReason: "VALUE_MISMATCH" },
    { rejectionReason: "UNIT_MISMATCH+DIRECTION_MISMATCH" },
    { rejectionReason: "VALUE_MISMATCH" },
  ];
  assert.deepEqual(summarizeRejectedClaimReasons(rejected), { VALUE_MISMATCH: 2, UNIT_MISMATCH: 1, DIRECTION_MISMATCH: 1 });
});

test("humanizeSectionKey inserts spaces before capitals and capitalizes the first letter", () => {
  assert.equal(humanizeSectionKey("criticalityAndFloatConcerns"), "Criticality And Float Concerns");
  assert.equal(humanizeSectionKey("executiveSummary"), "Executive Summary");
});

test("formatSectionAsText renders plain-text sections with their real findings", () => {
  const section = { available: true, findings: ["697 Total-Float-critical activities"] };
  const text = formatSectionAsText("criticalityAndFloatConcerns", section);
  assert.ok(text.includes("Criticality And Float Concerns"));
  assert.ok(text.includes("697 Total-Float-critical activities"));
});

test("formatSectionAsText renders an unavailable section with its real reason, never blank", () => {
  const section = { available: false, reason: "No saved recovery scenarios exist for this project/version." };
  const text = formatSectionAsText("existingRecoveryOptions", section);
  assert.ok(text.includes("Unavailable: No saved recovery scenarios"));
});

test("formatStructuredReportAsText produces one block per section with the project name in the header", () => {
  const report = {
    reportType: "EXECUTIVE_BRIEFING", project: { name: "Project Barn" },
    sections: {
      executiveSummary: { text: "This update shows 697 critical activities." },
      existingRecoveryOptions: { available: false, reason: "No saved recovery scenarios exist." },
    },
  };
  const text = formatStructuredReportAsText(report);
  assert.ok(text.startsWith("Weekly Executive Briefing — Project Barn"));
  assert.ok(text.includes("697 critical activities"));
  assert.ok(text.includes("No saved recovery scenarios exist"));
});

test("formatStructuredReportAsText distinguishes the schedule narrative header from the executive briefing", () => {
  const report = { reportType: "WEEKLY_SCHEDULE_NARRATIVE", project: { name: "Project Barn" }, sections: {} };
  assert.ok(formatStructuredReportAsText(report).startsWith("Weekly Schedule Narrative"));
});
