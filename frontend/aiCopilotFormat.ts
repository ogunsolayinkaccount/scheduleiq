// AI Project Controls Copilot — pure formatting/routing helpers, pulled
// out of AICopilot.tsx so they are unit-testable without a React/DOM
// harness, matching the delayRadarFormat.ts/dashboardFormat.ts pattern.
// Every value these functions operate on comes verbatim from
// copilot_evidence.py's standardized evidence contract — nothing here
// recalculates a score, date, float, or confidence tier.

export type CopilotEvidenceItem = {
  evidenceId: string;
  sourceModule: string;
  entityId?: string | null;
  metricName: string;
  metricValue: any;
  confidence: string;
  limitations?: string | null;
  navigationContext?: { destination?: string; category?: string; entityId?: string } | null;
};

export const CONFIDENCE_LABELS: Record<string, string> = {
  VERIFIED_SOURCE_METADATA: "Verified Source Metadata",
  DIRECTLY_OBSERVED_FACT: "Directly Observed Fact",
  DETERMINISTIC_CALCULATED_RESULT: "Calculated Result",
  INFERRED_RISK_INDICATOR: "Inferred (Review Before Relying On)",
  HYPOTHETICAL_SCENARIO_RESULT: "Hypothetical Scenario Result",
  UNAVAILABLE: "Unavailable",
};

// Server never sends a bare value for missing data (it sends the
// literal string "Unavailable" or the confidence tier UNAVAILABLE) —
// this distinguishes a genuinely missing metric from a real falsy
// value like 0, so a 0% reliability score is never shown as "missing".
export function isEvidenceUnavailable(item: Pick<CopilotEvidenceItem, "confidence" | "metricValue">): boolean {
  return item.confidence === "UNAVAILABLE" || item.metricValue === "Unavailable";
}

export function formatConfidenceLabel(confidence: string): string {
  return CONFIDENCE_LABELS[confidence] || confidence;
}

// Cross-module navigation target for one evidence item — mirrors
// delayRadarFormat.ts's navigationTargetsFor, kept as its own pure
// function so the routing decision is unit-tested without a DOM.
export type EvidenceNavigationTarget = { destination: "timeMachineActivity" | "timeMachineMilestone"; activityOrMilestoneId: string };

export function evidenceNavigationTarget(item: CopilotEvidenceItem): EvidenceNavigationTarget | null {
  const ctx = item.navigationContext;
  if (!ctx) return null;
  if (ctx.destination === "milestoneEvolution" && ctx.entityId) {
    return { destination: "timeMachineMilestone", activityOrMilestoneId: ctx.entityId };
  }
  if (ctx.entityId) {
    return { destination: "timeMachineActivity", activityOrMilestoneId: ctx.entityId };
  }
  return null;
}

export type EvidenceCoverageSummary = { totalItems: number; unavailableCount: number; byModule: Record<string, number> };

export function summarizeEvidenceCoverage(items: CopilotEvidenceItem[]): EvidenceCoverageSummary {
  const byModule: Record<string, number> = {};
  let unavailableCount = 0;
  for (const item of items) {
    byModule[item.sourceModule] = (byModule[item.sourceModule] || 0) + 1;
    if (isEvidenceUnavailable(item)) unavailableCount += 1;
  }
  return { totalItems: items.length, unavailableCount, byModule };
}

// Phase 5D items 6/7/8 — pure text formatting for the structured
// executive briefing / weekly schedule narrative, so "Copy Report" /
// "Copy Section" never depend on a DOM/clipboard harness to unit-test.
// Every value rendered here comes verbatim from executive_briefing.py's
// own section dict — this never invents a number or a finding.

export function humanizeSectionKey(key: string): string {
  const spaced = key.replace(/([A-Z])/g, " $1");
  return spaced.charAt(0).toUpperCase() + spaced.slice(1);
}

export function formatSectionAsText(sectionKey: string, section: any): string {
  const title = humanizeSectionKey(sectionKey);
  if (section == null) return `${title}\nUnavailable.`;
  if (section.text) return `${title}\n${section.text}`;
  if (section.available === false) return `${title}\nUnavailable: ${section.reason || "No evidence was available."}`;
  if (Array.isArray(section.findings) && section.findings.length > 0) {
    return `${title}\n${section.findings.map((f: string) => `- ${f}`).join("\n")}`;
  }
  if (section.project || section.version) {
    const bits = [];
    if (section.project?.name) bits.push(`Project: ${section.project.name}`);
    if (section.version?.dataDate) bits.push(`Data Date: ${section.version.dataDate}`);
    return `${title}\n${bits.join(" | ") || "Unavailable."}`;
  }
  return `${title}\nNo findings.`;
}

export function formatStructuredReportAsText(report: { reportType: string; project: any; sections: Record<string, any> }): string {
  const header = report.reportType === "EXECUTIVE_BRIEFING" ? "Weekly Executive Briefing" : "Weekly Schedule Narrative";
  const parts = [`${header} — ${report.project?.name || "Project"}`, ""];
  for (const [key, section] of Object.entries(report.sections || {})) {
    parts.push(formatSectionAsText(key, section), "");
  }
  return parts.join("\n").trim();
}

// Groups rejected analytical claims by their rejectionReason's first
// listed problem code, so the frontend can show e.g. "2 value mismatches"
// rather than a raw, unreadable "VALUE_MISMATCH+UNIT_MISMATCH" string.
export function summarizeRejectedClaimReasons(rejectedClaims: { rejectionReason?: string }[]): Record<string, number> {
  const counts: Record<string, number> = {};
  for (const claim of rejectedClaims) {
    const codes = (claim.rejectionReason || "UNKNOWN").split("+");
    for (const code of codes) counts[code] = (counts[code] || 0) + 1;
  }
  return counts;
}
