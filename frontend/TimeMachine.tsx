// Project Time Machine (ScheduleIQ 2.0 Phase 2, first increment) — a
// presentation layer only. Every movement/float/criticality/milestone
// figure is computed server-side by update_intelligence.build_update_
// intelligence() via /time-machine/summary/ (reused verbatim from Update
// Analysis's own engine — see scheduler/views.py's project_time_machine_
// summary), and the Activity Explorer reuses the EXISTING /compare/
// endpoint directly. Nothing here recalculates a date, float, or
// criticality value. Controlled by its OWN project/reference/comparison
// selection — Time Machine compares two explicit, user-chosen versions,
// never an auto-resolved current/previous pair.
import { useEffect, useMemo, useRef, useState } from "react";
import { sfetch } from "./projectScope";
import { formatDataDate, versionSelectLabel } from "./dateFormat";
import { useTheme, type ThemeTokens } from "./theme";
import {
  milestoneClassificationLabel, milestoneClassificationTone, formatMovementDays,
  sortMilestonesByMovement, filterMilestones, tagContractualMilestones,
  warningTone, VERIFIED_DRIVER_UNAVAILABLE_NOTE, type MilestoneRow,
  completionMethodLabel, isCompletionMovementAvailable, longestPathCoverageLabel,
  hasAnyVerifiedLongestPathCoverage,
} from "./timeMachineFormat";

const API = "";
const STORAGE_KEY = "scheduleiq.timeMachine.lastSelection";
const ROW_HEIGHT = 32;
const VIEWPORT_HEIGHT = 420;
const BUFFER_ROWS = 8;

// ─── Context: project + reference/comparison version selection ───────────

function readSavedSelection(): { projectId?: string; referenceId?: string; comparisonId?: string } {
  try { return JSON.parse(localStorage.getItem(STORAGE_KEY) || "null") || {}; } catch { return {}; }
}
function writeSavedSelection(projectId: string, referenceId: string, comparisonId: string) {
  try { localStorage.setItem(STORAGE_KEY, JSON.stringify({ projectId, referenceId, comparisonId })); } catch { /* per-viewer convenience only */ }
}

function useTimeMachineContext() {
  const [projects, setProjects] = useState<any[]>([]);
  const [projectId, setProjectIdState] = useState("");
  const [versions, setVersions] = useState<any[]>([]);
  const [referenceId, setReferenceId] = useState("");
  const [comparisonId, setComparisonId] = useState("");
  const restoredProject = useRef(false);

  useEffect(() => {
    fetch(`${API}/api/projects/?withVersions=true`).then(r => r.json()).then(d => {
      const list = d.projects || [];
      setProjects(list);
      if (!restoredProject.current) {
        restoredProject.current = true;
        const saved = readSavedSelection();
        if (saved.projectId && list.some((p: any) => p.id === saved.projectId)) {
          setProjectIdState(saved.projectId);
        }
      }
    }).catch(() => {});
  }, []);

  useEffect(() => {
    if (!projectId) { setVersions([]); setReferenceId(""); setComparisonId(""); return; }
    let cancelled = false;
    sfetch(`${API}/api/projects/${projectId}/versions/`).then(r => r.json()).then(d => {
      if (cancelled) return;
      const vs = d.versions || [];
      setVersions(vs);
      const saved = readSavedSelection();
      const validRef = saved.projectId === projectId && vs.some((v: any) => v.id === saved.referenceId);
      const validComp = saved.projectId === projectId && vs.some((v: any) => v.id === saved.comparisonId);
      // Never silently substitute an unrelated version for an unavailable
      // saved one — on any invalidity, fall back to the SAME documented
      // default (CURRENT vs. PREVIOUS role) a first-time user gets, which
      // the selectors below show plainly, never hidden.
      if (validRef && validComp && saved.referenceId !== saved.comparisonId) {
        setReferenceId(saved.referenceId!); setComparisonId(saved.comparisonId!);
      } else {
        const current = vs.find((v: any) => v.role === "CURRENT");
        const previous = vs.find((v: any) => v.role === "PREVIOUS");
        const fallbackComp = current?.id || vs[0]?.id || "";
        const fallbackRef = previous?.id || vs.find((v: any) => v.id !== fallbackComp)?.id || "";
        setComparisonId(fallbackComp);
        setReferenceId(fallbackRef);
      }
    }).catch(() => { if (!cancelled) setVersions([]); });
    return () => { cancelled = true; };
  }, [projectId]);

  useEffect(() => {
    if (projectId && referenceId && comparisonId) writeSavedSelection(projectId, referenceId, comparisonId);
  }, [projectId, referenceId, comparisonId]);

  const setProjectId = (id: string) => { setProjectIdState(id); setVersions([]); setReferenceId(""); setComparisonId(""); };

  return { projects, projectId, setProjectId, versions, referenceId, setReferenceId, comparisonId, setComparisonId };
}

function useTimeMachineSummary(projectId: string, referenceId: string, comparisonId: string) {
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!projectId || !referenceId || !comparisonId || referenceId === comparisonId) { setData(null); return; }
    setLoading(true); setError(null);
    sfetch(`${API}/api/projects/${projectId}/time-machine/summary/?referenceVersion=${referenceId}&comparisonVersion=${comparisonId}`)
      .then(async r => { const t = await r.text(); if (!r.ok) throw new Error(t); return JSON.parse(t); })
      .then(setData).catch((e: any) => setError(e.message || String(e))).finally(() => setLoading(false));
  }, [projectId, referenceId, comparisonId]);

  return { data, loading, error };
}

// Milestone evolution — reuses the EXISTING /milestones/ endpoint's
// compareVersion support (already resolves per-milestone reference vs.
// comparison finish, movement, criticality, float) — no new backend logic.
function useMilestoneEvolution(projectId: string, referenceId: string, comparisonId: string) {
  const [rows, setRows] = useState<MilestoneRow[] | null>(null);
  const [contractualIds, setContractualIds] = useState<Set<string>>(new Set());
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (!projectId || !referenceId || !comparisonId) { setRows(null); return; }
    setLoading(true);
    Promise.all([
      sfetch(`${API}/api/projects/${projectId}/milestones/?version=${comparisonId}&compareVersion=${referenceId}`)
        .then(r => r.json()).catch(() => ({ milestones: [] })),
      sfetch(`${API}/api/projects/${projectId}/contractual-milestones/`)
        .then(r => r.json()).catch(() => ({ milestones: [] })),
    ]).then(([ms, contractual]) => {
      const ids = new Set<string>((contractual.milestones || contractual.panel?.milestones || []).map((m: any) => m.activityId).filter(Boolean));
      setContractualIds(ids);
      const mapped: MilestoneRow[] = (ms.milestones || []).map((m: any) => ({
        activityId: m.activityId, activityName: m.activityName, wbs: m.wbs,
        classification: m.previousUpdateFinish !== undefined ? classifyFromLegacyRow(m) : (m.classification || "UNCHANGED"),
        previousDate: m.previousUpdateFinish ?? m.previousDate ?? null,
        currentDate: m.currentFinish ?? m.currentDate ?? null,
        movementDays: m.movementSinceLastUpdateDays ?? m.movementDays ?? null,
        previousTotalFloat: m.previousTotalFloat ?? null,
        currentTotalFloat: m.totalFloat ?? m.currentTotalFloat ?? null,
      }));
      setRows(mapped);
    }).finally(() => setLoading(false));
  }, [projectId, referenceId, comparisonId]);

  return { rows: rows ? tagContractualMilestones(rows, contractualIds) : null, loading };
}

// The /milestones/ endpoint's rows don't carry the same `classification`
// enum the Time Machine summary's inline milestoneMovement rows do — this
// derives an equivalent classification from its movementSinceLastUpdateDays
// sign, so one table component can render either source consistently.
function classifyFromLegacyRow(m: any): string {
  const days = m.movementSinceLastUpdateDays;
  if (days == null) return "UNCHANGED";
  if (days > 0) return "SLIPPED";
  if (days < 0) return "IMPROVED";
  return "UNCHANGED";
}

// ─── Activity-level change explorer — reuses POST /compare/ directly ─────

function useActivityCompare(projectId: string, referenceId: string, comparisonId: string, filters: Record<string, string>, page: number) {
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!projectId || !referenceId || !comparisonId) { setData(null); return; }
    setLoading(true); setError(null);
    const body: any = { previousVersionId: referenceId, currentVersionId: comparisonId, page, pageSize: 100, filters: {} };
    for (const [k, v] of Object.entries(filters)) if (v) body.filters[k] = v;
    sfetch(`${API}/api/projects/${projectId}/compare/`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })
      .then(async r => { const t = await r.text(); if (!r.ok) throw new Error(t); return JSON.parse(t); })
      .then(setData).catch((e: any) => setError(e.message || String(e))).finally(() => setLoading(false));
  }, [projectId, referenceId, comparisonId, JSON.stringify(filters), page]);

  return { data, loading, error };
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

function toneColor(tone: string, C: ThemeTokens): string {
  switch (tone) {
    case "delay": return C.criticalOnly;
    case "improve": return C.healthy;
    case "risk": return C.criticalOnly;
    case "added": return C.longestOnly;
    case "removed": return C.muted;
    default: return C.text;
  }
}

export default function TimeMachine() {
  const { tokens: C, mode } = useTheme();
  const ctx = useTimeMachineContext();
  const { data: summary, loading: summaryLoading, error: summaryError } = useTimeMachineSummary(ctx.projectId, ctx.referenceId, ctx.comparisonId);
  const { rows: milestoneRows, loading: milestonesLoading } = useMilestoneEvolution(ctx.projectId, ctx.referenceId, ctx.comparisonId);

  const [milestoneFilter, setMilestoneFilter] = useState<{ search: string; classification: string; contractualOnly: boolean }>({ search: "", classification: "", contractualOnly: false });
  const [activityFilters, setActivityFilters] = useState<Record<string, string>>({});
  const [activityPage, setActivityPage] = useState(1);
  const { data: compareData, loading: compareLoading, error: compareError } = useActivityCompare(ctx.projectId, ctx.referenceId, ctx.comparisonId, activityFilters, activityPage);
  const [selectedChangeActivityId, setSelectedChangeActivityId] = useState<string | null>(null);

  const [scrollTop, setScrollTop] = useState(0);
  const changes: any[] = compareData?.changes || [];
  const startIdx = Math.max(0, Math.floor(scrollTop / ROW_HEIGHT) - BUFFER_ROWS);
  const visibleCount = Math.ceil(VIEWPORT_HEIGHT / ROW_HEIGHT) + BUFFER_ROWS * 2;
  const endIdx = Math.min(changes.length, startIdx + visibleCount);
  const topSpacer = startIdx * ROW_HEIGHT;
  const bottomSpacer = (changes.length - endIdx) * ROW_HEIGHT;

  const filteredMilestones = useMemo(() => {
    if (!milestoneRows) return [];
    return sortMilestonesByMovement(filterMilestones(milestoneRows, milestoneFilter));
  }, [milestoneRows, milestoneFilter]);

  const selectStyle: any = { background: C.card, border: `1px solid ${C.border}`, borderRadius: 7, padding: "7px 12px", fontSize: 13, fontFamily: "inherit", color: C.text, minWidth: 220, colorScheme: mode };
  const selectedActivityChanges = selectedChangeActivityId ? changes.filter((c: any) => c.activityId === selectedChangeActivityId) : [];

  return (
    <div style={{ background: C.bg, margin: -22, padding: 22, minHeight: "calc(100vh - 140px)" }}>
      <div style={{ marginBottom: 16 }}>
        <div style={{ fontSize: 24, fontWeight: 900, color: C.text, letterSpacing: "-0.01em" }}>
          Project <span style={{ color: C.gold }}>Time Machine</span>
        </div>
        <div style={{ fontSize: 12, color: C.muted, marginTop: 2 }}>
          Compare two schedule versions of the same project — what moved, what became critical, and what the evidence shows (and doesn't show).
        </div>
      </div>

      {/* ── Context: project + reference/comparison version selection ── */}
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
              <div style={{ fontSize: 10, color: C.muted, marginBottom: 3, textTransform: "uppercase" }}>Reference Version</div>
              <select value={ctx.referenceId} onChange={e => ctx.setReferenceId(e.target.value)} style={selectStyle}>
                {ctx.versions.map((v: any) => <option key={v.id} value={v.id}>{versionSelectLabel(v)}</option>)}
              </select>
            </div>
            <div>
              <div style={{ fontSize: 10, color: C.muted, marginBottom: 3, textTransform: "uppercase" }}>Comparison Version</div>
              <select value={ctx.comparisonId} onChange={e => ctx.setComparisonId(e.target.value)} style={selectStyle}>
                {ctx.versions.map((v: any) => <option key={v.id} value={v.id}>{versionSelectLabel(v)}</option>)}
              </select>
            </div>
          </>
        )}
      </div>

      {!ctx.projectId && (
        <div style={{ textAlign: "center", color: C.muted, padding: 40, background: C.panel, border: `1px solid ${C.border}`, borderRadius: 10 }}>
          Select a project above to compare two of its schedule versions.
        </div>
      )}
      {ctx.projectId && ctx.referenceId === ctx.comparisonId && ctx.versions.length > 1 && (
        <div style={{ color: C.amber, padding: 12 }}>Reference and Comparison must be different versions.</div>
      )}
      {summaryLoading && <div style={{ color: C.gold, padding: 12 }}>Comparing versions…</div>}
      {summaryError && <div style={{ color: C.criticalOnly, padding: 12 }}>{summaryError}</div>}

      {summary && (
        <>
          {/* ── Version context strip ── */}
          <div style={{ display: "flex", flexWrap: "wrap", gap: 18, background: C.panel, border: `1px solid ${C.border}`, borderRadius: 10, padding: "10px 16px", marginBottom: 14 }}>
            <div><span style={{ fontSize: 10, color: C.muted, textTransform: "uppercase" }}>Reference</span><div style={{ fontSize: 13, fontWeight: 700, color: C.text }}>{summary.reference.versionLabel} <span style={{ color: C.muted2, fontWeight: 400 }}>· Data Date {formatDataDate(summary.reference.dataDate)}</span></div></div>
            <div><span style={{ fontSize: 10, color: C.muted, textTransform: "uppercase" }}>Comparison</span><div style={{ fontSize: 13, fontWeight: 700, color: C.text }}>{summary.comparison.versionLabel} <span style={{ color: C.muted2, fontWeight: 400 }}>· Data Date {formatDataDate(summary.comparison.dataDate)}</span></div></div>
            {summary.periodDays != null && <div><span style={{ fontSize: 10, color: C.muted, textTransform: "uppercase" }}>Period</span><div style={{ fontSize: 13, fontWeight: 700, color: C.text }}>{summary.periodDays}d</div></div>}
          </div>

          {summary.warnings?.length > 0 && (
            <div style={{ marginBottom: 14 }}>
              {summary.warnings.map((w: string, i: number) => (
                <div key={i} style={{ background: `${C.amber}18`, border: `1px solid ${C.amber}60`, borderRadius: 8, padding: "7px 12px", marginBottom: 6, fontSize: 11, color: C.text }}>
                  ⚠ {w}
                </div>
              ))}
            </div>
          )}

          {/* ── Executive comparison summary ── */}
          <div style={{ fontSize: 13, fontWeight: 800, color: C.text, marginBottom: 10 }}>Executive Comparison Summary</div>

          {/* Project Completion Movement gets its own, prominent card —
              never a plain KPI tile — because WHICH measure produced it
              matters as much as the number itself (ScheduleIQ 2.0 Phase 2
              Analytical Integrity Correction). */}
          <div style={{ background: C.card, border: `1px solid ${C.border}`, borderRadius: 10, padding: 14, marginBottom: 14, boxShadow: C.shadow }}>
            <div style={{ fontSize: 10, color: C.muted, textTransform: "uppercase", letterSpacing: "0.04em", marginBottom: 4 }}>Project Completion Movement</div>
            <div style={{ display: "flex", alignItems: "baseline", gap: 10, flexWrap: "wrap" }}>
              <span style={{ fontSize: 22, fontWeight: 800, color: !isCompletionMovementAvailable(summary.projectCompletionMovement.method) ? C.muted2 : summary.projectCompletionMovement.movementDays > 0 ? C.criticalOnly : summary.projectCompletionMovement.movementDays < 0 ? C.healthy : C.text }}>
                {isCompletionMovementAvailable(summary.projectCompletionMovement.method) ? formatMovementDays(summary.projectCompletionMovement.movementDays) : "Unavailable"}
              </span>
              <span style={{ fontSize: 11, fontWeight: 700, color: summary.projectCompletionMovement.method === "CONTRACTUAL_COMPLETION_MILESTONE" ? C.healthy : summary.projectCompletionMovement.method === "LATEST_COMMON_MILESTONE_PROXY" ? C.amber : C.muted2 }}>
                {completionMethodLabel(summary.projectCompletionMovement.method)}
              </span>
            </div>
            <div style={{ fontSize: 11, color: C.muted, marginTop: 4 }}>{summary.projectCompletionMovement.methodologyNote}</div>
          </div>

          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(170px,1fr))", gap: 10, marginBottom: 6 }}>
            <KpiTile C={C} label="Milestones Delayed" value={String(summary.milestonesDelayedCount)} color={summary.milestonesDelayedCount ? C.criticalOnly : C.healthy} />
            <KpiTile C={C} label="Milestones Accelerated" value={String(summary.milestonesAcceleratedCount)} color={C.healthy} />
            <KpiTile C={C} label="Activities Added" value={String(summary.activitiesAdded)} color={C.longestOnly} />
            <KpiTile C={C} label="Activities Removed" value={String(summary.activitiesRemoved)} color={C.muted} />
            <KpiTile C={C} label="Newly Critical" value={String(summary.activitiesNewlyCritical ?? "Unavailable")} color={C.criticalOnly} sub="Total Float ≤ 0" />
            <KpiTile C={C} label="No Longer Critical" value={String(summary.activitiesNoLongerCritical ?? "Unavailable")} color={C.healthy} sub="Total Float ≤ 0" />
            <KpiTile C={C} label="Float Deteriorated" value={String(summary.floatMovement.deterioratedCount)} color={C.criticalOnly} />
            <KpiTile C={C} label="Float Improved" value={String(summary.floatMovement.improvedCount)} color={C.healthy} />
          </div>
          <div style={{ fontSize: 10, color: C.muted2, fontStyle: "italic", marginBottom: 20 }}>
            "Newly/No Longer Critical" use ScheduleIQ's Total Float ≤ 0 convention — Primavera P6 itself can be configured with a different critical-float threshold, so this is explicitly one specific, labeled definition, not the only possible one.
          </div>

          {/* Verified Longest Path — its OWN row, deliberately separate
              from the Total-Float-based criticality tiles above, with its
              own coverage disclosure so a zero never reads as "no
              change" when it actually means "nothing verified". */}
          <div style={{ fontSize: 11, fontWeight: 800, color: C.text, marginBottom: 8, textTransform: "uppercase" }}>Verified Longest Path (P6-provenance, never Total Float)</div>
          {!hasAnyVerifiedLongestPathCoverage(summary.longestPathTransitions.previousCoverage, summary.longestPathTransitions.currentCoverage) && (
            <div style={{ background: `${C.criticalOnly}18`, border: `1.5px solid ${C.criticalOnly}70`, borderRadius: 8, padding: "9px 14px", marginBottom: 10, fontSize: 13, fontWeight: 800, color: C.criticalOnly }}>
              Unavailable — 0% verified coverage
              <span style={{ display: "block", fontSize: 11, fontWeight: 600, color: C.text, marginTop: 3 }}>
                Zero becoming/leaving transitions below do NOT mean nothing changed — neither version has any verified Longest Path data to check.
              </span>
            </div>
          )}
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(170px,1fr))", gap: 10, marginBottom: 10 }}>
            <KpiTile C={C} label="Newly on Longest Path"
              value={hasAnyVerifiedLongestPathCoverage(summary.longestPathTransitions.previousCoverage, summary.longestPathTransitions.currentCoverage) ? String(summary.longestPathTransitions.becameOnLongestPathCount) : "Unavailable"}
              color={C.longestOnly} />
            <KpiTile C={C} label="Left Longest Path"
              value={hasAnyVerifiedLongestPathCoverage(summary.longestPathTransitions.previousCoverage, summary.longestPathTransitions.currentCoverage) ? String(summary.longestPathTransitions.leftLongestPathCount) : "Unavailable"}
              color={C.muted} />
            <KpiTile C={C} label="Unknown/Incomplete Coverage" value={String(summary.longestPathTransitions.unknownCoverageTransitionsCount)} color={summary.longestPathTransitions.unknownCoverageTransitionsCount ? C.amber : C.healthy} />
          </div>
          <div style={{ display: "flex", gap: 14, flexWrap: "wrap", marginBottom: 20, fontSize: 11, color: C.muted }}>
            <span>Reference coverage: {longestPathCoverageLabel(summary.longestPathTransitions.previousCoverage)}</span>
            <span>Comparison coverage: {longestPathCoverageLabel(summary.longestPathTransitions.currentCoverage)}</span>
          </div>

          {/* ── Schedule change explanations: Observed / Potential Contributor / Verified Driver ── */}
          <div style={{ fontSize: 13, fontWeight: 800, color: C.text, marginBottom: 10 }}>Schedule Change Explanations</div>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(260px,1fr))", gap: 12, marginBottom: 20 }}>
            <div style={{ background: C.card, border: `1px solid ${C.border}`, borderRadius: 10, padding: 14 }}>
              <div style={{ fontSize: 11, fontWeight: 800, color: C.text, marginBottom: 6, textTransform: "uppercase" }}>Observed</div>
              <div style={{ fontSize: 12, color: C.muted, lineHeight: 1.5 }}>Verified differences between the two schedule files — every KPI above, plus the full activity-level diff below. Always factual, never inferred.</div>
            </div>
            <div style={{ background: C.card, border: `1px solid ${C.gold}50`, borderRadius: 10, padding: 14 }}>
              <div style={{ fontSize: 11, fontWeight: 800, color: C.gold, marginBottom: 6, textTransform: "uppercase" }}>Potential Contributors</div>
              <div style={{ fontSize: 12, color: C.muted, lineHeight: 1.5, marginBottom: 6 }}>Changes that MAY influence downstream activities — not proven to cause any specific milestone movement.</div>
              <div style={{ fontSize: 11, color: C.text }}>
                {summary.relationshipChanges.addedCount + summary.relationshipChanges.removedCount + summary.relationshipChanges.changedCount} relationship change(s) ·{" "}
                {summary.constraintChangeCount} constraint change(s)
              </div>
            </div>
            <div style={{ background: C.panel, border: `1px solid ${C.border}`, borderRadius: 10, padding: 14 }}>
              <div style={{ fontSize: 11, fontWeight: 800, color: C.muted, marginBottom: 6, textTransform: "uppercase" }}>Verified Drivers</div>
              <div style={{ fontSize: 12, color: C.muted, lineHeight: 1.5 }}>{VERIFIED_DRIVER_UNAVAILABLE_NOTE}</div>
            </div>
          </div>

          {/* ── Milestone evolution ── */}
          <div style={{ fontSize: 13, fontWeight: 800, color: C.text, marginBottom: 10 }}>Milestone Evolution</div>
          <div style={{ display: "flex", gap: 8, marginBottom: 10, flexWrap: "wrap" }}>
            <input value={milestoneFilter.search} onChange={e => setMilestoneFilter(f => ({ ...f, search: e.target.value }))} placeholder="Search milestone ID or name…"
              style={{ background: C.card, border: `1px solid ${C.border}`, borderRadius: 7, padding: "6px 10px", fontSize: 12, fontFamily: "inherit", color: C.text, width: 220 }} />
            <select value={milestoneFilter.classification} onChange={e => setMilestoneFilter(f => ({ ...f, classification: e.target.value }))} style={{ ...selectStyle, minWidth: 160, padding: "6px 10px" }}>
              <option value="">All movements</option>
              <option value="SLIPPED">Delayed</option>
              <option value="IMPROVED">Accelerated</option>
              <option value="NEWLY_ADDED">Newly Added</option>
              <option value="REMOVED">Removed</option>
              <option value="UNCHANGED">Unchanged</option>
            </select>
            <label style={{ display: "flex", alignItems: "center", gap: 5, fontSize: 12, color: C.text }}>
              <input type="checkbox" checked={milestoneFilter.contractualOnly} onChange={e => setMilestoneFilter(f => ({ ...f, contractualOnly: e.target.checked }))} />
              Contractual only
            </label>
          </div>
          {milestonesLoading && <div style={{ color: C.gold, fontSize: 12, marginBottom: 10 }}>Loading milestones…</div>}
          {!milestonesLoading && filteredMilestones.length === 0 && <div style={{ color: C.muted, fontSize: 12, marginBottom: 20 }}>No milestones match the current filters.</div>}
          {filteredMilestones.length > 0 && (
            <div style={{ border: `1px solid ${C.border}`, borderRadius: 10, overflow: "hidden", marginBottom: 20, maxHeight: 420, overflowY: "auto" }}>
              <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12 }}>
                <thead>
                  <tr style={{ background: C.card2, position: "sticky", top: 0 }}>
                    {["ID", "Name", "WBS/Area", "Reference Finish", "Comparison Finish", "Movement", "Float", "Source"].map(h => (
                      <th key={h} style={{ textAlign: "left", padding: "7px 10px", fontSize: 10, color: C.muted, textTransform: "uppercase", borderBottom: `1px solid ${C.border}` }}>{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {filteredMilestones.map(m => {
                    const tone = milestoneClassificationTone(m.classification);
                    return (
                      <tr key={m.activityId} style={{ borderBottom: `1px solid ${C.border}` }}>
                        <td style={{ padding: "6px 10px", fontFamily: "monospace", color: C.gold }}>{m.activityId}</td>
                        <td style={{ padding: "6px 10px", color: C.text }}>
                          {m.activityName}
                          {m.isContractual && <span style={{ marginLeft: 6, fontSize: 9, fontWeight: 700, color: C.gold, background: `${C.gold}18`, borderRadius: 4, padding: "1px 5px" }}>Contractual</span>}
                        </td>
                        <td style={{ padding: "6px 10px", color: C.muted }}>{m.wbs || "—"}</td>
                        <td style={{ padding: "6px 10px", color: C.muted }}>{m.previousDate ? formatDataDate(m.previousDate) : "—"}</td>
                        <td style={{ padding: "6px 10px", color: C.muted }}>{m.currentDate ? formatDataDate(m.currentDate) : "—"}</td>
                        <td style={{ padding: "6px 10px" }}>
                          <span style={{ color: toneColor(tone, C), fontWeight: 700 }}>{formatMovementDays(m.movementDays)}</span>
                          {/* Minimal inline movement indicator — a bar whose length/direction reflects movementDays */}
                          <span style={{ display: "inline-block", width: 40, height: 6, marginLeft: 6, background: C.border, borderRadius: 3, position: "relative", verticalAlign: "middle" }}>
                            <span style={{ position: "absolute", left: "50%", top: 0, bottom: 0, width: Math.min(20, Math.abs(m.movementDays || 0)), background: toneColor(tone, C), borderRadius: 3, transform: (m.movementDays || 0) < 0 ? "translateX(-100%)" : undefined }} />
                          </span>
                        </td>
                        <td style={{ padding: "6px 10px", color: C.muted }}>{m.currentTotalFloat != null ? `${m.currentTotalFloat}d` : "—"}</td>
                        <td style={{ padding: "6px 10px", color: C.muted2 }}>{milestoneClassificationLabel(m.classification)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}

          {/* ── Activity-level change explorer (reuses POST /compare/ directly) ── */}
          <div style={{ fontSize: 13, fontWeight: 800, color: C.text, marginBottom: 10 }}>Activity-Level Change Explorer</div>
          <div style={{ display: "flex", gap: 8, marginBottom: 10, flexWrap: "wrap" }}>
            <input placeholder="WBS…" onChange={e => { setActivityFilters(f => ({ ...f, wbs: e.target.value })); setActivityPage(1); }}
              style={{ background: C.card, border: `1px solid ${C.border}`, borderRadius: 7, padding: "6px 10px", fontSize: 12, fontFamily: "inherit", color: C.text, width: 140 }} />
            <input placeholder="Area…" onChange={e => { setActivityFilters(f => ({ ...f, area: e.target.value })); setActivityPage(1); }}
              style={{ background: C.card, border: `1px solid ${C.border}`, borderRadius: 7, padding: "6px 10px", fontSize: 12, fontFamily: "inherit", color: C.text, width: 140 }} />
            <select onChange={e => { setActivityFilters(f => ({ ...f, changeType: e.target.value })); setActivityPage(1); }} style={{ ...selectStyle, minWidth: 160, padding: "6px 10px" }}>
              <option value="">All change types</option>
              <option value="added">Added</option>
              <option value="removed">Removed</option>
              <option value="changed">Modified</option>
            </select>
            <select onChange={e => { setActivityFilters(f => ({ ...f, severity: e.target.value })); setActivityPage(1); }} style={{ ...selectStyle, minWidth: 140, padding: "6px 10px" }}>
              <option value="">All severities</option>
              <option value="high">High</option>
              <option value="medium">Medium</option>
              <option value="low">Low</option>
            </select>
          </div>
          {compareLoading && <div style={{ color: C.gold, fontSize: 12 }}>Loading activity changes…</div>}
          {compareError && <div style={{ color: C.criticalOnly, fontSize: 12 }}>{compareError}</div>}
          {compareData && (
            <>
              <div style={{ fontSize: 11, color: C.muted, marginBottom: 6 }}>
                {compareData.changesPagination?.totalCount ?? changes.length} change(s) found · page {compareData.changesPagination?.page || 1} of {compareData.changesPagination?.totalPages || 1} · rows are virtualized for large schedules
              </div>
              <div onScroll={e => setScrollTop((e.target as HTMLDivElement).scrollTop)}
                style={{ border: `1px solid ${C.border}`, borderRadius: 10, height: VIEWPORT_HEIGHT, overflowY: "auto", marginBottom: 10 }}>
                <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12 }}>
                  <thead>
                    <tr style={{ background: C.card2, position: "sticky", top: 0, zIndex: 1 }}>
                      {["Activity", "Field", "Previous", "Current", "Delta"].map(h => (
                        <th key={h} style={{ textAlign: "left", padding: "7px 10px", fontSize: 10, color: C.muted, textTransform: "uppercase", borderBottom: `1px solid ${C.border}` }}>{h}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    <tr><td colSpan={5} style={{ height: topSpacer, padding: 0, border: "none" }} /></tr>
                    {changes.slice(startIdx, endIdx).map((c: any, i: number) => (
                      <tr key={`${c.activityId}-${c.fieldKey}-${startIdx + i}`}
                        onClick={() => setSelectedChangeActivityId(c.activityId)}
                        style={{ height: ROW_HEIGHT, cursor: "pointer", background: selectedChangeActivityId === c.activityId ? `${C.gold}14` : "transparent", borderBottom: `1px solid ${C.border}` }}>
                        <td style={{ padding: "0 10px", fontFamily: "monospace", color: C.text }}>{c.activityId} <span style={{ color: C.muted2, fontFamily: "inherit" }}>— {c.activityName}</span></td>
                        <td style={{ padding: "0 10px", color: C.muted }}>{c.field}</td>
                        <td style={{ padding: "0 10px", color: C.muted }}>{String(c.previous ?? "—")}</td>
                        <td style={{ padding: "0 10px", color: C.text }}>{String(c.current ?? "—")}</td>
                        <td style={{ padding: "0 10px", color: c.severity === "high" ? C.criticalOnly : c.severity === "medium" ? C.amber : C.muted }}>{c.deltaDays != null ? formatMovementDays(c.deltaDays) : (c.delta ?? "—")}</td>
                      </tr>
                    ))}
                    <tr><td colSpan={5} style={{ height: bottomSpacer, padding: 0, border: "none" }} /></tr>
                  </tbody>
                </table>
              </div>
              {compareData.changesPagination && compareData.changesPagination.totalPages > 1 && (
                <div style={{ display: "flex", gap: 8, marginBottom: 20 }}>
                  <button disabled={activityPage <= 1} onClick={() => setActivityPage(p => p - 1)}
                    style={{ background: C.card, border: `1px solid ${C.border}`, borderRadius: 6, padding: "5px 12px", cursor: activityPage <= 1 ? "default" : "pointer", color: C.text, fontSize: 12 }}>Previous</button>
                  <button disabled={activityPage >= compareData.changesPagination.totalPages} onClick={() => setActivityPage(p => p + 1)}
                    style={{ background: C.card, border: `1px solid ${C.border}`, borderRadius: 6, padding: "5px 12px", cursor: activityPage >= compareData.changesPagination.totalPages ? "default" : "pointer", color: C.text, fontSize: 12 }}>Next</button>
                </div>
              )}
            </>
          )}

          {/* ── Before/after detail for the selected activity ── */}
          {selectedChangeActivityId && selectedActivityChanges.length > 0 && (
            <div style={{ background: C.panel, border: `1px solid ${C.border}`, borderRadius: 10, padding: 14, marginBottom: 20 }}>
              <div style={{ fontSize: 12, fontWeight: 800, color: C.text, marginBottom: 8 }}>
                {selectedChangeActivityId} — Before / After <span style={{ color: C.muted2, fontWeight: 400 }}>({selectedActivityChanges.length} field(s) changed)</span>
              </div>
              {selectedActivityChanges.map((c: any, i: number) => (
                <div key={i} style={{ display: "flex", gap: 14, fontSize: 12, padding: "4px 0", borderBottom: i < selectedActivityChanges.length - 1 ? `1px solid ${C.border}` : "none" }}>
                  <div style={{ width: 140, color: C.muted, fontWeight: 700 }}>{c.field}</div>
                  <div style={{ flex: 1, color: C.muted }}>{String(c.previous ?? "—")}</div>
                  <div style={{ flex: 1, color: C.text }}>{String(c.current ?? "—")}</div>
                </div>
              ))}
            </div>
          )}
        </>
      )}
    </div>
  );
}
