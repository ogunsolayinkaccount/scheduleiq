// Recovery Scenario Simulator (ScheduleIQ 2.0 Phase 3, first increment).
// A presentation layer only — every CPM/control-run/scenario/comparison
// figure is computed server-side by recovery_engine.py (run_scenario,
// compute_control_run, compare_recovery_scenarios), reused verbatim via
// the EXISTING scheduler.views recovery-scenario endpoints (create/list/
// detail/update/delete already existed before this phase; control-run/
// compare are new this phase). Nothing here recalculates a date, float,
// or recovery-days figure. A functional Recovery Scenario Builder already
// existed as a tab inside RiskIntelligence.tsx ("RecoveryScenariosTab")
// before this phase — this file is a NEW, DEDICATED page (Premium
// Enterprise design, Light/Dark Mode, matching TimeMachine.tsx's own
// conventions, which RiskIntelligence.tsx's legacy hardcoded palette
// does not), calling the SAME backend endpoints that existing tab
// already proved out, rather than duplicating a second CPM engine or a
// second scenario data model.
import { useEffect, useMemo, useState } from "react";
import { sfetch } from "./projectScope";
import { formatDataDate, versionSelectLabel } from "./dateFormat";
import { useTheme, type ThemeTokens } from "./theme";
import { BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, ReferenceLine, Cell } from "recharts";
import { computeGanttDateRange, computeGanttBarGeometry } from "./recoveryGanttFormat";

const API = "";

const ADVISORY_ACTION_TYPES = [
  { value: "increase_crew", label: "Increase Crew Size" },
  { value: "overtime", label: "Overtime" },
  { value: "additional_shifts", label: "Additional Shifts" },
  { value: "parallel_work", label: "Parallel Work" },
  { value: "split_activity", label: "Activity Splitting" },
  { value: "accelerate_engineering", label: "Accelerate Engineering" },
  { value: "accelerate_procurement", label: "Accelerate Procurement" },
  { value: "accelerate_prefab", label: "Accelerate Prefabrication" },
  { value: "productivity_improvement", label: "Productivity Improvement" },
  { value: "other", label: "Other (describe in notes)" },
];

const CONSTRAINT_TYPES = [
  { value: "", label: "No constraint (remove)" },
  { value: "CS_MSOA", label: "Start On or After (supported)" },
  { value: "CS_MEOB", label: "Finish On or Before (supported)" },
  { value: "CS_MSOB", label: "Start On or Before (not yet supported — recorded only)" },
  { value: "CS_MSO", label: "Mandatory Start (not yet supported — recorded only)" },
  { value: "CS_MEOA", label: "Finish On or After (not yet supported — recorded only)" },
  { value: "CS_MEO", label: "Mandatory Finish (not yet supported — recorded only)" },
  { value: "CS_ALAP", label: "As Late As Possible (not yet supported — recorded only)" },
];

// ─── Context: project + ONE source schedule version ───────────────────────

function useRecoveryContext(initialProjectId?: string, initialVersionId?: string) {
  const [projects, setProjects] = useState<any[]>([]);
  const [projectId, setProjectId] = useState(initialProjectId || "");
  const [versions, setVersions] = useState<any[]>([]);
  const [versionId, setVersionId] = useState("");

  useEffect(() => {
    fetch(`${API}/api/projects/?withVersions=true`).then(r => r.json()).then(d => setProjects(d.projects || [])).catch(() => {});
  }, []);

  useEffect(() => {
    if (!projectId) { setVersions([]); setVersionId(""); return; }
    let cancelled = false;
    sfetch(`${API}/api/projects/${projectId}/versions/`).then(r => r.json()).then(d => {
      if (cancelled) return;
      const vs = d.versions || [];
      setVersions(vs);
      // A cross-module navigation (Phase 4C item 6) may request a
      // specific source version — honored only when it genuinely exists
      // on this project; otherwise falls back to the same CURRENT/first
      // default a direct visit gets, never a silent substitution.
      const requested = projectId === initialProjectId && initialVersionId && vs.some((v: any) => v.id === initialVersionId) ? initialVersionId : null;
      const current = vs.find((v: any) => v.role === "CURRENT");
      setVersionId(requested || current?.id || vs[0]?.id || "");
    }).catch(() => { if (!cancelled) setVersions([]); });
    return () => { cancelled = true; };
  }, [projectId]);

  const onSetProjectId = (id: string) => { setProjectId(id); setVersions([]); setVersionId(""); };

  return { projects, projectId, setProjectId: onSetProjectId, versions, versionId, setVersionId };
}

function useControlRun(projectId: string, versionId: string) {
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!projectId || !versionId) { setData(null); return; }
    setLoading(true); setError(null);
    sfetch(`${API}/api/projects/${projectId}/recovery-scenarios/control-run/?scheduleUploadId=${versionId}`)
      .then(async r => { const t = await r.text(); if (!r.ok) throw new Error(t); return JSON.parse(t); })
      .then(setData).catch((e: any) => setError(e.message || String(e))).finally(() => setLoading(false));
  }, [projectId, versionId]);

  return { data, loading, error };
}

function useScenarios(projectId: string) {
  const [scenarios, setScenarios] = useState<any[]>([]);
  const [loading, setLoading] = useState(false);
  const reload = () => {
    if (!projectId) { setScenarios([]); return; }
    setLoading(true);
    sfetch(`${API}/api/projects/${projectId}/recovery-scenarios/`).then(r => r.json()).then(d => setScenarios(d.scenarios || [])).finally(() => setLoading(false));
  };
  useEffect(reload, [projectId]);
  return { scenarios, loading, reload };
}

function useScenarioDetail(projectId: string, scenarioId: string) {
  const [detail, setDetail] = useState<any>(null);
  const [loading, setLoading] = useState(false);
  const reload = () => {
    if (!projectId || !scenarioId) { setDetail(null); return; }
    setLoading(true);
    sfetch(`${API}/api/projects/${projectId}/recovery-scenarios/${scenarioId}/`).then(r => r.json()).then(setDetail).finally(() => setLoading(false));
  };
  useEffect(reload, [projectId, scenarioId]);
  return { detail, loading, reload };
}

// ─── Small presentational helpers ─────────────────────────────────────────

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

// ─── Before-and-after Gantt (Phase 3B item 4) ──────────────────────────────
// Presentation only — every date/criticality value here comes verbatim
// from recovery_engine.py's run_scenario (`ganttComparison`), already
// scoped server-side to activities that were directly targeted, a
// milestone, or genuinely changed (never the full network). This never
// recalculates a date; it only lays out bars at pixel offsets derived
// from dates it was given.
const GANTT_ROW_HEIGHT = 26;
const GANTT_DEFAULT_VISIBLE_ROWS = 25;
const GANTT_TRACK_WIDTH = 640;

function BeforeAfterGanttPanel({ C, rows }: { C: ThemeTokens; rows: any[] }) {
  const [showAll, setShowAll] = useState(false);
  if (!rows || rows.length === 0) {
    return <div style={{ color: C.muted, fontSize: 12, marginBottom: 20 }}>No activities changed enough to visualize — nothing to plot.</div>;
  }

  const visible = showAll ? rows : rows.slice(0, GANTT_DEFAULT_VISIBLE_ROWS);
  const range = computeGanttDateRange(visible, GANTT_TRACK_WIDTH);
  if (!range) {
    return <div style={{ color: C.muted, fontSize: 12, marginBottom: 20 }}>Dates unavailable for these activities — nothing to plot.</div>;
  }

  const barStyle = (startISO: string | null, finishISO: string | null, color: string, isMilestone: boolean, isActual?: boolean): any => {
    const geo = computeGanttBarGeometry(startISO, finishISO, range, isMilestone);
    if (!geo) return { display: "none" };
    // A solid border marks a genuine actual date (historical fact) vs.
    // a plain, borderless bar for a purely calculated one — never
    // inferred from the date itself, only from the engine's own
    // hasActualStart/hasActualFinish flags (recovery_engine.py).
    const border = isActual ? `2px solid ${C.text}` : "none";
    if (isMilestone) {
      return {
        position: "absolute", left: geo.left - 5, top: 3, width: 10, height: 10, background: color,
        transform: "rotate(45deg)", borderRadius: 2, border,
      };
    }
    return { position: "absolute", left: geo.left, top: 3, width: geo.width, height: 10, background: color, borderRadius: 3, border };
  };

  return (
    <div>
      <div style={{ display: "flex", gap: 16, marginBottom: 8, fontSize: 10, color: C.muted, flexWrap: "wrap" }}>
        <span><span style={{ display: "inline-block", width: 10, height: 10, background: C.muted2, borderRadius: 3, marginRight: 4, verticalAlign: "middle" }} />Before (control run)</span>
        <span><span style={{ display: "inline-block", width: 10, height: 10, background: C.gold, borderRadius: 3, marginRight: 4, verticalAlign: "middle" }} />After (scenario) — not critical</span>
        <span><span style={{ display: "inline-block", width: 10, height: 10, background: C.criticalOnly, borderRadius: 3, marginRight: 4, verticalAlign: "middle" }} />After (scenario) — critical</span>
        <span><span style={{ display: "inline-block", width: 10, height: 10, background: C.muted2, border: `2px solid ${C.text}`, borderRadius: 3, marginRight: 4, verticalAlign: "middle" }} />Outlined = genuine actual date, not calculated</span>
        <span>{range.start.toLocaleDateString()} – {range.end.toLocaleDateString()}</span>
      </div>
      <div style={{ border: `1px solid ${C.border}`, borderRadius: 10, overflow: "hidden" }}>
        {visible.map((r: any, i: number) => (
          <div key={r.activityId} style={{ display: "flex", alignItems: "center", background: i % 2 === 0 ? C.card : C.card2, borderBottom: `1px solid ${C.border}` }}>
            <div style={{ width: 220, padding: "4px 10px", fontSize: 11, color: C.text, whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }} title={`${r.activityId} — ${r.activityName}`}>
              <span style={{ fontFamily: "monospace", color: C.gold }}>{r.activityId}</span> {r.activityName}
            </div>
            <div style={{ position: "relative", width: GANTT_TRACK_WIDTH, height: GANTT_ROW_HEIGHT }}>
              <div style={barStyle(r.currentStart, r.currentFinish, C.muted2, r.isMilestone, r.hasActualStart)} />
              <div style={{ ...barStyle(r.scenarioStart, r.scenarioFinish, r.scenarioCritical ? C.criticalOnly : C.gold, r.isMilestone), top: 14 }} />
            </div>
            <div style={{ width: 70, padding: "4px 8px", fontSize: 11, textAlign: "right", color: r.movementDays > 0 ? C.healthy : r.movementDays < 0 ? C.criticalOnly : C.muted, fontWeight: 700 }}>
              {r.movementDays > 0 ? `-${r.movementDays}d` : r.movementDays < 0 ? `+${-r.movementDays}d` : "—"}
            </div>
          </div>
        ))}
      </div>
      {rows.length > GANTT_DEFAULT_VISIBLE_ROWS && (
        <button onClick={() => setShowAll(v => !v)} style={{ background: "none", border: "none", color: C.gold, cursor: "pointer", fontSize: 11, marginTop: 6, padding: 0 }}>
          {showAll ? `Show fewer (${GANTT_DEFAULT_VISIBLE_ROWS} of ${rows.length})` : `Show all ${rows.length} activities`}
        </button>
      )}
    </div>
  );
}

type Tab = "overview" | "builder" | "detail" | "compare";
const TABS: { key: Tab; label: string }[] = [
  { key: "overview", label: "Recovery Overview" },
  { key: "builder", label: "Scenario Builder" },
  { key: "detail", label: "Scenario Detail" },
  { key: "compare", label: "Scenario Comparison" },
];

export default function RecoverySimulator({ initialProjectId, initialVersionId }: { initialProjectId?: string; initialVersionId?: string } = {}) {
  const { tokens: C, mode } = useTheme();
  const ctx = useRecoveryContext(initialProjectId, initialVersionId);
  const [tab, setTab] = useState<Tab>("overview");
  const { data: controlRun, loading: controlRunLoading, error: controlRunError } = useControlRun(ctx.projectId, ctx.versionId);
  const { scenarios, loading: scenariosLoading, reload: reloadScenarios } = useScenarios(ctx.projectId);
  const [selectedScenarioId, setSelectedScenarioId] = useState("");
  const { detail: scenarioDetail, loading: detailLoading, reload: reloadDetail } = useScenarioDetail(ctx.projectId, selectedScenarioId);
  const [compareIds, setCompareIds] = useState<string[]>([]);
  const [compareResult, setCompareResult] = useState<any>(null);
  const [compareLoading, setCompareLoading] = useState(false);
  const [compareError, setCompareError] = useState<string | null>(null);

  const scenariosForVersion = useMemo(() => scenarios.filter((s: any) => s.scheduleUploadId === ctx.versionId), [scenarios, ctx.versionId]);

  const runCompare = () => {
    if (compareIds.length < 1) return;
    setCompareLoading(true); setCompareError(null);
    sfetch(`${API}/api/projects/${ctx.projectId}/recovery-scenarios/compare/?scenarioIds=${compareIds.join(",")}`)
      .then(async r => { const t = await r.text(); if (!r.ok) throw new Error(t); return JSON.parse(t); })
      .then(setCompareResult).catch((e: any) => setCompareError(e.message || String(e))).finally(() => setCompareLoading(false));
  };

  const selectStyle: any = { background: C.card, border: `1px solid ${C.border}`, borderRadius: 7, padding: "7px 12px", fontSize: 13, fontFamily: "inherit", color: C.text, minWidth: 220, colorScheme: mode };

  return (
    <div style={{ background: C.bg, margin: -22, padding: 22, minHeight: "calc(100vh - 140px)" }}>
      <div style={{ marginBottom: 16 }}>
        <div style={{ fontSize: 24, fontWeight: 900, color: C.text, letterSpacing: "-0.01em" }}>
          Recovery Scenario <span style={{ color: C.gold }}>Simulator</span>
        </div>
        <div style={{ fontSize: 12, color: C.muted, marginTop: 2 }}>
          ScheduleIQ Scenario Calculation planning estimates — calculated from the schedule's relationship network, never presented as imported P6 CPM.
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
          <div>
            <div style={{ fontSize: 10, color: C.muted, marginBottom: 3, textTransform: "uppercase" }}>Source Schedule Version</div>
            <select value={ctx.versionId} onChange={e => ctx.setVersionId(e.target.value)} style={selectStyle}>
              {ctx.versions.map((v: any) => <option key={v.id} value={v.id}>{versionSelectLabel(v)}</option>)}
            </select>
          </div>
        )}
      </div>

      {!ctx.projectId && (
        <div style={{ textAlign: "center", color: C.muted, padding: 40, background: C.panel, border: `1px solid ${C.border}`, borderRadius: 10 }}>
          Select a project and source schedule version above to begin.
        </div>
      )}

      {ctx.projectId && ctx.versionId && tab === "overview" && (
        <RecoveryOverviewTab C={C} controlRun={controlRun} loading={controlRunLoading} error={controlRunError} />
      )}

      {ctx.projectId && ctx.versionId && tab === "builder" && (
        <ScenarioBuilderTab C={C} selectStyle={selectStyle} projectId={ctx.projectId} versionId={ctx.versionId}
          scenarios={scenariosForVersion} scenariosLoading={scenariosLoading} reloadScenarios={reloadScenarios}
          selectedScenarioId={selectedScenarioId} setSelectedScenarioId={setSelectedScenarioId}
          onOpenDetail={(id: string) => { setSelectedScenarioId(id); setTab("detail"); }} />
      )}

      {ctx.projectId && tab === "detail" && (
        <ScenarioDetailTab C={C} projectId={ctx.projectId} scenarios={scenariosForVersion} selectedScenarioId={selectedScenarioId} setSelectedScenarioId={setSelectedScenarioId}
          detail={scenarioDetail} loading={detailLoading} reload={reloadDetail} selectStyle={selectStyle} />
      )}

      {ctx.projectId && tab === "compare" && (
        <ScenarioComparisonTab C={C} projectId={ctx.projectId} scenarios={scenariosForVersion} compareIds={compareIds} setCompareIds={setCompareIds}
          runCompare={runCompare} result={compareResult} loading={compareLoading} error={compareError} />
      )}
    </div>
  );
}

// ─── Tab: Recovery Overview (unmodified control run, Phase 3 item 6) ──────

function RecoveryOverviewTab({ C, controlRun, loading, error }: any) {
  if (loading) return <div style={{ color: C.gold, padding: 12 }}>Calculating unmodified control run…</div>;
  if (error) return <div style={{ color: C.criticalOnly, padding: 12 }}>{error}</div>;
  if (!controlRun) return <div style={{ color: C.muted, padding: 12 }}>Select a project and version above to calculate the control run.</div>;

  return (
    <div>
      {!controlRun.reliable && (
        <div style={{ background: `${C.criticalOnly}18`, border: `1.5px solid ${C.criticalOnly}70`, borderRadius: 8, padding: "9px 14px", marginBottom: 14, fontSize: 13, fontWeight: 800, color: C.criticalOnly }}>
          Control run reliability concerns — read quantitative recovery claims with caution.
          {controlRun.reliabilityIssues.map((r: string, i: number) => (
            <div key={i} style={{ display: "block", fontSize: 11, fontWeight: 600, color: C.text, marginTop: 4 }}>⚠ {r}</div>
          ))}
        </div>
      )}

      <SectionTitle C={C}>Imported vs. Recalculated (Control Run)</SectionTitle>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(190px,1fr))", gap: 10, marginBottom: 20 }}>
        <KpiTile C={C} label="Imported Project Finish" value={controlRun.importedProjectFinish || "Unavailable"} color={C.text}
          sub="Latest finish across EVERY activity — not necessarily the contractual milestone below" />
        <KpiTile C={C} label="Contractual Completion (designated milestone)" value={controlRun.contractualCompletionDate || "Unavailable"} color={C.text}
          sub={controlRun.contractualCompletionDate ? undefined : "No Contractual Completion milestone designated for this project"} />
        <KpiTile C={C} label="Recalculated (Control) Finish" value={controlRun.controlProjectFinish || "Unavailable"} color={C.gold} />
        <KpiTile C={C} label="Completion Difference" value={controlRun.projectCompletionDifferenceDays != null ? `${controlRun.projectCompletionDifferenceDays}d` : "Unavailable"}
          color={controlRun.projectCompletionDifferenceDays ? C.amber : C.healthy} sub="recalculated minus imported (latest network finish, not the contractual milestone)" />
        <KpiTile C={C} label="Activities Differing" value={String(controlRun.activityDifferenceCount)} color={controlRun.activityDifferenceCount ? C.amber : C.healthy} />
        <KpiTile C={C} label="Unresolved (Circular) Groups" value={String(controlRun.unresolvedGroups)} color={controlRun.unresolvedGroups ? C.criticalOnly : C.healthy} />
        <KpiTile C={C} label="Dangling Relationships" value={String(controlRun.relationshipIntegrity.danglingCount)} color={controlRun.relationshipIntegrity.danglingCount ? C.amber : C.healthy} />
      </div>

      <div style={{ display: "flex", gap: 14, flexWrap: "wrap", marginBottom: 20, fontSize: 11, color: C.muted }}>
        <span>Calendar coverage: {controlRun.calendarConfidence.activitiesWithCalendar} of {controlRun.calendarConfidence.totalActivities} activities</span>
        {controlRun.calendarRecordCoverage && (
          <span>
            Calendar records: {controlRun.calendarRecordCoverage.effectiveDecodedDefinitionCount} of {controlRun.calendarRecordCoverage.totalCalendars} decoded
            {controlRun.calendarRecordCoverage.runtimeDecodedCount > 0 && ` (${controlRun.calendarRecordCoverage.runtimeDecodedCount} via runtime compatibility decode — stored metadata unchanged)`}
          </span>
        )}
        <span>Constraints applied: {String(Object.values(controlRun.constraintCoverage.applied || {}).reduce((a: any, b: any) => a + b, 0))}</span>
        <span>Constraints recorded but unsupported: {String(Object.values(controlRun.constraintCoverage.unsupported || {}).reduce((a: any, b: any) => a + b, 0))}</span>
        {controlRun.constraintCoverage.secondaryConstraintsPresent > 0 && (
          <span>Secondary constraints present but not evaluated: {controlRun.constraintCoverage.secondaryConstraintsPresent}</span>
        )}
      </div>

      {controlRun.milestoneDifferences.length > 0 && (
        <>
          <SectionTitle C={C}>Milestone Differences (imported vs. recalculated)</SectionTitle>
          <div style={{ border: `1px solid ${C.border}`, borderRadius: 10, overflow: "hidden", marginBottom: 20 }}>
            <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12 }}>
              <thead><tr style={{ background: C.card2 }}>
                {["Activity", "Imported Finish", "Control Finish", "Difference"].map(h => (
                  <th key={h} style={{ textAlign: "left", padding: "7px 10px", fontSize: 10, color: C.muted, textTransform: "uppercase", borderBottom: `1px solid ${C.border}` }}>{h}</th>
                ))}
              </tr></thead>
              <tbody>
                {controlRun.milestoneDifferences.map((m: any) => (
                  <tr key={m.activityId} style={{ borderBottom: `1px solid ${C.border}` }}>
                    <td style={{ padding: "6px 10px", fontFamily: "monospace", color: C.gold }}>{m.activityId} <span style={{ color: C.muted2, fontFamily: "inherit" }}>— {m.activityName}</span></td>
                    <td style={{ padding: "6px 10px", color: C.muted }}>{m.importedFinish || "—"}</td>
                    <td style={{ padding: "6px 10px", color: C.muted }}>{m.controlFinish || "—"}</td>
                    <td style={{ padding: "6px 10px", color: C.text, fontWeight: 700 }}>{m.differenceDays != null ? `${m.differenceDays}d` : "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </div>
  );
}

// ─── Tab: Scenario Builder ─────────────────────────────────────────────────

function emptyAction() {
  return { type: "reduce_duration", activityId: "", newDuration: "", predecessorId: "", successorId: "", newRelType: "FS", relType: "FS", lagDays: "0", newLagDays: "0", delayAmount: "", unit: "CALENDAR_DAYS", newConstraintType: "", newConstraintDate: "" };
}

function ScenarioBuilderTab({ C, selectStyle, projectId, versionId, scenarios, scenariosLoading, reloadScenarios, selectedScenarioId, setSelectedScenarioId, onOpenDetail }: any) {
  const [newName, setNewName] = useState("");
  const [actions, setActions] = useState<any[]>([emptyAction()]);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const updateAction = (i: number, patch: any) => setActions(prev => prev.map((a, idx) => idx === i ? { ...a, ...patch } : a));
  const removeAction = (i: number) => setActions(prev => prev.filter((_, idx) => idx !== i));

  const toPayloadAction = (a: any) => {
    const base: any = { type: a.type };
    if (["reduce_duration"].includes(a.type)) { base.activityId = a.activityId; base.newDuration = parseFloat(a.newDuration) || 0; }
    else if (["remove_lag", "reduce_lag"].includes(a.type)) { base.predecessorId = a.predecessorId; base.successorId = a.successorId; if (a.type === "reduce_lag") base.newLagDays = parseFloat(a.newLagDays) || 0; }
    else if (a.type === "change_relationship_type") { base.predecessorId = a.predecessorId; base.successorId = a.successorId; base.newRelType = a.newRelType; }
    else if (["add_relationship", "remove_relationship"].includes(a.type)) { base.predecessorId = a.predecessorId; base.successorId = a.successorId; if (a.type === "add_relationship") { base.relType = a.relType; base.lagDays = parseFloat(a.lagDays) || 0; } }
    else if (a.type === "inject_delay") { base.activityId = a.activityId; base.delayAmount = parseFloat(a.delayAmount) || 0; base.unit = a.unit; }
    else if (a.type === "change_constraint") { base.activityId = a.activityId; base.newConstraintType = a.newConstraintType; base.newConstraintDate = a.newConstraintType ? a.newConstraintDate : null; }
    else { base.activityId = a.activityId; base.notes = a.notes || ""; }
    return base;
  };

  const createScenario = () => {
    setSaving(true); setError(null);
    sfetch(`${API}/api/projects/${projectId}/recovery-scenarios/`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: newName || undefined, scheduleUploadId: versionId, assumptions: actions.map(toPayloadAction) }),
    }).then(async r => { const t = await r.text(); if (!r.ok) throw new Error(t); return JSON.parse(t); })
      .then(d => { reloadScenarios(); setSelectedScenarioId(d.id); setNewName(""); setActions([emptyAction()]); })
      .catch((e: any) => setError(e.message || String(e))).finally(() => setSaving(false));
  };

  const deleteScenario = (id: string) => {
    sfetch(`${API}/api/projects/${projectId}/recovery-scenarios/${id}/`, { method: "DELETE" }).then(reloadScenarios);
  };

  return (
    <div>
      <SectionTitle C={C}>New Scenario</SectionTitle>
      <input value={newName} onChange={e => setNewName(e.target.value)} placeholder="Scenario name…"
        style={{ background: C.card, border: `1px solid ${C.border}`, borderRadius: 7, padding: "7px 10px", fontSize: 13, fontFamily: "inherit", color: C.text, width: 280, marginBottom: 12, display: "block" }} />

      {actions.map((a, i) => (
        <div key={i} style={{ background: C.card, border: `1px solid ${C.border}`, borderRadius: 10, padding: 12, marginBottom: 8 }}>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
            <select value={a.type} onChange={e => updateAction(i, { type: e.target.value })} style={{ ...selectStyle, minWidth: 200 }}>
              <optgroup label="Calculable">
                <option value="reduce_duration">Reduce Duration</option>
                <option value="remove_lag">Remove Lag</option>
                <option value="reduce_lag">Reduce Lag</option>
                <option value="change_relationship_type">Change Relationship Type</option>
                <option value="add_relationship">Add Relationship</option>
                <option value="remove_relationship">Remove Relationship</option>
                <option value="inject_delay">Inject Delay</option>
                <option value="change_constraint">Change Constraint</option>
              </optgroup>
              <optgroup label="Advisory (never auto-converted to days)">
                {ADVISORY_ACTION_TYPES.map(t => <option key={t.value} value={t.value}>{t.label}</option>)}
              </optgroup>
            </select>

            {["reduce_duration", "inject_delay", "change_constraint"].includes(a.type) && (
              <input value={a.activityId} onChange={e => updateAction(i, { activityId: e.target.value })} placeholder="Activity ID"
                style={{ background: C.bg, border: `1px solid ${C.border}`, borderRadius: 6, padding: "6px 10px", fontSize: 12, width: 140 }} />
            )}
            {a.type === "reduce_duration" && (
              <input value={a.newDuration} onChange={e => updateAction(i, { newDuration: e.target.value })} placeholder="New duration (days)" type="number"
                style={{ background: C.bg, border: `1px solid ${C.border}`, borderRadius: 6, padding: "6px 10px", fontSize: 12, width: 160 }} />
            )}
            {["remove_lag", "reduce_lag", "change_relationship_type", "add_relationship", "remove_relationship"].includes(a.type) && (
              <>
                <input value={a.predecessorId} onChange={e => updateAction(i, { predecessorId: e.target.value })} placeholder="Predecessor ID"
                  style={{ background: C.bg, border: `1px solid ${C.border}`, borderRadius: 6, padding: "6px 10px", fontSize: 12, width: 140 }} />
                <input value={a.successorId} onChange={e => updateAction(i, { successorId: e.target.value })} placeholder="Successor ID"
                  style={{ background: C.bg, border: `1px solid ${C.border}`, borderRadius: 6, padding: "6px 10px", fontSize: 12, width: 140 }} />
              </>
            )}
            {a.type === "reduce_lag" && (
              <input value={a.newLagDays} onChange={e => updateAction(i, { newLagDays: e.target.value })} placeholder="New lag (days)" type="number"
                style={{ background: C.bg, border: `1px solid ${C.border}`, borderRadius: 6, padding: "6px 10px", fontSize: 12, width: 140 }} />
            )}
            {(a.type === "change_relationship_type" || a.type === "add_relationship") && (
              <select value={a.type === "change_relationship_type" ? a.newRelType : a.relType} onChange={e => updateAction(i, a.type === "change_relationship_type" ? { newRelType: e.target.value } : { relType: e.target.value })} style={{ ...selectStyle, minWidth: 90 }}>
                {["FS", "SS", "FF", "SF"].map(rt => <option key={rt} value={rt}>{rt}</option>)}
              </select>
            )}
            {a.type === "add_relationship" && (
              <input value={a.lagDays} onChange={e => updateAction(i, { lagDays: e.target.value })} placeholder="Lag (days)" type="number"
                style={{ background: C.bg, border: `1px solid ${C.border}`, borderRadius: 6, padding: "6px 10px", fontSize: 12, width: 120 }} />
            )}
            {a.type === "inject_delay" && (
              <>
                <input value={a.delayAmount} onChange={e => updateAction(i, { delayAmount: e.target.value })} placeholder="Delay amount" type="number"
                  style={{ background: C.bg, border: `1px solid ${C.border}`, borderRadius: 6, padding: "6px 10px", fontSize: 12, width: 120 }} />
                <select value={a.unit} onChange={e => updateAction(i, { unit: e.target.value })} style={{ ...selectStyle, minWidth: 150 }}>
                  <option value="CALENDAR_DAYS">Calendar Days</option>
                  <option value="WORKING_DAYS">Working Days</option>
                  <option value="WORKING_HOURS">Working Hours</option>
                </select>
              </>
            )}
            {a.type === "change_constraint" && (
              <>
                <select value={a.newConstraintType} onChange={e => updateAction(i, { newConstraintType: e.target.value })} style={{ ...selectStyle, minWidth: 260 }}>
                  {CONSTRAINT_TYPES.map(ct => <option key={ct.value} value={ct.value}>{ct.label}</option>)}
                </select>
                {a.newConstraintType && (
                  <input value={a.newConstraintDate} onChange={e => updateAction(i, { newConstraintDate: e.target.value })} type="date"
                    style={{ background: C.bg, border: `1px solid ${C.border}`, borderRadius: 6, padding: "6px 10px", fontSize: 12 }} />
                )}
              </>
            )}
            {ADVISORY_ACTION_TYPES.some(t => t.value === a.type) && (
              <>
                <input value={a.activityId} onChange={e => updateAction(i, { activityId: e.target.value })} placeholder="Activity ID"
                  style={{ background: C.bg, border: `1px solid ${C.border}`, borderRadius: 6, padding: "6px 10px", fontSize: 12, width: 140 }} />
                <input value={a.notes} onChange={e => updateAction(i, { notes: e.target.value })} placeholder="Notes / quantity / productivity assumption…"
                  style={{ background: C.bg, border: `1px solid ${C.border}`, borderRadius: 6, padding: "6px 10px", fontSize: 12, width: 260 }} />
              </>
            )}
            <button onClick={() => removeAction(i)} style={{ background: "none", border: "none", color: C.criticalOnly, cursor: "pointer", fontSize: 16, marginLeft: "auto" }}>×</button>
          </div>
          {ADVISORY_ACTION_TYPES.some(t => t.value === a.type) && (
            <div style={{ fontSize: 10, color: C.muted2, marginTop: 6 }}>Advisory — never auto-converted into a duration reduction. Recorded with your notes, excluded from the calculated recovery-days figure.</div>
          )}
        </div>
      ))}
      <div style={{ display: "flex", gap: 8, marginBottom: 16 }}>
        <button onClick={() => setActions(prev => [...prev, emptyAction()])} style={{ background: C.card, border: `1px solid ${C.border}`, borderRadius: 6, padding: "6px 14px", cursor: "pointer", color: C.text, fontSize: 12 }}>+ Add Action</button>
        <button onClick={createScenario} disabled={saving} style={{ background: C.gold, border: "none", borderRadius: 6, padding: "6px 14px", cursor: "pointer", color: "#1c1410", fontWeight: 700, fontSize: 12 }}>
          {saving ? "Calculating…" : "Create & Calculate Scenario"}
        </button>
      </div>
      {error && <div style={{ color: C.criticalOnly, fontSize: 12, marginBottom: 16 }}>{error}</div>}

      <SectionTitle C={C}>Scenarios for This Version</SectionTitle>
      {scenariosLoading && <div style={{ color: C.gold, fontSize: 12 }}>Loading…</div>}
      {!scenariosLoading && scenarios.length === 0 && <div style={{ color: C.muted, fontSize: 12 }}>No scenarios yet for this version.</div>}
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(260px,1fr))", gap: 10 }}>
        {scenarios.map((s: any) => (
          <div key={s.id} style={{ background: C.card, border: `1px solid ${s.id === selectedScenarioId ? C.gold : C.border}`, borderRadius: 10, padding: 12 }}>
            <div style={{ fontWeight: 800, color: C.text, fontSize: 13, marginBottom: 4 }}>{s.name}</div>
            <div style={{ fontSize: 11, color: C.muted, marginBottom: 6 }}>{s.status} · {s.actionCount} action(s) · recovery {s.recoveryDays != null ? `${s.recoveryDays}d` : "—"}</div>
            <div style={{ display: "flex", gap: 6 }}>
              <button onClick={() => onOpenDetail(s.id)} style={{ background: C.bg, border: `1px solid ${C.border}`, borderRadius: 6, padding: "4px 10px", cursor: "pointer", color: C.text, fontSize: 11 }}>Open</button>
              <button onClick={() => deleteScenario(s.id)} style={{ background: "none", border: "none", color: C.criticalOnly, cursor: "pointer", fontSize: 11 }}>Delete</button>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

// ─── Tab: Scenario Detail (Milestone Impact / Criticality & Float Impact /
// Affected Activities / Risks & Side Effects) ──────────────────────────────

function ScenarioDetailTab({ C, projectId, scenarios, selectedScenarioId, setSelectedScenarioId, detail, loading, selectStyle }: any) {
  return (
    <div>
      <div style={{ marginBottom: 16, display: "flex", gap: 14, alignItems: "flex-end" }}>
        <div>
          <div style={{ fontSize: 10, color: C.muted, marginBottom: 3, textTransform: "uppercase" }}>Scenario</div>
          <select value={selectedScenarioId} onChange={e => setSelectedScenarioId(e.target.value)} style={selectStyle}>
            <option value="">Select a scenario…</option>
            {scenarios.map((s: any) => <option key={s.id} value={s.id}>{s.name}</option>)}
          </select>
        </div>
        {selectedScenarioId && detail?.result?.available !== false && (
          <a href={`${API}/api/projects/${projectId}/recovery-scenarios/${selectedScenarioId}/export/`}
            style={{ background: C.card, border: `1px solid ${C.border}`, borderRadius: 7, padding: "7px 14px", fontSize: 12, fontWeight: 700, color: C.text, textDecoration: "none" }}>
            Download Excel Report
          </a>
        )}
      </div>

      {loading && <div style={{ color: C.gold, padding: 12 }}>Loading…</div>}
      {!selectedScenarioId && <div style={{ color: C.muted, padding: 12 }}>Select a scenario above.</div>}
      {detail && detail.result && !detail.result.available && (
        <div style={{ background: `${C.criticalOnly}18`, border: `1.5px solid ${C.criticalOnly}70`, borderRadius: 8, padding: "9px 14px", fontSize: 13, fontWeight: 800, color: C.criticalOnly }}>
          Calculation blocked — {detail.result.reason}
        </div>
      )}
      {detail && detail.result && detail.result.available !== false && (
        <>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(190px,1fr))", gap: 10, marginBottom: 20 }}>
            <KpiTile C={C} label="Control Forecast Finish" value={detail.result.currentForecastFinish || "—"} color={C.text} />
            <KpiTile C={C} label="Scenario Forecast Finish" value={detail.result.scenarioForecastFinish || "—"} color={C.gold} />
            <KpiTile C={C} label="Recovery vs. Control" value={detail.result.recoveryDays != null ? `${detail.result.recoveryDays}d` : "—"} color={detail.result.recoveryDays > 0 ? C.healthy : C.criticalOnly} />
            <KpiTile C={C} label="Affected Activities" value={String((detail.result.affectedActivityIds || []).length)} color={C.text} />
          </div>

          {(detail.result.warnings || []).length > 0 && (
            <div style={{ marginBottom: 16 }}>
              {detail.result.warnings.map((w: string, i: number) => (
                <div key={i} style={{ background: `${C.amber}18`, border: `1px solid ${C.amber}60`, borderRadius: 8, padding: "7px 12px", marginBottom: 6, fontSize: 11, color: C.text }}>⚠ {w}</div>
              ))}
            </div>
          )}

          <SectionTitle C={C}>Before-and-After Gantt</SectionTitle>
          <div style={{ marginBottom: 20 }}>
            <BeforeAfterGanttPanel C={C} rows={detail.result.ganttComparison || []} />
          </div>

          <SectionTitle C={C}>Milestone Impact</SectionTitle>
          {(detail.result.milestoneImpact || []).length === 0 ? <div style={{ color: C.muted, fontSize: 12, marginBottom: 20 }}>No milestones affected.</div> : (
            <div style={{ border: `1px solid ${C.border}`, borderRadius: 10, overflow: "hidden", marginBottom: 20 }}>
              <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12 }}>
                <thead><tr style={{ background: C.card2 }}>
                  {["Milestone", "Current Finish", "Scenario Finish", "Movement", "Baseline Variance Recovered"].map(h => (
                    <th key={h} style={{ textAlign: "left", padding: "7px 10px", fontSize: 10, color: C.muted, textTransform: "uppercase", borderBottom: `1px solid ${C.border}` }}>{h}</th>
                  ))}
                </tr></thead>
                <tbody>
                  {detail.result.milestoneImpact.map((m: any) => (
                    <tr key={m.activityId} style={{ borderBottom: `1px solid ${C.border}` }}>
                      <td style={{ padding: "6px 10px", fontFamily: "monospace", color: C.gold }}>{m.activityId} <span style={{ color: C.muted2, fontFamily: "inherit" }}>— {m.activityName}</span></td>
                      <td style={{ padding: "6px 10px", color: C.muted }}>{m.currentForecastFinish || "—"}</td>
                      <td style={{ padding: "6px 10px", color: C.muted }}>{m.scenarioForecastFinish || "—"}</td>
                      <td style={{ padding: "6px 10px", color: C.text, fontWeight: 700 }}>{m.movementDays != null ? `${m.movementDays}d` : "—"}</td>
                      <td style={{ padding: "6px 10px", color: C.muted }}>{m.varianceRecoveredDays != null ? `${m.varianceRecoveredDays}d` : "Unavailable"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <SectionTitle C={C}>Criticality & Float Impact / Risks and Side Effects</SectionTitle>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(170px,1fr))", gap: 10, marginBottom: 20 }}>
            <KpiTile C={C} label="Newly Critical" value={String(detail.result.sideEffects?.newlyCriticalCount ?? 0)} color={detail.result.sideEffects?.newlyCriticalCount ? C.criticalOnly : C.healthy} />
            <KpiTile C={C} label="No Longer Critical" value={String(detail.result.sideEffects?.leftCriticalPathCount ?? 0)} color={C.healthy} />
            <KpiTile C={C} label="Newly Negative Float" value={String(detail.result.sideEffects?.newlyNegativeFloatCount ?? 0)} color={detail.result.sideEffects?.newlyNegativeFloatCount ? C.criticalOnly : C.healthy} />
            <KpiTile C={C} label="Worsened Activities" value={String(detail.result.sideEffects?.worsenedCount ?? 0)} color={detail.result.sideEffects?.worsenedCount ? C.amber : C.healthy} />
            <KpiTile C={C} label="Improved Activities" value={String(detail.result.sideEffects?.improvedCount ?? 0)} color={C.healthy} />
          </div>
          {(detail.result.sideEffects?.worsenedCount ?? 0) > 0 && (detail.result.sideEffects?.improvedCount ?? 0) > 0 && (
            <div style={{ background: `${C.amber}18`, border: `1px solid ${C.amber}60`, borderRadius: 8, padding: "9px 14px", marginBottom: 20, fontSize: 12, color: C.text }}>
              ⚠ This scenario improves some activities while worsening others — both outcomes are disclosed above; review before accepting.
            </div>
          )}

          <SectionTitle C={C}>Affected Activities</SectionTitle>
          <div style={{ fontSize: 12, color: C.muted, marginBottom: 20 }}>
            {(detail.result.affectedActivityIds || []).length === 0 ? "No activities were directly targeted by this scenario's actions." :
              (detail.result.affectedActivityIds || []).join(", ")}
          </div>

          <div style={{ fontSize: 10, color: C.muted2, fontStyle: "italic" }}>{detail.result.disclaimer}</div>
        </>
      )}
    </div>
  );
}

// ─── Tab: Scenario Comparison ───────────────────────────────────────────────

// ─── Scenario comparison chart (Phase 3B item "scenario comparison
// charts") — a visual complement to the existing comparison table, not a
// replacement: every value plotted is read verbatim from the SAME
// compare_recovery_scenarios row the table already renders. ───────────
function ScenarioComparisonChart({ C, rows, bestScenarioId }: { C: ThemeTokens; rows: any[]; bestScenarioId?: string }) {
  const chartData = (rows || [])
    .filter((r: any) => r.recoveryDaysAgainstControl != null)
    .map((r: any) => ({
      scenarioId: r.scenarioId,
      label: r.scenarioName,
      recoveryDays: r.recoveryDaysAgainstControl,
      isBest: r.scenarioId === bestScenarioId,
    }));
  if (chartData.length === 0) return null;
  const height = Math.max(120, chartData.length * 36 + 40);
  return (
    <div style={{ marginBottom: 20 }}>
      <SectionTitle C={C}>Recovery vs. Control — Scenario Comparison</SectionTitle>
      <ResponsiveContainer width="100%" height={height}>
        <BarChart data={chartData} layout="vertical" margin={{ left: 10, right: 30 }}>
          <CartesianGrid strokeDasharray="3 3" stroke={C.border} />
          <XAxis type="number" tick={{ fill: C.muted, fontSize: 10 }} label={{ value: "Recovery days (vs. control)", position: "insideBottom", offset: -5, fill: C.muted, fontSize: 10 }} />
          <YAxis type="category" dataKey="label" width={160} tick={{ fill: C.text, fontSize: 11 }} />
          <ReferenceLine x={0} stroke={C.muted2} />
          <Tooltip content={({ active, payload }: any) => {
            if (!active || !payload?.length) return null;
            const d = payload[0].payload;
            return (
              <div style={{ background: C.card, border: `1px solid ${C.border}`, borderRadius: 8, padding: "8px 12px", fontSize: 11 }}>
                <div style={{ fontWeight: 700, marginBottom: 4 }}>{d.label}{d.isBest && <span style={{ marginLeft: 6, color: C.gold }} title="Most modeled recovery — not a definitive recommendation">★ MOST RECOVERY</span>}</div>
                <div>Recovery vs. control: <strong>{d.recoveryDays}d</strong></div>
              </div>
            );
          }} />
          <Bar dataKey="recoveryDays" radius={[0, 4, 4, 0]}>
            {chartData.map((d: any) => (
              <Cell key={d.scenarioId} fill={d.recoveryDays < 0 ? C.criticalOnly : d.isBest ? C.gold : C.healthy} />
            ))}
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

function ScenarioComparisonTab({ C, projectId, scenarios, compareIds, setCompareIds, runCompare, result, loading, error }: any) {
  const toggle = (id: string) => setCompareIds((prev: string[]) => prev.includes(id) ? prev.filter(x => x !== id) : [...prev, id]);

  return (
    <div>
      <SectionTitle C={C}>Select Scenarios to Compare</SectionTitle>
      <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 14 }}>
        {scenarios.map((s: any) => (
          <label key={s.id} style={{ display: "flex", alignItems: "center", gap: 5, background: C.card, border: `1px solid ${C.border}`, borderRadius: 20, padding: "5px 12px", fontSize: 12, cursor: "pointer" }}>
            <input type="checkbox" checked={compareIds.includes(s.id)} onChange={() => toggle(s.id)} />
            {s.name}
          </label>
        ))}
      </div>
      <div style={{ display: "flex", gap: 8, marginBottom: 20, alignItems: "center" }}>
        <button onClick={runCompare} disabled={compareIds.length < 1} style={{ background: C.gold, border: "none", borderRadius: 6, padding: "7px 16px", cursor: "pointer", color: "#1c1410", fontWeight: 700, fontSize: 12 }}>
          Compare {compareIds.length || ""} Scenario(s)
        </button>
        {result && result.available && (
          <a href={`${API}/api/projects/${projectId}/recovery-scenarios/compare/export/?scenarioIds=${compareIds.join(",")}`}
            style={{ background: C.card, border: `1px solid ${C.border}`, borderRadius: 7, padding: "7px 14px", fontSize: 12, fontWeight: 700, color: C.text, textDecoration: "none" }}>
            Download Excel Report
          </a>
        )}
      </div>

      {loading && <div style={{ color: C.gold, padding: 12 }}>Comparing…</div>}
      {error && <div style={{ color: C.criticalOnly, padding: 12 }}>{error}</div>}
      {result && !result.available && <div style={{ color: C.amber, padding: 12 }}>{result.reason}</div>}
      {result && result.available && result.recommendationsSuppressed && (
        <div style={{ background: `${C.criticalOnly}18`, border: `1.5px solid ${C.criticalOnly}70`, borderRadius: 8, padding: "9px 14px", marginBottom: 14, fontSize: 12, fontWeight: 700, color: C.criticalOnly }}>
          No recommendation available — {result.recommendationCaveat}
        </div>
      )}
      {result && result.available && !result.recommendationsSuppressed && result.recommendationCaveat && (
        <div style={{ background: `${C.amber}18`, border: `1px solid ${C.amber}60`, borderRadius: 8, padding: "9px 14px", marginBottom: 14, fontSize: 12, color: C.text }}>
          ⚠ {result.recommendationCaveat}
        </div>
      )}
      {result && result.available && <ScenarioComparisonChart C={C} rows={result.rows} bestScenarioId={result.bestScenarioId} />}
      {result && result.available && (
        <div style={{ border: `1px solid ${C.border}`, borderRadius: 10, overflow: "hidden", overflowX: "auto" }}>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12 }}>
            <thead><tr style={{ background: C.card2 }}>
              {["Scenario", "Imported Forecast", "Control Forecast", "Scenario Forecast", "Contractual Completion", "Recovery vs. Control", "Remaining Contractual Delay", "Newly Critical", "Affected Activities"].map(h => (
                <th key={h} style={{ textAlign: "left", padding: "7px 10px", fontSize: 10, color: C.muted, textTransform: "uppercase", borderBottom: `1px solid ${C.border}`, whiteSpace: "nowrap" }}>{h}</th>
              ))}
            </tr></thead>
            <tbody>
              {result.rows.map((r: any) => (
                <tr key={r.scenarioId} style={{ borderBottom: `1px solid ${C.border}`, background: r.scenarioId === result.bestScenarioId ? `${C.gold}14` : "transparent" }}>
                  <td style={{ padding: "6px 10px", fontWeight: 700, color: C.text, whiteSpace: "nowrap" }}>{r.scenarioName}{r.scenarioId === result.bestScenarioId && <span style={{ marginLeft: 6, fontSize: 9, color: C.gold }} title="Most modeled recovery — not a definitive recommendation">★ MOST RECOVERY</span>}</td>
                  <td style={{ padding: "6px 10px", color: C.muted }}>{r.importedForecastFinish || "—"}</td>
                  <td style={{ padding: "6px 10px", color: C.muted }}>{r.controlForecastFinish || "—"}</td>
                  <td style={{ padding: "6px 10px", color: C.text }}>{r.scenarioForecastFinish || "—"}</td>
                  <td style={{ padding: "6px 10px", color: C.muted }}>{r.contractualCompletionDate || "Unavailable"}</td>
                  <td style={{ padding: "6px 10px", color: C.healthy, fontWeight: 700 }}>{r.recoveryDaysAgainstControl != null ? `${r.recoveryDaysAgainstControl}d` : "—"}</td>
                  <td style={{ padding: "6px 10px", color: r.remainingContractualDelayDays > 0 ? C.criticalOnly : C.healthy }}>{r.remainingContractualDelayDays != null ? `${r.remainingContractualDelayDays}d` : "Unavailable"}</td>
                  <td style={{ padding: "6px 10px", color: r.newlyCriticalCount ? C.criticalOnly : C.muted }}>{r.newlyCriticalCount ?? 0}</td>
                  <td style={{ padding: "6px 10px", color: C.muted }}>{r.affectedActivityCount}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {result && result.available && <div style={{ fontSize: 10, color: C.muted2, fontStyle: "italic", marginTop: 10 }}>{result.disclaimer}</div>}
    </div>
  );
}
