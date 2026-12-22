// ScheduleIQ 2.0 sidebar navigation — pure data + helpers, no React. The
// grouping is new; every `view` value here is an EXISTING App.tsx view id
// (nothing renamed, nothing deleted) — see navigation.test.mjs's
// regression test, which hardcodes the complete pre-redesign flat nav list
// and asserts every one of those ids still resolves to a reachable entry
// here. "Critical & Longest Path", "Schedule Quality Gate", and "Field &
// Manpower" reuse the SAME fieldDashboard + initialExpandPanel mechanism
// the Command Center's module cards already use — not a new destination,
// a second way into the same existing panel.

export type ExpandPanel = "quality" | "explorer" | "weekly";

export type NavDestination = {
  id: string;
  label: string;
  view: string;            // "" for a destination with no real page yet
  expandPanel?: ExpandPanel;
  comingSoon?: boolean;    // no functional page — disabled, labeled Coming Soon
  isThemeToggle?: boolean; // renders as a live control, not a navigation link
};

export type NavGroup = {
  id: string;
  label: string;
  items: NavDestination[];
};

export const NAV_GROUPS: NavGroup[] = [
  {
    id: "commandCenter", label: "Command Center",
    items: [
      { id: "commandCenter", label: "Executive Overview", view: "commandCenter" },
    ],
  },
  {
    id: "scheduling", label: "Scheduling",
    items: [
      { id: "dashboard", label: "Dashboard", view: "dashboard" },
      { id: "fieldDashboard", label: "Field Dashboard", view: "fieldDashboard" },
      { id: "gantt", label: "Gantt", view: "gantt" },
      { id: "criticalLongestPath", label: "Critical & Longest Path", view: "fieldDashboard", expandPanel: "explorer" },
      { id: "diff", label: "Schedule Comparison", view: "diff" },
      { id: "baselineProgress", label: "Baseline & Progress", view: "baselineProgress" },
      { id: "floatAnalysis", label: "Float Analysis", view: "floatAnalysis" },
      { id: "activityAnalysis", label: "Activity Analysis", view: "activityAnalysis" },
      { id: "quality", label: "Open Ends", view: "quality" },
      { id: "oos", label: "Out-of-Sequence Analysis", view: "oos" },
    ],
  },
  {
    id: "projectControls", label: "Project Controls",
    items: [
      { id: "scheduleQualityGate", label: "Schedule Quality Gate", view: "fieldDashboard", expandPanel: "quality" },
      { id: "tia", label: "Time Impact Analysis", view: "tia" },
      { id: "issueRegister", label: "Issue Register", view: "issueRegister" },
      { id: "resources", label: "Resources", view: "resources" },
      { id: "fieldManpower", label: "Field & Manpower", view: "fieldDashboard", expandPanel: "weekly" },
      { id: "projectControls", label: "Project Controls", view: "projectControls" },
    ],
  },
  {
    id: "analytics", label: "Analytics & Reporting",
    items: [
      { id: "scurve", label: "S-Curves", view: "scurve" },
      { id: "variance", label: "Variance Analysis", view: "variance" },
      { id: "varianceIntelligence", label: "Variance Intelligence", view: "varianceIntelligence" },
      { id: "evm", label: "Earned Value", view: "evm" },
      { id: "histogram", label: "Histograms", view: "histogram" },
      { id: "updateAnalysis", label: "Update Analysis", view: "updateAnalysis" },
      { id: "riskIntel", label: "Risk & Milestones", view: "riskIntel" },
      { id: "reports", label: "Reports", view: "reports" },
      { id: "narrative", label: "Narrative", view: "narrative" },
    ],
  },
  {
    id: "intelligence", label: "Intelligence",
    items: [
      { id: "timeMachine", label: "Project Time Machine", view: "timeMachine" },
      { id: "recoverySimulator", label: "Recovery Simulator", view: "recoverySimulator" },
      { id: "delayRadar", label: "Predictive Delay Radar", view: "delayRadar" },
      { id: "aiCopilot", label: "AI Copilot", view: "aiCopilot" },
      { id: "decisionMemory", label: "Decision Memory", view: "", comingSoon: true },
    ],
  },
  {
    // Not one of the user's named groups — holds every pre-existing
    // destination that doesn't fit the new categories, so nothing is
    // removed. Explicitly called out by name in the directive itself
    // ("Portfolio, Status, Cross-Filter Dashboard, Intelligence, Deleted
    // Versions") as destinations that must remain reachable.
    id: "more", label: "More Views",
    items: [
      { id: "portfolio", label: "Portfolio", view: "portfolio" },
      { id: "critical", label: "Critical Path (Legacy)", view: "critical" },
      { id: "powerbi", label: "Cross-Filter Dashboard", view: "powerbi" },
      { id: "status", label: "Status", view: "status" },
      { id: "intelligenceLegacy", label: "Intelligence", view: "intelligence" },
      { id: "deletedVersions", label: "Deleted Versions", view: "deletedVersions" },
    ],
  },
  {
    id: "administration", label: "Administration",
    items: [
      { id: "userSettings", label: "User Settings", view: "", comingSoon: true },
      { id: "themePreferences", label: "Theme Preferences", view: "", isThemeToggle: true },
      { id: "projectMembers", label: "Project Membership", view: "projectMembers" },
      { id: "adminFeatures", label: "Authorized Administrative Features", view: "", comingSoon: true },
    ],
  },
];

export function isDestinationActive(dest: NavDestination, currentView: string): boolean {
  return !dest.comingSoon && !dest.isThemeToggle && !!dest.view && dest.view === currentView;
}

export function isGroupActive(group: NavGroup, currentView: string): boolean {
  return group.items.some(item => isDestinationActive(item, currentView));
}

/** Every distinct, real (non-Coming-Soon, non-theme-toggle) view id this
 * sidebar can navigate to — used by the regression test to prove nothing
 * was dropped during the reorganization. */
export function allReachableViewIds(): string[] {
  const ids = new Set<string>();
  for (const group of NAV_GROUPS) {
    for (const item of group.items) {
      if (!item.comingSoon && !item.isThemeToggle && item.view) ids.add(item.view);
    }
  }
  return Array.from(ids);
}
