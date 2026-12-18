// Run with:  npm run test:scheduleQuality   (compiles scheduleQualityFormat.ts, then node --test)
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  severityLabel, severityColor, sortFindingsBySeverity, summarizeFindingsBySeverity,
  qualityScoreBand, findingEvidenceIds, SEVERITY_RANK,
} from "../.tmp-test/scheduleQualityFormat.js";

test("severityLabel maps all four severities to clear text", () => {
  assert.equal(severityLabel("RED"), "Critical");
  assert.equal(severityLabel("YELLOW"), "Warning");
  assert.equal(severityLabel("INFO"), "Informational");
  assert.equal(severityLabel("OK"), "Healthy");
  assert.equal(severityLabel(null), "Healthy");
  assert.equal(severityLabel(undefined), "Healthy");
});

test("severityColor returns a distinct color per severity", () => {
  const colors = new Set(["RED", "YELLOW", "INFO", "OK"].map(severityColor));
  assert.equal(colors.size, 4);
});

test("sortFindingsBySeverity orders RED, then YELLOW, then INFO, then OK", () => {
  const findings = [
    { check: "a", severity: "OK", detail: "" },
    { check: "b", severity: "RED", detail: "" },
    { check: "c", severity: "INFO", detail: "" },
    { check: "d", severity: "YELLOW", detail: "" },
  ];
  const sorted = sortFindingsBySeverity(findings);
  assert.deepEqual(sorted.map(f => f.severity), ["RED", "YELLOW", "INFO", "OK"]);
});

test("sortFindingsBySeverity does not mutate the input array", () => {
  const findings = [{ check: "a", severity: "OK", detail: "" }, { check: "b", severity: "RED", detail: "" }];
  const original = [...findings];
  sortFindingsBySeverity(findings);
  assert.deepEqual(findings, original);
});

test("sortFindingsBySeverity is stable for equal severities", () => {
  const findings = [
    { check: "first", severity: "RED", detail: "" },
    { check: "second", severity: "RED", detail: "" },
  ];
  const sorted = sortFindingsBySeverity(findings);
  assert.deepEqual(sorted.map(f => f.check), ["first", "second"]);
});

test("summarizeFindingsBySeverity counts each severity bucket", () => {
  const findings = [
    { check: "a", severity: "RED", detail: "" },
    { check: "b", severity: "RED", detail: "" },
    { check: "c", severity: "YELLOW", detail: "" },
    { check: "d", severity: "INFO", detail: "" },
  ];
  assert.deepEqual(summarizeFindingsBySeverity(findings), { RED: 2, YELLOW: 1, INFO: 1, OK: 0 });
});

test("summarizeFindingsBySeverity treats an unrecognized severity as OK rather than dropping it", () => {
  const findings = [{ check: "a", severity: "WEIRD", detail: "" }];
  assert.deepEqual(summarizeFindingsBySeverity(findings), { RED: 0, YELLOW: 0, INFO: 0, OK: 1 });
});

test("qualityScoreBand bands scores into Good / Fair / Needs Attention", () => {
  assert.equal(qualityScoreBand(100).label, "Good");
  assert.equal(qualityScoreBand(85).label, "Good");
  assert.equal(qualityScoreBand(84.9).label, "Fair");
  assert.equal(qualityScoreBand(60).label, "Fair");
  assert.equal(qualityScoreBand(59.9).label, "Needs Attention");
  assert.equal(qualityScoreBand(0).label, "Needs Attention");
});

test("findingEvidenceIds merges multiple evidence fields for open_ends", () => {
  const checks = { open_ends: { no_predecessor_ids: ["A1", "A2"], no_successor_ids: ["A2", "A3"] } };
  const ids = findingEvidenceIds(checks, "open_ends");
  assert.deepEqual(ids, ["A1", "A2", "A3"]); // de-duplicated, order preserved
});

test("findingEvidenceIds reads a single activity_ids field for negative_float", () => {
  const checks = { negative_float: { activity_ids: ["A5"] } };
  assert.deepEqual(findingEvidenceIds(checks, "negative_float"), ["A5"]);
});

test("findingEvidenceIds returns an empty list for a count-only check like circular_logic", () => {
  const checks = { circular_logic: { count: 3, severity: "RED" } };
  assert.deepEqual(findingEvidenceIds(checks, "circular_logic"), []);
});

test("findingEvidenceIds is safe for a missing check or missing checks object", () => {
  assert.deepEqual(findingEvidenceIds({}, "negative_float"), []);
  assert.deepEqual(findingEvidenceIds(null, "negative_float"), []);
  assert.deepEqual(findingEvidenceIds({ negative_float: {} }, undefined), []);
});

test("SEVERITY_RANK orders RED before YELLOW before INFO before OK", () => {
  assert.ok(SEVERITY_RANK.RED < SEVERITY_RANK.YELLOW);
  assert.ok(SEVERITY_RANK.YELLOW < SEVERITY_RANK.INFO);
  assert.ok(SEVERITY_RANK.INFO < SEVERITY_RANK.OK);
});
