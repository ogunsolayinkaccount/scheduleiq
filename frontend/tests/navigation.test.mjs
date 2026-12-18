// Run with:  npm run test:navigation   (compiles navigation.ts, then node --test)
import { test } from "node:test";
import assert from "node:assert/strict";
import { NAV_GROUPS, isDestinationActive, isGroupActive, allReachableViewIds } from "../.tmp-test/navigation.js";

// The COMPLETE flat nav array App.tsx's old Header rendered before this
// redesign (including the "variance" dropdown's two children) — hardcoded
// here, independent of navigation.ts, so this test fails if the new
// sidebar ever silently drops a pre-existing destination.
const PRE_REDESIGN_VIEW_IDS = [
  "dashboard", "fieldDashboard", "portfolio", "scurve", "gantt", "critical",
  "variance", "varianceIntelligence", "evm", "histogram", "diff", "oos",
  "quality", "narrative", "tia", "powerbi", "resources", "status",
  "updateAnalysis", "activityAnalysis", "floatAnalysis", "riskIntel",
  "issueRegister", "projectControls", "baselineProgress", "intelligence",
  "reports", "deletedVersions",
];

test("every pre-redesign navigation destination is still reachable", () => {
  const reachable = new Set(allReachableViewIds());
  for (const id of PRE_REDESIGN_VIEW_IDS) {
    assert.ok(reachable.has(id), `destination "${id}" was dropped from the sidebar`);
  }
});

test("commandCenter (added just before this redesign) is also reachable", () => {
  assert.ok(allReachableViewIds().includes("commandCenter"));
});

test("every group has at least one item", () => {
  for (const group of NAV_GROUPS) assert.ok(group.items.length > 0, `group "${group.id}" is empty`);
});

test("every Coming Soon item has no view and is never marked active", () => {
  for (const group of NAV_GROUPS) {
    for (const item of group.items) {
      if (item.comingSoon) {
        assert.equal(item.view, "");
        assert.equal(isDestinationActive(item, "anything"), false);
      }
    }
  }
});

test("the theme-toggle item is never marked active by view matching", () => {
  const themeItem = NAV_GROUPS.flatMap(g => g.items).find(i => i.isThemeToggle);
  assert.ok(themeItem);
  assert.equal(isDestinationActive(themeItem, ""), false);
});

test("isDestinationActive matches only the exact current view", () => {
  const dest = { id: "x", label: "X", view: "floatAnalysis" };
  assert.equal(isDestinationActive(dest, "floatAnalysis"), true);
  assert.equal(isDestinationActive(dest, "activityAnalysis"), false);
});

test("isGroupActive is true when any item in the group matches the current view", () => {
  const scheduling = NAV_GROUPS.find(g => g.id === "scheduling");
  assert.equal(isGroupActive(scheduling, "gantt"), true);
  assert.equal(isGroupActive(scheduling, "nonexistentView"), false);
});

test("Critical & Longest Path, Schedule Quality Gate, and Field & Manpower all route into fieldDashboard with a distinct expandPanel hint", () => {
  const all = NAV_GROUPS.flatMap(g => g.items);
  const critical = all.find(i => i.id === "criticalLongestPath");
  const quality = all.find(i => i.id === "scheduleQualityGate");
  const manpower = all.find(i => i.id === "fieldManpower");
  assert.equal(critical.view, "fieldDashboard");
  assert.equal(quality.view, "fieldDashboard");
  assert.equal(manpower.view, "fieldDashboard");
  const panels = new Set([critical.expandPanel, quality.expandPanel, manpower.expandPanel]);
  assert.equal(panels.size, 3); // all three distinct
});

test("allReachableViewIds has no duplicates", () => {
  const ids = allReachableViewIds();
  assert.equal(ids.length, new Set(ids).size);
});
