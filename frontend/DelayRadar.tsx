// Predictive Delay Radar (ScheduleIQ 2.0 Phase 4, first increment).
// A presentation layer only — every warning/score/trend figure here is
// computed server-side by delay_radar_engine.py's build_early_warnings
// (an ORCHESTRATION layer over the existing update_intelligence.py /
// time_machine_history.py engines, never a duplicate calculation),
// called via GET /api/projects/<id>/delay-radar/. Risk scores are
// explicitly ordinal prioritization indicators, never fabricated
// probabilities — this page never attaches a "% likely to delay" figure
// anywhere. This first increment covers Executive Overview, the Early
// Warning Register (milestone deterioration + float erosion +
// procurement risk together), Schedule Reliability, and Procurement
// Risk. Milestone Risk Intelligence as its own dedicated tab, Logic &
// Constraint Risk, deeper historical trend charts, and Excel reporting
// are explicitly DEFERRED to a later increment — see the delivery
// report, never silently implied as complete here.
import { useEffect, useState } from "react";
import { sfetch } from "./projectScope";
import { versionSelectLabel } from "./dateFormat";
import { useTheme, type ThemeTokens } from "./theme";
import { BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, Cell } from "recharts";
import { filterWarnings, formatRiskStatusLabel, navigationTargetsFor } from "./delayRadarFormat";

const API = "";

function useDelayRadarContext() {
  const [projects, setProjects] = useState<any[]>([]);
  const [projectId, setProjectId] = useState("");
  const [versions, setVersions] = useState<any[]>([]);
  const [startVersionId, setStartVersionId] = useState("");
  const [endVersionId, setEndVersionId] = useState("");

  useEffect(() => {
    fetch(`${API}/api/projects/?withVersions=true`).then(r => r.json()).then(d => setProjects(d.projects || [])).catch(() => {});
  }, []);

  useEffect(() => {
    if (!projectId) { setVersions([]); setStartVersionId(""); setEndVersionId(""); return; }
    let cancelled = false;
    sfetch(`${API}/api/projects/${projectId}/versions/`).then(r => r.json()).then(d => {
      if (cancelled) return;
      const vs = (d.versions || []).slice().reverse(); // oldest-first for a timeline range picker
      setVersions(vs);
      setStartVersionId(vs[0]?.id || "");
      setEndVersionId(vs[vs.length - 1]?.id || "");
    }).catch(() => { if (!cancelled) setVersions([]); });
    return () => { cancelled = true; };
  }, [projectId]);

  const onSetProjectId = (id: string) => { setProjectId(id); setVersions([]); setStartVersionId(""); setEndVersionId(""); };

  return { projects, projectId, setProjectId: onSetProjectId, versions, startVersionId, setStartVersionId, endVersionId, setEndVersionId };
}

function useDelayRadar(projectId: string, startVersionId: string, endVersionId: string, includeTrend: boolean) {
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!projectId || !startVersionId || !endVersionId) { setData(null); return; }
    setLoading(true); setError(null);
    // includeHistoricalTrend is opt-in — it roughly doubles the cost of
    // this request (recomputes the whole register one version earlier
    // too), so it is never fetched unless the user asks for it.
    const trendParam = includeTrend ? "&includeHistoricalTrend=true" : "";
    sfetch(`${API}/api/projects/${projectId}/delay-radar/?startVersion=${startVersionId}&endVersion=${endVersionId}${trendParam}`)
      .then(async r => { const t = await r.text(); if (!r.ok) throw new Error(t); return JSON.parse(t); })
      .then(setData).catch((e: any) => setError(e.message || String(e))).finally(() => setLoading(false));
  }, [projectId, startVersionId, endVersionId, includeTrend]);

  return { data, loading, error };
}

function KpiTile({ label, value, color, C, sub }: { label: string; value: string; color: string; C: ThemeTokens; sub?: string }) {
  return (
    <div style={{ background: C.card, border: `1px solid ${C.border}`, borderRadius: 10, padding: "12px 14px", boxShadow: C.shadow }}>
      <div style={{ fontSize: 10, color: C.muted, textTransform: "uppercase", letterSpacing: "0.04em", marginBottom: 4 }}>{label}</div>
      <div style={{ fontSize: 18, fontWeight: 800, color }}>{value}</div>
      {sub && <div style={{ fontSize: 10, color: C.muted2, marginTop: 2 }}>{sub}</div>}
    </div>
  );
}

function SectionTitle({ C, children }: { C: ThemeTokens; children: any }) {
  return <div style={{ fontSize: 13, fontWeight: 800, color: C.text, marginBottom: 10 }}>{children}</div>;
}

const SEVERITY_COLOR_KEY: Record<string, keyof ThemeTokens> = {
  CRITICAL: "criticalOnly", HIGH: "criticalOnly", MEDIUM: "amber", LOW: "healthy",
};

type Tab = "overview" | "register" | "milestones" | "activity" | "float" | "logic" | "reliability" | "procurement";
const TABS: { key: Tab; label: string }[] = [
  { key: "overview", label: "Executive Overview" },
  { key: "register", label: "Early Warning Register" },
  { key: "milestones", label: "Milestone Risk" },
  { key: "activity", label: "Activity Risk" },
  { key: "float", label: "Float Erosion" },
  { key: "logic", label: "Logic & Constraint Risk" },
  { key: "reliability", label: "Schedule Reliability" },
  { key: "procurement", label: "Procurement Risk" },
];

// Cross-module navigation (ScheduleIQ 2.0 Phase 4C item 6) — every
// warning/entity here already carries its own project/version/activity/
// milestone identity; these callbacks are how that identity is handed
// to the EXISTING destination pages (never a new navigation mechanism,
// never a page that doesn't already exist). Optional — when the host
// app doesn't supply one, the corresponding button is simply not
// rendered, never a broken link.
export type DelayRadarNavProps = {
  onNavigateToTimeMachine?: (projectId: string, tab?: string, activityId?: string, milestoneId?: string) => void;
  onNavigateToRecoverySimulator?: (projectId: string, versionId?: string) => void;
  // Intentionally NO riskKey parameter — the existing Risk Register
  // (RiskIntelligence.tsx) computes its own entries independently via
  // risk_register.py's own float/criticality/deterioration signals,
  // which never reads Delay Radar's composite DELAY_RADAR:category:
  // entityId keys. Passing one through to that page's own riskKey prop
  // would force it onto its unrelated "Recovery Scenarios" tab and
  // auto-create an unintended scenario there — this link only ever
  // opens the Risk Register tab itself, never a specific highlighted row.
  onNavigateToRiskRegister?: (projectId: string, versionId?: string) => void;
  onNavigateToFieldPanel?: (projectId: string, versionId: string, panel: "quality" | "explorer" | "weekly") => void;
};

export default function DelayRadar({
  onNavigateToTimeMachine, onNavigateToRecoverySimulator, onNavigateToRiskRegister, onNavigateToFieldPanel,
}: DelayRadarNavProps = {}) {
  const { tokens: C, mode } = useTheme();
  const ctx = useDelayRadarContext();
  const [tab, setTab] = useState<Tab>("overview");
  const [includeTrend, setIncludeTrend] = useState(false);
  const { data, loading, error } = useDelayRadar(ctx.projectId, ctx.startVersionId, ctx.endVersionId, includeTrend);

  const selectStyle: any = { background: C.card, border: `1px solid ${C.border}`, borderRadius: 7, padding: "7px 12px", fontSize: 13, fontFamily: "inherit", color: C.text, minWidth: 220, colorScheme: mode };

  return (
    <div style={{ background: C.bg, margin: -22, padding: 22, minHeight: "calc(100vh - 140px)" }}>
      <div style={{ marginBottom: 16 }}>
        <div style={{ fontSize: 24, fontWeight: 900, color: C.text, letterSpacing: "-0.01em" }}>
          Predictive Delay <span style={{ color: C.gold }}>Radar</span>
        </div>
        <div style={{ fontSize: 12, color: C.muted, marginTop: 2 }}>
          Evidence-backed early warnings from this project's own historical updates — ordinal prioritization indicators, never fabricated delay probabilities.
        </div>
      </div>

      <div style={{ display: "flex", gap: 4, marginBottom: 16, borderBottom: `1px solid ${C.border}` }}>
        {TABS.map(t => (
          <button key={t.key} onClick={() => setTab(t.key)}
            style={{
              background: "transparent", border: "none", borderBottom: tab === t.key ? `2px solid ${C.gold}` : "2px solid transparent",
              color: tab === t.key ? C.text : C.muted, fontWeight: tab === t.key ? 800 : 600, fontSize: 13,
              padding: "8px 14px", cursor: "pointer", fontFamily: "inherit",
            }}>
            {t.label}
          </button>
        ))}
      </div>

      <div style={{ display: "flex", gap: 14, alignItems: "flex-end", marginBottom: 16, flexWrap: "wrap" }}>
        <div>
          <div style={{ fontSize: 10, color: C.muted, marginBottom: 3, textTransform: "uppercase" }}>Project</div>
          <select value={ctx.projectId} onChange={e => ctx.setProjectId(e.target.value)} style={selectStyle}>
            <option value="">Select a project…</option>
            {ctx.projects.map((p: any) => <option key={p.id} value={p.id}>{p.name} ({p.versionCount})</option>)}
          </select>
        </div>
        {ctx.projectId && ctx.versions.length > 0 && (
          <>
            <div>
              <div style={{ fontSize: 10, color: C.muted, marginBottom: 3, textTransform: "uppercase" }}>From Version</div>
              <select value={ctx.startVersionId} onChange={e => ctx.setStartVersionId(e.target.value)} style={selectStyle}>
                {ctx.versions.map((v: any) => <option key={v.id} value={v.id}>{versionSelectLabel(v)}</option>)}
              </select>
            </div>
            <div>
              <div style={{ fontSize: 10, color: C.muted, marginBottom: 3, textTransform: "uppercase" }}>To Version</div>
              <select value={ctx.endVersionId} onChange={e => ctx.setEndVersionId(e.target.value)} style={selectStyle}>
                {ctx.versions.map((v: any) => <option key={v.id} value={v.id}>{versionSelectLabel(v)}</option>)}
              </select>
            </div>
          </>
        )}
        {ctx.projectId && (
          <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 11, color: C.muted, cursor: "pointer", paddingBottom: 7 }}
            title="Recomputes the full register one version earlier for comparison — roughly doubles this request's cost, so it is opt-in.">
            <input type="checkbox" checked={includeTrend} onChange={e => setIncludeTrend(e.target.checked)} />
            Include Historical Risk Trend
          </label>
        )}
        {ctx.projectId && ctx.endVersionId && onNavigateToRecoverySimulator && (
          <button onClick={() => onNavigateToRecoverySimulator(ctx.projectId, ctx.endVersionId)}
            style={{ background: "transparent", border: `1px solid ${C.border}`, borderRadius: 7, padding: "7px 12px", fontSize: 12, color: C.text, cursor: "pointer", fontFamily: "inherit" }}>
            Model Recovery in Recovery Simulator →
          </button>
        )}
      </div>

      {!ctx.projectId && (
        <div style={{ textAlign: "center", color: C.muted, padding: 40, background: C.panel, border: `1px solid ${C.border}`, borderRadius: 10 }}>
          Select a project and historical version range above to begin.
        </div>
      )}

      {loading && <div style={{ color: C.gold, padding: 12 }}>Analyzing historical versions…</div>}
      {error && <div style={{ color: C.criticalOnly, padding: 12 }}>{error}</div>}

      {data && data.available && Object.keys(data.dataDateConflicts || {}).length > 0 && (
        <div style={{ background: `${C.amber}18`, border: `1px solid ${C.amber}60`, borderRadius: 8, padding: "9px 14px", marginBottom: 16, fontSize: 12, color: C.text }}>
          ⚠ Duplicate Data Date(s) detected in this version range — multiple uploads share the same Data Date: {Object.keys(data.dataDateConflicts).join(", ")}. Each is still analyzed as its own step.
        </div>
      )}

      {data && data.available && tab === "overview" && <OverviewTab C={C} data={data} />}
      {data && data.available && tab === "register" && <RegisterTab C={C} data={data} projectId={ctx.projectId}
        onNavigateToTimeMachine={onNavigateToTimeMachine} onNavigateToRiskRegister={onNavigateToRiskRegister} onNavigateToFieldPanel={onNavigateToFieldPanel} />}
      {data && data.available && tab === "milestones" && <MilestoneTab C={C} data={data} />}
      {data && data.available && tab === "activity" && <ActivityRiskTab C={C} data={data} />}
      {data && data.available && tab === "float" && <FloatErosionTab C={C} data={data} />}
      {data && data.available && tab === "logic" && <LogicRiskTab C={C} data={data} />}
      {data && data.available && tab === "reliability" && <ReliabilityTab C={C} data={data} />}
      {data && data.available && tab === "procurement" && <ProcurementTab C={C} data={data} />}
    </div>
  );
}

function OverviewTab({ C, data }: { C: ThemeTokens; data: any }) {
  const chartData = Object.entries(data.countsByCategory || {}).map(([category, count]) => ({ category, count }));
  return (
    <div>
      <SectionTitle C={C}>Executive Risk Overview</SectionTitle>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(180px,1fr))", gap: 10, marginBottom: 20 }}>
        <KpiTile C={C} label="Total Early Warnings" value={String(data.warningCount)} color={data.warningCount ? C.amber : C.healthy} />
        <KpiTile C={C} label="Critical" value={String(data.countsBySeverity?.CRITICAL ?? 0)} color={C.criticalOnly} />
        <KpiTile C={C} label="High" value={String(data.countsBySeverity?.HIGH ?? 0)} color={C.criticalOnly} />
        <KpiTile C={C} label="Medium" value={String(data.countsBySeverity?.MEDIUM ?? 0)} color={C.amber} />
        <KpiTile C={C} label="Low" value={String(data.countsBySeverity?.LOW ?? 0)} color={C.healthy} />
        <KpiTile C={C} label="Versions Analyzed" value={String((data.versionsAnalyzed || []).length)} color={C.text} />
      </div>

      {data.floatErosionAvailable === false && (
        <div style={{ color: C.muted, fontSize: 12, marginBottom: 16 }}>Float erosion unavailable: {data.floatErosionUnavailableReason}</div>
      )}
      {data.floatErosionSummary && (
        <div style={{ display: "flex", gap: 16, flexWrap: "wrap", marginBottom: 20, fontSize: 11, color: C.muted }}>
          <span>Activities tracked: {data.floatErosionSummary.activitiesTracked}</span>
          <span>Newly critical: {data.floatErosionSummary.newlyCriticalCount}</span>
          <span>Newly negative float: {data.floatErosionSummary.newlyNegativeFloatCount}</span>
          <span>Persistent negative float: {data.floatErosionSummary.persistentNegativeFloatCount}</span>
          <span>Repeated erosion: {data.floatErosionSummary.repeatedErosionCount}</span>
        </div>
      )}

      {chartData.length > 0 && (
        <>
          <SectionTitle C={C}>Risk Concentration by Category</SectionTitle>
          <ResponsiveContainer width="100%" height={Math.max(100, chartData.length * 36 + 40)}>
            <BarChart data={chartData} layout="vertical" margin={{ left: 10, right: 30 }}>
              <CartesianGrid strokeDasharray="3 3" stroke={C.border} />
              <XAxis type="number" tick={{ fill: C.muted, fontSize: 10 }} />
              <YAxis type="category" dataKey="category" width={160} tick={{ fill: C.text, fontSize: 11 }} />
              <Tooltip content={({ active, payload }: any) => {
                if (!active || !payload?.length) return null;
                return <div style={{ background: C.card, border: `1px solid ${C.border}`, borderRadius: 8, padding: "6px 10px", fontSize: 11 }}>{payload[0].payload.category}: {payload[0].payload.count}</div>;
              }} />
              <Bar dataKey="count" radius={[0, 4, 4, 0]} fill={C.gold} />
            </BarChart>
          </ResponsiveContainer>
        </>
      )}

      <HistoricalTrendSection C={C} trend={data.historicalTrend} />

      <div style={{ fontSize: 10, color: C.muted2, fontStyle: "italic", marginTop: 16 }}>{data.methodology?.riskScoring}</div>
    </div>
  );
}

function HistoricalTrendSection({ C, trend }: { C: ThemeTokens; trend: any }) {
  if (!trend) return null;
  if (!trend.available) {
    return (
      <div style={{ color: C.muted, fontSize: 12, marginBottom: 16 }}>
        Historical Risk Trend unavailable: {trend.reason || "Insufficient version history."}
      </div>
    );
  }
  return (
    <div style={{ marginBottom: 20 }}>
      <SectionTitle C={C}>Historical Risk Trend</SectionTitle>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(180px,1fr))", gap: 10, marginBottom: 8 }}>
        <KpiTile C={C} label="Newly Detected" value={String(trend.newlyDetectedCount ?? (trend.newlyDetected || []).length)} color={C.amber} />
        <KpiTile C={C} label="Persistent" value={String(trend.persistentCount ?? (trend.persistent || []).length)} color={C.criticalOnly} />
        <KpiTile C={C} label="No Longer Detected" value={String(trend.noLongerDetectedCount ?? (trend.noLongerDetected || []).length)} color={C.healthy} />
      </div>
      <div style={{ fontSize: 10, color: C.muted2, fontStyle: "italic" }}>{trend.caveat}</div>
    </div>
  );
}

const RISK_STATUS_OPTIONS = ["OPEN", "UNDER_REVIEW", "MITIGATION_PLANNED", "MITIGATION_IN_PROGRESS", "MONITORING", "CLOSED"];

const _NAV_BTN_STYLE = (C: ThemeTokens): any => ({
  background: "transparent", border: `1px solid ${C.border}`, borderRadius: 5, padding: "2px 7px",
  fontSize: 10, color: C.text, cursor: "pointer", fontFamily: "inherit", marginRight: 4, marginBottom: 2,
});

// Phase 4C item 6 — navigationTargetsFor (delayRadarFormat.ts) decides
// WHICH existing destinations apply to this warning (unit-tested there,
// without a DOM); this component only wires each target's click to the
// matching callback. The Risk Register destination always uses the
// warning's bare entityId (the Activity Code), NEVER w.riskKey —
// risk_register.py's own id space is bare Activity Codes, a DIFFERENT
// convention from Delay Radar's own "DELAY_RADAR:category:entityId"
// composite key used ONLY for Delay Radar's own acknowledgement
// workflow above.
function NavigateButtons({ C, w, projectId, onNavigateToTimeMachine, onNavigateToRiskRegister, onNavigateToFieldPanel }: {
  C: ThemeTokens; w: any; projectId: string;
} & DelayRadarNavProps) {
  const btnStyle = _NAV_BTN_STYLE(C);
  const handlers: Record<string, (() => void) | undefined> = {
    timeMachine: onNavigateToTimeMachine && (() => w.entityType === "MILESTONE"
      ? onNavigateToTimeMachine(projectId, "milestoneEvolution", undefined, w.entityId)
      : onNavigateToTimeMachine(projectId, "activityHistory", w.entityId)),
    qualityGate: onNavigateToFieldPanel && (() => onNavigateToFieldPanel(projectId, w.sourceVersionId, "quality")),
    criticalPath: onNavigateToFieldPanel && (() => onNavigateToFieldPanel(projectId, w.sourceVersionId, "explorer")),
    riskRegister: onNavigateToRiskRegister && (() => onNavigateToRiskRegister(projectId, w.sourceVersionId)),
  };
  const buttons = navigationTargetsFor(w).map(t => handlers[t.key] && (
    <button key={t.key} style={btnStyle} onClick={handlers[t.key]}
      title={t.key === "riskRegister" ? "Opens the Risk Register tab — this activity may not appear there, since that register is computed independently and does not yet cover every Delay Radar category." : undefined}>
      {t.label}
    </button>
  )).filter(Boolean);
  if (!buttons.length) return <span style={{ color: C.muted2, fontSize: 10 }}>—</span>;
  return <div style={{ display: "flex", flexWrap: "wrap", maxWidth: 220 }}>{buttons}</div>;
}

function RegisterTab({ C, data, projectId, onNavigateToTimeMachine, onNavigateToRiskRegister, onNavigateToFieldPanel }: {
  C: ThemeTokens; data: any; projectId: string;
} & DelayRadarNavProps) {
  const [severityFilter, setSeverityFilter] = useState("");
  const [categoryFilter, setCategoryFilter] = useState("");
  const [confidenceFilter, setConfidenceFilter] = useState("");
  const [entityTypeFilter, setEntityTypeFilter] = useState("");
  const [activityStatusFilter, setActivityStatusFilter] = useState("");
  const [busyRiskKey, setBusyRiskKey] = useState<string | null>(null);
  const [overrides, setOverrides] = useState<Record<string, any>>({});
  const warnings: any[] = data.warnings || [];
  const categories = Array.from(new Set(warnings.map(w => w.category)));
  const entityTypes = Array.from(new Set(warnings.map(w => w.entityType).filter(Boolean)));
  const activityStatuses = Array.from(new Set(warnings.map(w => w.activityStatus).filter(Boolean)));
  const filtered = filterWarnings(warnings, {
    severity: severityFilter, category: categoryFilter, confidence: confidenceFilter,
    entityType: entityTypeFilter, activityStatus: activityStatusFilter,
  });

  // Phase 4C item 2 — reuses the EXISTING risk register endpoint
  // (@require_role('SCHEDULER')); never creates a second register.
  // Keyed by the warning's own riskKey (category + entity, never bare
  // entityId) so acknowledging one warning on an activity never
  // silently acknowledges a DIFFERENT warning category on that same
  // activity. Generated warnings stay read-only until this explicit
  // PATCH runs.
  const acknowledge = (riskKey: string, status: string) => {
    setBusyRiskKey(riskKey);
    sfetch(`${API}/api/projects/${projectId}/risk-register/${encodeURIComponent(riskKey)}/`, {
      method: "PATCH", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ status }),
    }).then(async r => { const t = await r.text(); if (!r.ok) throw new Error(t); return JSON.parse(t); })
      .then(result => setOverrides(prev => ({ ...prev, [riskKey]: result })))
      .catch(() => {}).finally(() => setBusyRiskKey(null));
  };

  return (
    <div>
      <SectionTitle C={C}>Early Warning Register</SectionTitle>
      <div style={{ fontSize: 11, color: C.muted, marginBottom: 10 }}>
        {data.warningCount} warnings across {data.uniqueEntityCount} unique activities/milestones — a warning count is NOT a count of unique affected entities (one entity can carry warnings in more than one category).
      </div>
      <div style={{ display: "flex", gap: 10, marginBottom: 12, flexWrap: "wrap" }}>
        <select value={severityFilter} onChange={e => setSeverityFilter(e.target.value)} style={{ background: C.card, border: `1px solid ${C.border}`, borderRadius: 7, padding: "6px 10px", fontSize: 12, color: C.text }}>
          <option value="">All Severities</option>
          {["CRITICAL", "HIGH", "MEDIUM", "LOW"].map(s => <option key={s} value={s}>{s}</option>)}
        </select>
        <select value={categoryFilter} onChange={e => setCategoryFilter(e.target.value)} style={{ background: C.card, border: `1px solid ${C.border}`, borderRadius: 7, padding: "6px 10px", fontSize: 12, color: C.text }}>
          <option value="">All Categories</option>
          {categories.map(c => <option key={c} value={c}>{c}</option>)}
        </select>
        <select value={confidenceFilter} onChange={e => setConfidenceFilter(e.target.value)} style={{ background: C.card, border: `1px solid ${C.border}`, borderRadius: 7, padding: "6px 10px", fontSize: 12, color: C.text }}>
          <option value="">All Confidence Levels</option>
          {["VERIFIED", "OBSERVED", "INFERRED"].map(c => <option key={c} value={c}>{c}</option>)}
        </select>
        <select value={entityTypeFilter} onChange={e => setEntityTypeFilter(e.target.value)} style={{ background: C.card, border: `1px solid ${C.border}`, borderRadius: 7, padding: "6px 10px", fontSize: 12, color: C.text }}>
          <option value="">All Entity Types (Activity/Milestone/Project)</option>
          {entityTypes.map(t => <option key={t} value={t}>{t}</option>)}
        </select>
        {activityStatuses.length > 0 && (
          <select value={activityStatusFilter} onChange={e => setActivityStatusFilter(e.target.value)} style={{ background: C.card, border: `1px solid ${C.border}`, borderRadius: 7, padding: "6px 10px", fontSize: 12, color: C.text }}
            title="Only FLOAT_EROSION/PROCUREMENT_RISK warnings carry an activity status — other categories never match a status filter.">
            <option value="">All Activity Statuses</option>
            {activityStatuses.map(s => <option key={s} value={s}>{s}</option>)}
          </select>
        )}
        <div style={{ fontSize: 11, color: C.muted, alignSelf: "center" }}>{filtered.length} of {warnings.length} warnings</div>
      </div>
      <div style={{ border: `1px solid ${C.border}`, borderRadius: 10, overflow: "hidden", overflowX: "auto" }}>
        <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12 }}>
          <thead><tr style={{ background: C.card2 }}>
            {["Severity", "Category", "Entity", "Score", "Confidence", "Reason", "Risk Register", "Investigate"].map(h => (
              <th key={h} style={{ textAlign: "left", padding: "7px 10px", fontSize: 10, color: C.muted, textTransform: "uppercase", borderBottom: `1px solid ${C.border}`, whiteSpace: "nowrap" }}>{h}</th>
            ))}
          </tr></thead>
          <tbody>
            {filtered.slice(0, 300).map((w: any) => {
              const riskStatus = overrides[w.riskKey] ?? w.riskRegisterStatus;
              return (
                <tr key={w.warningId} style={{ borderBottom: `1px solid ${C.border}` }}>
                  <td style={{ padding: "6px 10px", fontWeight: 700, color: (C as any)[SEVERITY_COLOR_KEY[w.severity]] || C.text }}>{w.severity}</td>
                  <td style={{ padding: "6px 10px", color: C.muted }}>{w.category}</td>
                  <td style={{ padding: "6px 10px", color: C.text }}><span style={{ fontFamily: "monospace", color: C.gold }}>{w.entityId}</span> {w.entityName}</td>
                  <td style={{ padding: "6px 10px", color: C.text, fontWeight: 700 }}>{w.riskScore}</td>
                  <td style={{ padding: "6px 10px", color: w.confidence === "INFERRED" ? C.amber : C.muted }}>{w.confidence}</td>
                  <td style={{ padding: "6px 10px", color: C.muted, maxWidth: 360 }}>{w.reason}</td>
                  <td style={{ padding: "6px 10px" }}>
                    <select
                      value={riskStatus?.status || ""} disabled={busyRiskKey === w.riskKey}
                      onChange={e => acknowledge(w.riskKey, e.target.value)}
                      style={{ background: C.card, border: `1px solid ${C.border}`, borderRadius: 6, padding: "3px 6px", fontSize: 11, color: riskStatus ? C.text : C.muted2 }}>
                      <option value="">Not acknowledged</option>
                      {RISK_STATUS_OPTIONS.map(s => <option key={s} value={s}>{formatRiskStatusLabel(s)}</option>)}
                    </select>
                  </td>
                  <td style={{ padding: "6px 10px" }}>
                    <NavigateButtons C={C} w={w} projectId={projectId} onNavigateToTimeMachine={onNavigateToTimeMachine}
                      onNavigateToRiskRegister={onNavigateToRiskRegister} onNavigateToFieldPanel={onNavigateToFieldPanel} />
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {filtered.length > 300 && <div style={{ fontSize: 10, color: C.muted2, marginTop: 6 }}>Showing the first 300 of {filtered.length} filtered warnings.</div>}
    </div>
  );
}

function MilestoneTab({ C, data }: { C: ThemeTokens; data: any }) {
  const history = data.milestoneHistory;
  if (!history || !(history.milestones || []).length) {
    return <div style={{ color: C.muted, padding: 12 }}>No imported schedule milestones (isMilestone activities) found in this version range.</div>;
  }
  const warningsById: Record<string, any> = {};
  for (const w of data.warnings || []) {
    if (w.category === "MILESTONE_FORECAST_DETERIORATION") warningsById[w.entityId] = w;
  }
  return (
    <div>
      <SectionTitle C={C}>Milestone Risk</SectionTitle>
      <div style={{ fontSize: 11, color: C.muted, marginBottom: 12 }}>
        {data.importedMilestoneCount} imported schedule milestone(s), {data.userDesignatedMilestoneCount} user-designated, {data.contractualMilestoneCount} explicitly marked Contractual Completion. Contractual status is never inferred from a milestone's name or finish date.
      </div>
      <div style={{ border: `1px solid ${C.border}`, borderRadius: 10, overflow: "hidden", overflowX: "auto" }}>
        <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12 }}>
          <thead><tr style={{ background: C.card2 }}>
            {["Milestone", "Source", "Contractual", "Current Forecast", "Peak Delay", "Current Delay", "Deterioration"].map(h => (
              <th key={h} style={{ textAlign: "left", padding: "7px 10px", fontSize: 10, color: C.muted, textTransform: "uppercase", borderBottom: `1px solid ${C.border}`, whiteSpace: "nowrap" }}>{h}</th>
            ))}
          </tr></thead>
          <tbody>
            {history.milestones.map((m: any) => {
              const w = warningsById[m.activityId];
              const latest = (m.rows || []).filter((r: any) => r.present).slice(-1)[0];
              return (
                <tr key={m.activityId} style={{ borderBottom: `1px solid ${C.border}` }}>
                  <td style={{ padding: "6px 10px", color: C.text }}><span style={{ fontFamily: "monospace", color: C.gold }}>{m.activityId}</span> {m.activityName}</td>
                  <td style={{ padding: "6px 10px", color: C.muted }}>{w?.milestoneSource === "USER_DESIGNATED" ? "User-Designated" : "Imported"}</td>
                  <td style={{ padding: "6px 10px", color: w?.isContractual ? C.gold : C.muted }}>{w?.isContractual ? "Yes" : "—"}</td>
                  <td style={{ padding: "6px 10px", color: C.text }}>{latest?.finish || "Unavailable"}</td>
                  <td style={{ padding: "6px 10px", color: C.muted }}>{m.peakDelayDays != null ? `${m.peakDelayDays}d` : "Unavailable"}</td>
                  <td style={{ padding: "6px 10px", color: C.muted }}>{m.currentDelayDays != null ? `${m.currentDelayDays}d` : "Unavailable"}</td>
                  <td style={{ padding: "6px 10px", fontWeight: 700, color: w ? C.criticalOnly : C.healthy }}>{w ? `${w.historicalComparison.consecutiveDeterioratingUpdates} consecutive updates` : "None detected"}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

const ACTIVITY_RISK_CATEGORIES = ["FLOAT_EROSION", "LOGIC_CHANGE", "CONSTRAINT_RISK", "CALENDAR_ASSIGNMENT_CHANGE", "WBS_PATH_CHANGE", "PROCUREMENT_RISK"];

function ActivityRiskTab({ C, data }: { C: ThemeTokens; data: any }) {
  // Phase 4C item 4 — a per-ACTIVITY view across every category, never
  // a second analysis engine: groups the SAME warnings (plus
  // historical findings) the other tabs already render, by entityId.
  const [showHistorical, setShowHistorical] = useState(false);
  const all = [...(data.warnings || []), ...(showHistorical ? (data.historicalFindings || []) : [])]
    .filter((w: any) => ACTIVITY_RISK_CATEGORIES.includes(w.category) && w.entityType === "ACTIVITY");
  const byActivity: Record<string, any[]> = {};
  for (const w of all) (byActivity[w.entityId] = byActivity[w.entityId] || []).push(w);
  const rows = Object.entries(byActivity).map(([entityId, ws]) => ({
    entityId, entityName: ws[0].entityName, categories: Array.from(new Set(ws.map(w => w.category))),
    maxSeverity: ws.reduce((m, w) => (["LOW", "MEDIUM", "HIGH", "CRITICAL"].indexOf(w.severity) > ["LOW", "MEDIUM", "HIGH", "CRITICAL"].indexOf(m) ? w.severity : m), "LOW"),
    maxScore: Math.max(...ws.map(w => w.riskScore)),
    exposureType: ws[0].exposureType, activityStatus: ws[0].activityStatus,
    warnings: ws,
  })).sort((a, b) => b.maxScore - a.maxScore);

  return (
    <div>
      <SectionTitle C={C}>Activity Risk</SectionTitle>
      <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 11, color: C.muted, marginBottom: 12, cursor: "pointer" }}>
        <input type="checkbox" checked={showHistorical} onChange={e => setShowHistorical(e.target.checked)} />
        Include historical findings (completed activities — never counted as active future risk)
      </label>
      <div style={{ fontSize: 11, color: C.muted, marginBottom: 10 }}>{rows.length} activities with at least one risk signal across all categories.</div>
      <div style={{ border: `1px solid ${C.border}`, borderRadius: 10, overflow: "hidden", overflowX: "auto" }}>
        <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12 }}>
          <thead><tr style={{ background: C.card2 }}>
            {["Activity", "Status", "Exposure", "Categories", "Max Severity", "Max Score"].map(h => (
              <th key={h} style={{ textAlign: "left", padding: "7px 10px", fontSize: 10, color: C.muted, textTransform: "uppercase", borderBottom: `1px solid ${C.border}`, whiteSpace: "nowrap" }}>{h}</th>
            ))}
          </tr></thead>
          <tbody>
            {rows.slice(0, 300).map(r => (
              <tr key={r.entityId} style={{ borderBottom: `1px solid ${C.border}` }}>
                <td style={{ padding: "6px 10px", color: C.text }}><span style={{ fontFamily: "monospace", color: C.gold }}>{r.entityId}</span> {r.entityName}</td>
                <td style={{ padding: "6px 10px", color: C.muted }}>{r.activityStatus || "—"}</td>
                <td style={{ padding: "6px 10px", color: r.exposureType === "HISTORICAL_FINDING" ? C.muted2 : C.text }}>{r.exposureType === "HISTORICAL_FINDING" ? "Historical" : "Active"}</td>
                <td style={{ padding: "6px 10px", color: C.muted }}>{r.categories.join(", ")}</td>
                <td style={{ padding: "6px 10px", fontWeight: 700, color: (C as any)[SEVERITY_COLOR_KEY[r.maxSeverity]] || C.text }}>{r.maxSeverity}</td>
                <td style={{ padding: "6px 10px", color: C.text, fontWeight: 700 }}>{r.maxScore}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {rows.length > 300 && <div style={{ fontSize: 10, color: C.muted2, marginTop: 6 }}>Showing the first 300 of {rows.length} activities.</div>}
    </div>
  );
}

function FloatErosionTab({ C, data }: { C: ThemeTokens; data: any }) {
  const [showHistorical, setShowHistorical] = useState(false);
  const summary = data.floatErosionSummary;
  const warnings: any[] = [...(data.warnings || []).filter((w: any) => w.category === "FLOAT_EROSION"),
    ...(showHistorical ? (data.historicalFindings || []).filter((w: any) => w.category === "FLOAT_EROSION") : [])];

  if (!data.floatErosionAvailable && !summary) {
    return <div style={{ color: C.muted, padding: 12 }}>{data.floatErosionUnavailableReason || "Float erosion unavailable for this version range."}</div>;
  }
  return (
    <div>
      <SectionTitle C={C}>Float Erosion</SectionTitle>
      {summary && (
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(170px,1fr))", gap: 10, marginBottom: 20 }}>
          <KpiTile C={C} label="Activities Tracked" value={String(summary.activitiesTracked)} color={C.text} />
          <KpiTile C={C} label="Newly Critical" value={String(summary.newlyCriticalCount)} color={summary.newlyCriticalCount ? C.criticalOnly : C.healthy} />
          <KpiTile C={C} label="Newly Negative Float" value={String(summary.newlyNegativeFloatCount)} color={summary.newlyNegativeFloatCount ? C.criticalOnly : C.healthy} />
          <KpiTile C={C} label="Persistent Negative Float" value={String(summary.persistentNegativeFloatCount)} color={summary.persistentNegativeFloatCount ? C.criticalOnly : C.healthy} />
          <KpiTile C={C} label="Repeated Erosion Streaks" value={String(summary.repeatedErosionCount)} color={summary.repeatedErosionCount ? C.amber : C.healthy} />
          <KpiTile C={C} label="Active Future Risk" value={String(summary.activeWarningCount)} color={C.text} />
          <KpiTile C={C} label="Historical Findings (Completed)" value={String(summary.historicalFindingCount)} color={C.muted2} />
        </div>
      )}
      <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 11, color: C.muted, marginBottom: 12, cursor: "pointer" }}>
        <input type="checkbox" checked={showHistorical} onChange={e => setShowHistorical(e.target.checked)} />
        Include historical findings (completed activities)
      </label>
      <div style={{ border: `1px solid ${C.border}`, borderRadius: 10, overflow: "hidden", overflowX: "auto" }}>
        <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12 }}>
          <thead><tr style={{ background: C.card2 }}>
            {["Activity", "WBS", "Area", "Previous Float", "Current Float", "Movement", "Severity", "Exposure"].map(h => (
              <th key={h} style={{ textAlign: "left", padding: "7px 10px", fontSize: 10, color: C.muted, textTransform: "uppercase", borderBottom: `1px solid ${C.border}`, whiteSpace: "nowrap" }}>{h}</th>
            ))}
          </tr></thead>
          <tbody>
            {warnings.slice(0, 300).map((w: any) => {
              const steps = w.historicalComparison?.steps || [];
              const last = steps[steps.length - 1];
              return (
                <tr key={w.warningId} style={{ borderBottom: `1px solid ${C.border}` }}>
                  <td style={{ padding: "6px 10px", color: C.text }}><span style={{ fontFamily: "monospace", color: C.gold }}>{w.entityId}</span> {w.entityName}</td>
                  <td style={{ padding: "6px 10px", color: C.muted }}>{w.historicalComparison?.wbs || "—"}</td>
                  <td style={{ padding: "6px 10px", color: C.muted }}>{w.historicalComparison?.area || "—"}</td>
                  <td style={{ padding: "6px 10px", color: C.muted }}>{last?.previousTotalFloat ?? "Unavailable"}</td>
                  <td style={{ padding: "6px 10px", color: C.text, fontWeight: 700 }}>{last?.currentTotalFloat ?? "Unavailable"}</td>
                  <td style={{ padding: "6px 10px", color: (last?.floatMovement ?? 0) < 0 ? C.criticalOnly : C.healthy }}>{last?.floatMovement ?? "—"}</td>
                  <td style={{ padding: "6px 10px", fontWeight: 700, color: (C as any)[SEVERITY_COLOR_KEY[w.severity]] || C.text }}>{w.severity}</td>
                  <td style={{ padding: "6px 10px", color: w.exposureType === "HISTORICAL_FINDING" ? C.muted2 : C.text }}>{w.exposureType === "HISTORICAL_FINDING" ? "Historical" : "Active"}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {warnings.length > 300 && <div style={{ fontSize: 10, color: C.muted2, marginTop: 6 }}>Showing the first 300 of {warnings.length} activities.</div>}
    </div>
  );
}

function LogicRiskTab({ C, data }: { C: ThemeTokens; data: any }) {
  const logic = data.logicAndConstraintRisk;
  if (!logic || !logic.available) {
    return <div style={{ color: C.muted, padding: 12 }}>{logic?.reason || "Logic and constraint risk unavailable for this version range."}</div>;
  }
  const [categoryFilter, setCategoryFilter] = useState("");
  const categories = ["LOGIC_CHANGE", "CONSTRAINT_RISK", "CALENDAR_ASSIGNMENT_CHANGE", "WBS_PATH_CHANGE", "SCHEDULE_QUALITY_DETERIORATION"];
  const warnings = (logic.warnings || []).filter((w: any) => !categoryFilter || w.category === categoryFilter);
  const qualityTrend = logic.qualityTrend;

  return (
    <div>
      <SectionTitle C={C}>Logic and Constraint Risk</SectionTitle>
      {qualityTrend && (
        <div style={{ display: "flex", gap: 16, marginBottom: 16, fontSize: 12, color: C.muted }}>
          <span>Schedule quality score: {qualityTrend.firstScore} → <strong style={{ color: qualityTrend.deteriorated ? C.criticalOnly : C.healthy }}>{qualityTrend.lastScore}</strong></span>
          {qualityTrend.deteriorated && <span style={{ color: C.criticalOnly, fontWeight: 700 }}>⚠ Deteriorated beyond the {qualityTrend.deteriorationThreshold}-point threshold</span>}
        </div>
      )}
      <select value={categoryFilter} onChange={e => setCategoryFilter(e.target.value)} style={{ background: C.card, border: `1px solid ${C.border}`, borderRadius: 7, padding: "6px 10px", fontSize: 12, color: C.text, marginBottom: 12 }}>
        <option value="">All Categories</option>
        {categories.map(c => <option key={c} value={c}>{c.replace(/_/g, " ")}</option>)}
      </select>
      <div style={{ border: `1px solid ${C.border}`, borderRadius: 10, overflow: "hidden", overflowX: "auto" }}>
        <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12 }}>
          <thead><tr style={{ background: C.card2 }}>
            {["Category", "Entity", "Severity", "Score", "Evidence"].map(h => (
              <th key={h} style={{ textAlign: "left", padding: "7px 10px", fontSize: 10, color: C.muted, textTransform: "uppercase", borderBottom: `1px solid ${C.border}`, whiteSpace: "nowrap" }}>{h}</th>
            ))}
          </tr></thead>
          <tbody>
            {warnings.slice(0, 300).map((w: any) => (
              <tr key={w.warningId} style={{ borderBottom: `1px solid ${C.border}` }}>
                <td style={{ padding: "6px 10px", color: C.muted }}>{w.category.replace(/_/g, " ")}</td>
                <td style={{ padding: "6px 10px", color: C.text }}><span style={{ fontFamily: "monospace", color: C.gold }}>{w.entityId}</span> {w.entityName}</td>
                <td style={{ padding: "6px 10px", fontWeight: 700, color: (C as any)[SEVERITY_COLOR_KEY[w.severity]] || C.text }}>{w.severity}</td>
                <td style={{ padding: "6px 10px", color: C.text, fontWeight: 700 }}>{w.riskScore}</td>
                <td style={{ padding: "6px 10px", color: C.muted, maxWidth: 400 }}>{(w.evidence || []).join(" ")}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {warnings.length > 300 && <div style={{ fontSize: 10, color: C.muted2, marginTop: 6 }}>Showing the first 300 of {warnings.length} findings.</div>}
      <div style={{ fontSize: 10, color: C.muted2, fontStyle: "italic", marginTop: 10 }}>
        WBS path changes are OBSERVED, never confirmed individual relocations — many reflect inherited parent-WBS restructuring, not a deliberate reassignment of that specific activity.
      </div>
    </div>
  );
}

function ReliabilityTab({ C, data }: { C: ThemeTokens; data: any }) {
  const rel = data.scheduleReliability || {};
  if (!rel.available) {
    return <div style={{ color: C.muted, padding: 12 }}>{rel.detail || "Insufficient History — at least 2 versions with usable Data Dates are required."}</div>;
  }
  return (
    <div>
      <SectionTitle C={C}>Schedule Reliability</SectionTitle>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(190px,1fr))", gap: 10, marginBottom: 20 }}>
        <KpiTile C={C} label="Start Commitment Reliability" value={rel.startReliabilityPct != null ? `${rel.startReliabilityPct}%` : "Unavailable"} color={rel.startReliabilityPct != null && rel.startReliabilityPct < 70 ? C.criticalOnly : C.healthy}
          sub={`${rel.totalActualStarts ?? "—"} of ${rel.totalPlannedStarts ?? "—"} planned starts met`} />
        <KpiTile C={C} label="Finish Commitment Reliability" value={rel.finishReliabilityPct != null ? `${rel.finishReliabilityPct}%` : "Unavailable"} color={rel.finishReliabilityPct != null && rel.finishReliabilityPct < 70 ? C.criticalOnly : C.healthy}
          sub={`${rel.totalActualFinishes ?? "—"} of ${rel.totalPlannedFinishes ?? "—"} planned finishes met`} />
        <KpiTile C={C} label="Observation Window Steps" value={String(rel.observationWindowStepCount ?? 0)} color={C.text} />
      </div>
      <SectionTitle C={C}>Per-Update Commitment Steps</SectionTitle>
      <div style={{ border: `1px solid ${C.border}`, borderRadius: 10, overflow: "hidden" }}>
        <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12 }}>
          <thead><tr style={{ background: C.card2 }}>
            {["From", "To", "Window (days)", "Planned Starts", "Met", "Planned Finishes", "Met"].map(h => (
              <th key={h} style={{ textAlign: "left", padding: "7px 10px", fontSize: 10, color: C.muted, textTransform: "uppercase", borderBottom: `1px solid ${C.border}` }}>{h}</th>
            ))}
          </tr></thead>
          <tbody>
            {(rel.steps || []).map((s: any, i: number) => (
              <tr key={i} style={{ borderBottom: `1px solid ${C.border}` }}>
                <td style={{ padding: "6px 10px", color: C.muted }}>{s.fromDataDate || "—"}</td>
                <td style={{ padding: "6px 10px", color: C.muted }}>{s.toDataDate || "—"}</td>
                <td style={{ padding: "6px 10px", color: C.muted }}>{s.observationWindowDays ?? "—"}</td>
                <td style={{ padding: "6px 10px", color: C.text }}>{s.reliability?.plannedStarts ?? "—"}</td>
                <td style={{ padding: "6px 10px", color: C.text }}>{s.reliability?.actualStarts ?? "—"}</td>
                <td style={{ padding: "6px 10px", color: C.text }}>{s.reliability?.plannedFinishes ?? "—"}</td>
                <td style={{ padding: "6px 10px", color: C.text }}>{s.reliability?.actualFinishes ?? "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

// Phase 4C item 7 — a classification review mechanism exists, but is
// explicitly NON-PERSISTENT: there is no backend model/endpoint for a
// scheduler-confirmed procurement classification yet, and building one
// (new model + migration + authorized endpoint) is a substantial new
// subsystem out of this item's own "smallest practical" scope. This
// local-only review lets a scheduler mark an INFERRED_FROM_NAME
// classification reviewed for the CURRENT session, clearly labeled as
// such, never silently presented as if it were saved. Persistent
// classification review/override is documented as a future enhancement
// in the Phase 4C delivery report, not implemented here.
type ReviewState = "CONFIRMED" | "NEEDS_RECLASSIFICATION";

function ProcurementTab({ C, data }: { C: ThemeTokens; data: any }) {
  const proc = data.procurementRisk || {};
  const [classificationSourceFilter, setClassificationSourceFilter] = useState("");
  const [sessionReview, setSessionReview] = useState<Record<string, ReviewState>>({});
  if (!proc.available) {
    return <div style={{ color: C.muted, padding: 12 }}>{proc.reason || "No procurement data available for this version range."}</div>;
  }
  const classifications: any[] = proc.classifications || [];
  const filteredClassifications = classificationSourceFilter
    ? classifications.filter(c => c.classificationSource === classificationSourceFilter)
    : classifications;
  return (
    <div>
      <SectionTitle C={C}>Procurement & Delivery Risk</SectionTitle>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(190px,1fr))", gap: 10, marginBottom: 20 }}>
        <KpiTile C={C} label="Classified Activities" value={String(proc.classifiedCount ?? 0)} color={C.text} />
        <KpiTile C={C} label="Verified Classification" value={String(proc.verifiedCount ?? 0)} color={C.healthy} />
        <KpiTile C={C} label="Inferred (Name-Based)" value={String(proc.inferredCount ?? 0)} color={C.amber}
          sub="Not verified source metadata — review before relying on it" />
        <KpiTile C={C} label="Procurement Risk Warnings" value={String((proc.warnings || []).length)} color={(proc.warnings || []).length ? C.criticalOnly : C.healthy} />
        <KpiTile C={C} label="Installation Exposure Links" value={String((proc.installationExposure || []).length)} color={C.text}
          sub="Only real schedule relationships, never invented" />
      </div>

      <SectionTitle C={C}>Classification Review</SectionTitle>
      <div style={{ background: `${C.amber}18`, border: `1px solid ${C.amber}60`, borderRadius: 8, padding: "8px 12px", marginBottom: 10, fontSize: 11, color: C.text }}>
        Review marks below are NOT saved — they reset when you leave this page. Persistent classification review is a planned future enhancement, not yet built.
      </div>
      <div style={{ display: "flex", gap: 10, marginBottom: 10, flexWrap: "wrap" }}>
        <select value={classificationSourceFilter} onChange={e => setClassificationSourceFilter(e.target.value)} style={{ background: C.card, border: `1px solid ${C.border}`, borderRadius: 7, padding: "6px 10px", fontSize: 12, color: C.text }}>
          <option value="">All Classification Sources</option>
          <option value="VERIFIED_METADATA">Verified Metadata</option>
          <option value="INFERRED_FROM_NAME">Inferred From Name</option>
        </select>
        <div style={{ fontSize: 11, color: C.muted, alignSelf: "center" }}>{filteredClassifications.length} of {classifications.length} classified activities</div>
      </div>
      <div style={{ border: `1px solid ${C.border}`, borderRadius: 10, overflow: "hidden", marginBottom: 20, overflowX: "auto" }}>
        <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12 }}>
          <thead><tr style={{ background: C.card2 }}>
            {["Activity", "Phase", "Source", "Session Review"].map(h => (
              <th key={h} style={{ textAlign: "left", padding: "7px 10px", fontSize: 10, color: C.muted, textTransform: "uppercase", borderBottom: `1px solid ${C.border}` }}>{h}</th>
            ))}
          </tr></thead>
          <tbody>
            {filteredClassifications.slice(0, 300).map((c: any) => (
              <tr key={c.activityId} style={{ borderBottom: `1px solid ${C.border}` }}>
                <td style={{ padding: "6px 10px", color: C.text }}><span style={{ fontFamily: "monospace", color: C.gold }}>{c.activityId}</span> {c.activityName}</td>
                <td style={{ padding: "6px 10px", color: C.muted }}>{c.procurementPhase}</td>
                <td style={{ padding: "6px 10px", color: c.classificationSource === "INFERRED_FROM_NAME" ? C.amber : C.healthy }}>
                  {c.classificationSource === "INFERRED_FROM_NAME" ? "Inferred From Name" : "Verified Metadata"}
                </td>
                <td style={{ padding: "6px 10px" }}>
                  {c.classificationSource !== "INFERRED_FROM_NAME" ? <span style={{ color: C.muted2, fontSize: 11 }}>Not applicable (verified)</span> : (
                    <select value={sessionReview[c.activityId] || ""} onChange={e => setSessionReview(prev => ({ ...prev, [c.activityId]: e.target.value as ReviewState }))}
                      style={{ background: C.card, border: `1px solid ${C.border}`, borderRadius: 6, padding: "3px 6px", fontSize: 11, color: sessionReview[c.activityId] ? C.text : C.muted2 }}>
                      <option value="">Not reviewed this session</option>
                      <option value="CONFIRMED">Confirmed by scheduler (this session)</option>
                      <option value="NEEDS_RECLASSIFICATION">Needs reclassification (this session)</option>
                    </select>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <SectionTitle C={C}>Procurement Risk Warnings</SectionTitle>
      {(proc.warnings || []).length === 0 ? <div style={{ color: C.muted, fontSize: 12 }}>No procurement-classified activity shows elevated risk in this range.</div> : (
        <div style={{ border: `1px solid ${C.border}`, borderRadius: 10, overflow: "hidden", marginBottom: 20 }}>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12 }}>
            <thead><tr style={{ background: C.card2 }}>
              {["Severity", "Activity", "Score", "Evidence"].map(h => (
                <th key={h} style={{ textAlign: "left", padding: "7px 10px", fontSize: 10, color: C.muted, textTransform: "uppercase", borderBottom: `1px solid ${C.border}` }}>{h}</th>
              ))}
            </tr></thead>
            <tbody>
              {proc.warnings.map((w: any) => (
                <tr key={w.warningId} style={{ borderBottom: `1px solid ${C.border}` }}>
                  <td style={{ padding: "6px 10px", fontWeight: 700, color: (C as any)[SEVERITY_COLOR_KEY[w.severity]] || C.text }}>{w.severity}</td>
                  <td style={{ padding: "6px 10px", color: C.text }}><span style={{ fontFamily: "monospace", color: C.gold }}>{w.entityId}</span> {w.entityName}</td>
                  <td style={{ padding: "6px 10px", color: C.text, fontWeight: 700 }}>{w.riskScore}</td>
                  <td style={{ padding: "6px 10px", color: C.muted }}>{(w.evidence || []).join(" ")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
