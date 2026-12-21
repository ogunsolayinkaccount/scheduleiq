// Run with:  npm run test:recoveryGantt   (compiles recoveryGanttFormat.ts, then node --test)
//
// Before-and-after Gantt panel's own date/geometry math — pins the rule
// that it never fabricates a range or a bar when there is nothing to
// plot, and that milestones are always zero-width by convention.
import test from "node:test";
import assert from "node:assert/strict";
import { parseISODate, computeGanttDateRange, computeGanttBarGeometry } from "../.tmp-test/recoveryGanttFormat.js";

test("parseISODate parses a plain ISO date string", () => {
  const d = parseISODate("2026-03-15");
  assert.equal(d.getFullYear(), 2026);
  assert.equal(d.getMonth(), 2); // 0-indexed
  assert.equal(d.getDate(), 15);
});

test("parseISODate tolerates a datetime-style string by taking the date portion", () => {
  const d = parseISODate("2026-03-15T00:00:00Z");
  assert.equal(d.getDate(), 15);
});

test("parseISODate returns null for null/undefined/empty", () => {
  assert.equal(parseISODate(null), null);
  assert.equal(parseISODate(undefined), null);
  assert.equal(parseISODate(""), null);
});

test("computeGanttDateRange returns null when no row has any usable date", () => {
  const range = computeGanttDateRange([{ currentStart: null, currentFinish: null, scenarioStart: null, scenarioFinish: null }], 640);
  assert.equal(range, null);
});

test("computeGanttDateRange spans the min and max date across all rows", () => {
  const range = computeGanttDateRange([
    { currentStart: "2026-01-01", currentFinish: "2026-01-10", scenarioStart: null, scenarioFinish: null },
    { currentStart: null, currentFinish: null, scenarioStart: "2026-02-01", scenarioFinish: "2026-02-15" },
  ], 640);
  assert.equal(range.start.toISOString().slice(0, 10), "2026-01-01");
  assert.equal(range.end.toISOString().slice(0, 10), "2026-02-15");
  assert.equal(range.totalDays, 45);
});

test("computeGanttDateRange never divides by zero when every date is identical", () => {
  const range = computeGanttDateRange([
    { currentStart: "2026-01-01", currentFinish: "2026-01-01", scenarioStart: null, scenarioFinish: null },
  ], 640);
  assert.equal(range.totalDays, 1); // floored to 1, never 0
  assert.ok(Number.isFinite(range.pxPerDay));
});

test("computeGanttBarGeometry returns null when there is no start date", () => {
  const range = { start: new Date(2026, 0, 1), end: new Date(2026, 0, 31), totalDays: 30, pxPerDay: 10 };
  assert.equal(computeGanttBarGeometry(null, "2026-01-15", range, false), null);
});

test("computeGanttBarGeometry gives a milestone zero width", () => {
  const range = { start: new Date(2026, 0, 1), end: new Date(2026, 0, 31), totalDays: 30, pxPerDay: 10 };
  const geo = computeGanttBarGeometry("2026-01-10", "2026-01-10", range, true);
  assert.equal(geo.width, 0);
  assert.equal(geo.left, 90); // 9 days * 10px
});

test("computeGanttBarGeometry gives a non-milestone a minimum visible width even for a very short span", () => {
  const range = { start: new Date(2026, 0, 1), end: new Date(2026, 0, 31), totalDays: 30, pxPerDay: 1 };
  const geo = computeGanttBarGeometry("2026-01-10", "2026-01-10", range, false);
  assert.equal(geo.width, 2); // floored to the 2px minimum, never 0
});

test("computeGanttBarGeometry falls back to the start date as the finish when finish is missing", () => {
  const range = { start: new Date(2026, 0, 1), end: new Date(2026, 0, 31), totalDays: 30, pxPerDay: 10 };
  const geo = computeGanttBarGeometry("2026-01-10", null, range, false);
  assert.equal(geo.width, 2); // zero-length span, floored to the minimum
});

test("computeGanttBarGeometry never positions a bar before the range start", () => {
  const range = { start: new Date(2026, 0, 10), end: new Date(2026, 0, 31), totalDays: 21, pxPerDay: 10 };
  // A date earlier than the computed range start should never happen in
  // practice (the range is derived FROM these dates), but the clamp must
  // still hold rather than render a negative left offset.
  const geo = computeGanttBarGeometry("2026-01-01", "2026-01-05", range, false);
  assert.equal(geo.left, 0);
});
