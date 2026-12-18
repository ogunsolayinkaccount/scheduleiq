// Schedule Quality Gate (ScheduleIQ 2.0 Phase 1) — a presentation layer
// only. Every check, count, percentage, and severity is computed server-
// side by quality_engine.assess_quality() (reused verbatim from the
// pre-existing engine, extended with per-activity evidence and four new
// checks — see scheduler/quality_engine.py); nothing here recalculates a
// check or a score. Controlled props (projectId/versionId/versions),
// matching ScheduleExplorer.tsx's established pattern — this always
// reflects the Field Dashboard's own selected project/version, never a
// second, competing selector.
import { useEffect, useState } from "react";
import { sfetch } from "./projectScope";
import { formatDataDate, versionSelectLabel } from "./dateFormat";
import {
  severityLabel, severityColor, sortFindingsBySeverity, summarizeFindingsBySeverity,
  qualityScoreBand, findingEvidenceIds, type QualityFinding,
} from "./scheduleQualityFormat";

const C = {
  bg: "#f5f2ec", panel: "#ede9df", card: "#ffffff", card2: "#f0ece4",
  border: "#d4ccc0", accent: "#d97000", gold: "#b89200", green: "#00936b",
  amber: "#c47c00", red: "#d93030", purple: "#7c3aed", orange: "#c85000",
  text: "#1c1410", muted: "#7a6454", muted2: "#a08870",
};
const API = "";

function useScheduleQualityGate(projectId: string, versionId: string) {
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!projectId) { setData(null); return; }
    setLoading(true); setError(null);
    const params = versionId ? `?currentVersion=${encodeURIComponent(versionId)}` : "";
    sfetch(`${API}/api/projects/${projectId}/schedule-quality-gate/${params}`)
      .then(async r => { const t = await r.text(); if (!r.ok) throw new Error(t); return JSON.parse(t); })
      .then(setData).catch((e: any) => setError(e.message || String(e))).finally(() => setLoading(false));
  }, [projectId, versionId]);

  return { data, loading, error };
}

function ScoreBadge({ score }: { score: number }) {
  const band = qualityScoreBand(score);
  const color = band.tone === "good" ? C.green : band.tone === "fair" ? C.amber : C.red;
  return (
    <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
      <div style={{ fontSize: 28, fontWeight: 800, color }}>{score.toFixed(0)}</div>
      <div>
        <div style={{ fontSize: 11, fontWeight: 700, color, textTransform: "uppercase" }}>{band.label}</div>
        <div style={{ fontSize: 10, color: C.muted }}>Overall Quality Score (illustrative — not a DCMA compliance claim)</div>
      </div>
    </div>
  );
}

function SeverityPill({ severity, count }: { severity: string; count: number }) {
  if (count === 0) return null;
  const color = severityColor(severity);
  return (
    <span style={{ background: `${color}18`, border: `1px solid ${color}60`, color, borderRadius: 7, padding: "4px 10px", fontSize: 11, fontWeight: 700 }}>
      {count} {severityLabel(severity)}
    </span>
  );
}

function FindingRow({ finding, evidenceIds }: { finding: QualityFinding; evidenceIds: string[] }) {
  const color = severityColor(finding.severity);
  const shown = evidenceIds.slice(0, 10);
  const remaining = evidenceIds.length - shown.length;
  return (
    <div style={{ borderLeft: `4px solid ${color}`, background: C.card2, borderRadius: 6, padding: "10px 14px", marginBottom: 8 }}>
      <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 4 }}>
        <span style={{ fontSize: 10, fontWeight: 800, color, textTransform: "uppercase", letterSpacing: 0.3 }}>{severityLabel(finding.severity)}</span>
        <span style={{ fontSize: 12, fontWeight: 700, color: C.text }}>{finding.check}</span>
        {finding.notImplemented && (
          <span style={{ fontSize: 9, color: C.muted2, background: C.panel, borderRadius: 4, padding: "1px 6px" }}>Planned — not yet implemented</span>
        )}
      </div>
      <div style={{ fontSize: 12, color: C.text, marginBottom: 4 }}>{finding.detail}</div>
      {finding.recommendation && (
        <div style={{ fontSize: 11, color: C.muted, fontStyle: "italic" }}>Recommendation: {finding.recommendation}</div>
      )}
      {shown.length > 0 && (
        <div style={{ fontSize: 10, color: C.muted2, marginTop: 4, fontFamily: "monospace" }}>
          Affected: {shown.join(", ")}{remaining > 0 ? ` (+${remaining} more)` : ""}
        </div>
      )}
    </div>
  );
}

export default function ScheduleQualityGate({ projectId, versionId, versions }: {
  projectId: string; versionId: string; versions: any[];
}) {
  const { data, loading, error } = useScheduleQualityGate(projectId, versionId);

  if (!projectId) return <div style={{ textAlign: "center", color: C.muted, padding: 40 }}>Select a project above to begin.</div>;
  if (loading && !data) return <div style={{ color: C.accent, padding: 20 }}>Running Schedule Quality Gate…</div>;
  if (error) return <div style={{ color: C.red, padding: 20 }}>{error}</div>;
  if (!data) return null;

  const findings: QualityFinding[] = sortFindingsBySeverity(data.findings || []);
  const severityCounts = summarizeFindingsBySeverity(findings);
  const versionLabel = versions.find((v: any) => v.id === versionId);
  const newChecks = new Set(['wbs_integrity', 'calendar_integrity', 'longest_path_provenance', 'relationship_integrity']);
  const hasNewCheckFindings = findings.some(f => f.checkKey && newChecks.has(f.checkKey));

  return (
    <div>
      <div style={{ display: "flex", flexWrap: "wrap", gap: 20, alignItems: "center", background: C.panel, border: `1px solid ${C.border}`, borderRadius: 10, padding: "14px 16px", marginBottom: 12 }}>
        <ScoreBadge score={data.overall_score} />
        <div style={{ width: 1, background: C.border, alignSelf: "stretch" }} />
        <div><span style={{ fontSize: 10, color: C.muted, textTransform: "uppercase" }}>Data Date</span><div style={{ fontSize: 13, fontWeight: 700, color: C.text }}>{formatDataDate(data.currentDataDate)}</div></div>
        <div><span style={{ fontSize: 10, color: C.muted, textTransform: "uppercase" }}>Schedule Version</span><div style={{ fontSize: 13, fontWeight: 700, color: C.text }}>{data.currentVersionLabel || (versionLabel ? versionSelectLabel(versionLabel) : "—")}</div></div>
        <div><span style={{ fontSize: 10, color: C.muted, textTransform: "uppercase" }}>Threshold Profile</span><div style={{ fontSize: 13, fontWeight: 700, color: C.text }}>{data.thresholdProfileName || "Default"}</div></div>
        <div><span style={{ fontSize: 10, color: C.muted, textTransform: "uppercase" }}>Activities Evaluated</span><div style={{ fontSize: 13, fontWeight: 700, color: C.text }}>{data.activity_count?.toLocaleString?.() ?? data.activity_count}</div></div>
      </div>

      <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 12 }}>
        <SeverityPill severity="RED" count={severityCounts.RED} />
        <SeverityPill severity="YELLOW" count={severityCounts.YELLOW} />
        <SeverityPill severity="INFO" count={severityCounts.INFO} />
        {findings.length === 0 && (
          <span style={{ background: `${C.green}18`, border: `1px solid ${C.green}60`, color: C.green, borderRadius: 7, padding: "4px 10px", fontSize: 11, fontWeight: 700 }}>
            No findings — schedule passes every check at current thresholds.
          </span>
        )}
      </div>

      {hasNewCheckFindings && (
        <div style={{ background: `${C.gold}18`, border: `1px solid ${C.gold}60`, borderRadius: 8, padding: "8px 12px", marginBottom: 12, fontSize: 11, color: C.text }}>
          ⚠ WBS Integrity, Calendar Integrity, Longest Path Provenance, and Incomplete Relationship Data are new checks in this release. They appear as findings below but are not yet factored into the Overall Quality Score above.
        </div>
      )}

      {findings.length === 0 ? null : findings.map((f, i) => (
        <FindingRow key={`${f.checkKey || f.check}-${i}`} finding={f} evidenceIds={findingEvidenceIds(data.checks, f.checkKey)} />
      ))}
    </div>
  );
}
