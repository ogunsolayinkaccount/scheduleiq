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
import { LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip, Legend, ResponsiveContainer } from "recharts";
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
import {
  versionPointLabel, buildTrendChartRows, hasAnyVerifiedLongestPathCoverageInTrend,
  formatSignedCount, stepRangeLabel, isLongestPathStepMeaningful,
  milestoneCategoryLabel, milestoneFinishLabel, milestoneMovementLabel, milestoneStatCards,
  activityPresenceLabel, longestPathStatusLabel, totalFloatCriticalityLabel, activityLifecycleNote,
  formatSearchResultLabel,
  type VersionTrendResult, type MilestoneHistoryEntry, type ActivityHistoryResult, type ActivitySearchResult,
} from "./timeMachineHistoryFormat";
import {
  relationshipPairLabel, formatLagDays, relationshipChangeCounts, hasAnyRelationshipChanges,
  calendarAssignmentLabel, calendarFieldChangeLabel, workweekComparisonStatusLabel,
  wbsChangeCounts, hasAnyWbsChanges, wbsRenameLabel,
  type RelationshipChangesResult, type WbsChangesResult,
} from "./scheduleLogicIntelligenceFormat";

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

function useTimeMachineContext(initialProjectId?: string) {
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
        // A cross-module navigation (Phase 4C item 6) takes priority over
        // the last-remembered selection — but only when the requested
        // project genuinely exists; otherwise falls back to the same
        // saved-selection behavior a direct visit already gets.
        if (initialProjectId && list.some((p: any) => p.id === initialProjectId)) {
          setProjectIdState(initialProjectId);
          return;
        }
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

// ─── Multi-version historical analysis (ScheduleIQ 2.0 Phase 2C) ─────────
// Version Trend / Milestone History / Activity History reuse the SAME
// versions the project/version selector above already loaded. Unlike the
// Two-Version Comparison tab's single reference/comparison pair, these
// tabs operate over an inclusive START..END range of the project's own
// chronological version list (oldest-first on the wire — see
// scheduler/views.py's _resolve_version_range, which always re-derives
// order server-side rather than trusting this selection).

function useVersionRange(versions: any[]) {
  const [startVersionId, setStartVersionId] = useState("");
  const [endVersionId, setEndVersionId] = useState("");

  useEffect(() => {
    if (versions.length < 2) { setStartVersionId(""); setEndVersionId(""); return; }
    // `versions` arrives newest-first (chronological_versions) — default
    // to the FULL available range, oldest to newest.
    setStartVersionId(versions[versions.length - 1].id);
    setEndVersionId(versions[0].id);
  }, [versions]);

  return { startVersionId, setStartVersionId, endVersionId, setEndVersionId };
}

function useVersionTrend(projectId: string, startVersionId: string, endVersionId: string, wbs: string, area: string) {
  const [data, setData] = useState<VersionTrendResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!projectId || !startVersionId || !endVersionId || startVersionId === endVersionId) { setData(null); return; }
    setLoading(true); setError(null);
    const params = new URLSearchParams({ startVersion: startVersionId, endVersion: endVersionId });
    if (wbs) params.set("wbs", wbs);
    if (area) params.set("area", area);
    sfetch(`${API}/api/projects/${projectId}/time-machine/version-trend/?${params.toString()}`)
      .then(async r => { const t = await r.text(); if (!r.ok) throw new Error(t); return JSON.parse(t); })
      .then(setData).catch((e: any) => setError(e.message || String(e))).finally(() => setLoading(false));
  }, [projectId, startVersionId, endVersionId, wbs, area]);

  return { data, loading, error };
}

function useActivitySearchPicker(projectId: string, startVersionId: string, endVersionId: string, query: string, milestonesOnly?: boolean, wbs?: string, area?: string) {
  const [results, setResults] = useState<ActivitySearchResult[]>([]);

  useEffect(() => {
    if (!projectId || !startVersionId || !endVersionId || !query.trim()) { setResults([]); return; }
    let cancelled = false;
    const t = setTimeout(() => {
      const params = new URLSearchParams({ startVersion: startVersionId, endVersion: endVersionId, q: query });
      if (milestonesOnly) params.set("milestonesOnly", "true");
      if (wbs) params.set("wbs", wbs);
      if (area) params.set("area", area);
      sfetch(`${API}/api/projects/${projectId}/time-machine/activity-search/?${params.toString()}`)
        .then(r => r.json()).then(d => { if (!cancelled) setResults(d.results || []); }).catch(() => { if (!cancelled) setResults([]); });
    }, 250);
    return () => { cancelled = true; clearTimeout(t); };
  }, [projectId, startVersionId, endVersionId, query, milestonesOnly, wbs, area]);

  return results;
}

function useActivityHistory(projectId: string, startVersionId: string, endVersionId: string, activityId: string) {
  const [data, setData] = useState<ActivityHistoryResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!projectId || !startVersionId || !endVersionId || !activityId) { setData(null); return; }
    setLoading(true); setError(null);
    const params = new URLSearchParams({ startVersion: startVersionId, endVersion: endVersionId, activityId });
    sfetch(`${API}/api/projects/${projectId}/time-machine/activity-history/?${params.toString()}`)
      .then(async r => { const t = await r.text(); if (!r.ok) throw new Error(t); return JSON.parse(t); })
      .then(setData).catch((e: any) => setError(e.message || String(e))).finally(() => setLoading(false));
  }, [projectId, startVersionId, endVersionId, activityId]);

  return { data, loading, error };
}

// Supports multiple milestones at once — the backend engine already loops
// over every requested id (time_machine_history.build_milestone_history),
// so a multi-select picker needs no new backend logic, only a CSV join.
function useMilestoneHistory(projectId: string, startVersionId: string, endVersionId: string, milestoneActivityIds: string[], baselineVersionId: string) {
  const [entries, setEntries] = useState<MilestoneHistoryEntry[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const idsKey = milestoneActivityIds.join(",");

  useEffect(() => {
    if (!projectId || !startVersionId || !endVersionId || !idsKey) { setEntries([]); return; }
    setLoading(true); setError(null);
    const params = new URLSearchParams({ startVersion: startVersionId, endVersion: endVersionId, milestoneActivityIds: idsKey });
    if (baselineVersionId) params.set("baselineVersion", baselineVersionId);
    sfetch(`${API}/api/projects/${projectId}/time-machine/milestone-history/?${params.toString()}`)
      .then(async r => { const t = await r.text(); if (!r.ok) throw new Error(t); return JSON.parse(t); })
      .then(d => setEntries(d.milestones || [])).catch((e: any) => setError(e.message || String(e))).finally(() => setLoading(false));
  }, [projectId, startVersionId, endVersionId, idsKey, baselineVersionId]);

  return { entries, loading, error };
}

function useContractualMilestoneIds(projectId: string) {
  const [ids, setIds] = useState<Set<string>>(new Set());
  useEffect(() => {
    if (!projectId) { setIds(new Set()); return; }
    sfetch(`${API}/api/projects/${projectId}/contractual-milestones/`)
      .then(r => r.json())
      .then(d => setIds(new Set<string>((d.milestones || d.panel?.milestones || []).map((m: any) => m.activityId).filter(Boolean))))
      .catch(() => setIds(new Set()));
  }, [projectId]);
  return ids;
}

// ─── Schedule Logic Intelligence (relationship/calendar/WBS, ScheduleIQ
// 2.0 Phase 2D) — each a two-version comparison over the SAME reference/
// comparison pair the Two-Version Comparison tab already uses (never a
// separate multi-version range; relationship/calendar/WBS deep
// comparison is inherently pairwise).

function useRelationshipChanges(projectId: string, referenceId: string, comparisonId: string) {
  const [data, setData] = useState<RelationshipChangesResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!projectId || !referenceId || !comparisonId || referenceId === comparisonId) { setData(null); return; }
    setLoading(true); setError(null);
    sfetch(`${API}/api/projects/${projectId}/time-machine/relationship-changes/?referenceVersion=${referenceId}&comparisonVersion=${comparisonId}`)
      .then(async r => { const t = await r.text(); if (!r.ok) throw new Error(t); return JSON.parse(t); })
      .then(setData).catch((e: any) => setError(e.message || String(e))).finally(() => setLoading(false));
  }, [projectId, referenceId, comparisonId]);

  return { data, loading, error };
}

function useCalendarChanges(projectId: string, referenceId: string, comparisonId: string) {
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!projectId || !referenceId || !comparisonId || referenceId === comparisonId) { setData(null); return; }
    setLoading(true); setError(null);
    sfetch(`${API}/api/projects/${projectId}/time-machine/calendar-changes/?referenceVersion=${referenceId}&comparisonVersion=${comparisonId}`)
      .then(async r => { const t = await r.text(); if (!r.ok) throw new Error(t); return JSON.parse(t); })
      .then(setData).catch((e: any) => setError(e.message || String(e))).finally(() => setLoading(false));
  }, [projectId, referenceId, comparisonId]);

  return { data, loading, error };
}

function useWbsChanges(projectId: string, referenceId: string, comparisonId: string) {
  const [data, setData] = useState<WbsChangesResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!projectId || !referenceId || !comparisonId || referenceId === comparisonId) { setData(null); return; }
    setLoading(true); setError(null);
    sfetch(`${API}/api/projects/${projectId}/time-machine/wbs-changes/?referenceVersion=${referenceId}&comparisonVersion=${comparisonId}`)
      .then(async r => { const t = await r.text(); if (!r.ok) throw new Error(t); return JSON.parse(t); })
      .then(setData).catch((e: any) => setError(e.message || String(e))).finally(() => setLoading(false));
  }, [projectId, referenceId, comparisonId]);

  return { data, loading, error };
}

function useExecutiveOverview(projectId: string, startVersionId: string, endVersionId: string, baselineVersionId: string) {
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!projectId || !startVersionId || !endVersionId || startVersionId === endVersionId) { setData(null); return; }
    setLoading(true); setError(null);
    const params = new URLSearchParams({ startVersion: startVersionId, endVersion: endVersionId });
    if (baselineVersionId) params.set("baselineVersion", baselineVersionId);
    sfetch(`${API}/api/projects/${projectId}/time-machine/executive-overview/?${params.toString()}`)
      .then(async r => { const t = await r.text(); if (!r.ok) throw new Error(t); return JSON.parse(t); })
      .then(setData).catch((e: any) => setError(e.message || String(e))).finally(() => setLoading(false));
  }, [projectId, startVersionId, endVersionId, baselineVersionId]);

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

function ActivityIdPicker({ C, label, placeholder, projectId, startVersionId, endVersionId, onPick, milestonesOnly, wbs, area, filterResults }: {
  C: ThemeTokens; label: string; placeholder: string; projectId: string; startVersionId: string; endVersionId: string;
  onPick: (r: ActivitySearchResult) => void; milestonesOnly?: boolean; wbs?: string; area?: string;
  filterResults?: (results: ActivitySearchResult[]) => ActivitySearchResult[];
}) {
  const [query, setQuery] = useState("");
  const rawResults = useActivitySearchPicker(projectId, startVersionId, endVersionId, query, milestonesOnly, wbs, area);
  const results = filterResults ? filterResults(rawResults) : rawResults;
  return (
    <div style={{ position: "relative", width: 260 }}>
      <div style={{ fontSize: 10, color: C.muted, marginBottom: 3, textTransform: "uppercase" }}>{label}</div>
      <input value={query} onChange={e => setQuery(e.target.value)} placeholder={placeholder}
        style={{ background: C.card, border: `1px solid ${C.border}`, borderRadius: 7, padding: "7px 10px", fontSize: 12, fontFamily: "inherit", color: C.text, width: "100%" }} />
      {results.length > 0 && (
        <div style={{ position: "absolute", top: "100%", left: 0, right: 0, zIndex: 5, background: C.card, border: `1px solid ${C.border}`, borderRadius: 8, marginTop: 4, maxHeight: 220, overflowY: "auto", boxShadow: C.shadow }}>
          {results.map(r => (
            <div key={r.activityId} onClick={() => { onPick(r); setQuery(""); }}
              style={{ padding: "7px 10px", fontSize: 12, color: C.text, cursor: "pointer", borderBottom: `1px solid ${C.border}` }}>
              {formatSearchResultLabel(r)}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function VersionRangePicker({ C, versions, startVersionId, endVersionId, onChangeStart, onChangeEnd, selectStyle }: {
  C: ThemeTokens; versions: any[]; startVersionId: string; endVersionId: string;
  onChangeStart: (id: string) => void; onChangeEnd: (id: string) => void; selectStyle: any;
}) {
  // `versions` is newest-first; render oldest-first in the dropdowns so
  // "Start" reads naturally above "End" on a left-to-right timeline.
  const oldestFirst = [...versions].reverse();
  return (
    <>
      <div>
        <div style={{ fontSize: 10, color: C.muted, marginBottom: 3, textTransform: "uppercase" }}>Start Version</div>
        <select value={startVersionId} onChange={e => onChangeStart(e.target.value)} style={selectStyle}>
          {oldestFirst.map((v: any) => <option key={v.id} value={v.id}>{versionSelectLabel(v)}</option>)}
        </select>
      </div>
      <div>
        <div style={{ fontSize: 10, color: C.muted, marginBottom: 3, textTransform: "uppercase" }}>End Version</div>
        <select value={endVersionId} onChange={e => onChangeEnd(e.target.value)} style={selectStyle}>
          {oldestFirst.map((v: any) => <option key={v.id} value={v.id}>{versionSelectLabel(v)}</option>)}
        </select>
      </div>
    </>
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

// ─── Tab: Milestone Evolution (multi-version) ─────────────────────────────

const _MILESTONE_LINE_COLORS = (C: ThemeTokens) => [C.gold, C.longestOnly, C.criticalOnly, C.healthy, C.amber, C.muted];

function MilestoneEvolutionTab({
  C, mode, selectStyle, ctx, versionRange,
  selectedMilestones, setSelectedMilestones, visibleMilestoneIds, setVisibleMilestoneIds,
  pickerWbs, setPickerWbs, pickerArea, setPickerArea, contractualOnly, setContractualOnly, contractualIds,
  baselineVersionId, setBaselineVersionId,
  milestoneEntries, milestoneHistoryLoading, milestoneHistoryError, combinedChartRows,
}: any) {
  const colors = _MILESTONE_LINE_COLORS(C);
  const toggleVisible = (id: string) => setVisibleMilestoneIds((prev: Set<string>) => {
    const next = new Set(prev);
    if (next.has(id)) next.delete(id); else next.add(id);
    return next;
  });
  const removeMilestone = (id: string) => {
    setSelectedMilestones((prev: any[]) => prev.filter(m => m.id !== id));
    setVisibleMilestoneIds((prev: Set<string>) => { const next = new Set(prev); next.delete(id); return next; });
  };

  return (
    <div>
      <div style={{ display: "flex", gap: 14, alignItems: "flex-end", marginBottom: 10, flexWrap: "wrap" }}>
        <ActivityIdPicker C={C} label="Add Milestone" placeholder="Search milestone ID or name…"
          projectId={ctx.projectId} startVersionId={versionRange.startVersionId} endVersionId={versionRange.endVersionId}
          milestonesOnly wbs={pickerWbs} area={pickerArea}
          filterResults={(results: ActivitySearchResult[]) => contractualOnly ? results.filter(r => contractualIds.has(r.activityId)) : results}
          onPick={(r: ActivitySearchResult) => setSelectedMilestones((prev: any[]) => prev.some(m => m.id === r.activityId) ? prev : [...prev, { id: r.activityId, name: r.activityName }])} />
        <input value={pickerWbs} onChange={(e: any) => setPickerWbs(e.target.value)} placeholder="Filter picker by WBS…"
          style={{ background: C.card, border: `1px solid ${C.border}`, borderRadius: 7, padding: "7px 10px", fontSize: 12, fontFamily: "inherit", color: C.text, width: 160 }} />
        <input value={pickerArea} onChange={(e: any) => setPickerArea(e.target.value)} placeholder="Filter picker by Area…"
          style={{ background: C.card, border: `1px solid ${C.border}`, borderRadius: 7, padding: "7px 10px", fontSize: 12, fontFamily: "inherit", color: C.text, width: 160 }} />
        <label style={{ display: "flex", alignItems: "center", gap: 5, fontSize: 12, color: C.text }}>
          <input type="checkbox" checked={contractualOnly} onChange={(e: any) => setContractualOnly(e.target.checked)} />
          Contractual only
        </label>
        <div>
          <div style={{ fontSize: 10, color: C.muted, marginBottom: 3, textTransform: "uppercase" }}>Baseline Version (optional)</div>
          <select value={baselineVersionId} onChange={(e: any) => setBaselineVersionId(e.target.value)} style={selectStyle}>
            <option value="">No baseline</option>
            {ctx.versions.map((v: any) => <option key={v.id} value={v.id}>{versionSelectLabel(v)}</option>)}
          </select>
        </div>
      </div>

      {selectedMilestones.length > 0 && (
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 14 }}>
          {selectedMilestones.map((m: any, i: number) => (
            <div key={m.id} style={{ display: "flex", alignItems: "center", gap: 6, background: C.card, border: `1px solid ${C.border}`, borderRadius: 20, padding: "4px 10px", fontSize: 12 }}>
              <span style={{ width: 9, height: 9, borderRadius: "50%", background: colors[i % colors.length], display: "inline-block" }} />
              <label style={{ display: "flex", alignItems: "center", gap: 5, cursor: "pointer" }}>
                <input type="checkbox" checked={visibleMilestoneIds.has(m.id)} onChange={() => toggleVisible(m.id)} />
                <span style={{ fontFamily: "monospace", color: C.gold }}>{m.id}</span>
                <span style={{ color: C.muted }}>{m.name}</span>
              </label>
              <button onClick={() => removeMilestone(m.id)} style={{ background: "none", border: "none", color: C.muted2, cursor: "pointer", fontSize: 13, lineHeight: 1 }}>×</button>
            </div>
          ))}
        </div>
      )}

      {selectedMilestones.length === 0 && <div style={{ color: C.muted, padding: 12 }}>Search for one or more milestones above to see their evolution across every version in the selected range.</div>}
      {milestoneHistoryLoading && <div style={{ color: C.gold, padding: 12 }}>Loading milestone history…</div>}
      {milestoneHistoryError && <div style={{ color: C.criticalOnly, padding: 12 }}>{milestoneHistoryError}</div>}

      {milestoneEntries.some((e: any) => e.hasBaseline) && combinedChartRows.length > 0 && (
        <div style={{ background: C.card, border: `1px solid ${C.border}`, borderRadius: 10, padding: 14, marginBottom: 14 }}>
          <div style={{ fontSize: 11, color: C.muted2, marginBottom: 6 }}>Variance vs. Baseline (days) — gaps are left unconnected where a milestone wasn't present, never implying continuous verified data.</div>
          <ResponsiveContainer width="100%" height={240}>
            <LineChart data={combinedChartRows} margin={{ left: -10 }}>
              <CartesianGrid strokeDasharray="3 3" stroke={C.border} />
              <XAxis dataKey="label" tick={{ fill: C.muted, fontSize: 10 }} />
              <YAxis tick={{ fill: C.muted, fontSize: 10 }} unit="d" />
              <Tooltip contentStyle={{ background: C.card, border: `1px solid ${C.border}`, fontSize: 12, color: C.text }} />
              <Legend wrapperStyle={{ fontSize: 11 }} />
              {milestoneEntries.filter((e: any) => visibleMilestoneIds.has(e.activityId) && e.hasBaseline).map((e: any) => {
                const idx = selectedMilestones.findIndex((m: any) => m.id === e.activityId);
                return (
                  <Line key={e.activityId} type="monotone" dataKey={e.activityId} name={`${e.activityId} — ${e.activityName}`}
                    stroke={colors[idx % colors.length]} strokeWidth={2.5} dot connectNulls={false} />
                );
              })}
            </LineChart>
          </ResponsiveContainer>
        </div>
      )}

      {milestoneEntries.filter((e: any) => visibleMilestoneIds.has(e.activityId)).map((entry: any) => (
        <div key={entry.activityId} style={{ marginBottom: 22 }}>
          <div style={{ fontSize: 13, fontWeight: 800, color: C.text, marginBottom: 4 }}>
            {entry.activityId} <span style={{ color: C.muted2, fontWeight: 400 }}>— {entry.activityName}</span>
            <span style={{ marginLeft: 8, fontSize: 9, fontWeight: 700, color: C.gold, background: `${C.gold}18`, borderRadius: 4, padding: "1px 5px" }}>{milestoneCategoryLabel(entry.isContractual)}</span>
          </div>

          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(170px,1fr))", gap: 10, margin: "12px 0" }}>
            {milestoneStatCards(entry).map((card: any) => (
              <KpiTile key={card.label} C={C} label={card.label} value={card.value} color={C.text} />
            ))}
          </div>

          <div style={{ border: `1px solid ${C.border}`, borderRadius: 10, overflow: "hidden", overflowX: "auto" }}>
            <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12 }}>
              <thead>
                <tr style={{ background: C.card2 }}>
                  {["Version", "Current Forecast Finish", "Actual Finish", "Total Float", "Movement vs. Previous", "Variance vs. Baseline"].map(h => (
                    <th key={h} style={{ textAlign: "left", padding: "7px 10px", fontSize: 10, color: C.muted, textTransform: "uppercase", borderBottom: `1px solid ${C.border}`, whiteSpace: "nowrap" }}>{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {entry.rows.map((r: any) => (
                  <tr key={r.versionId} style={{ borderBottom: `1px solid ${C.border}`, opacity: r.present ? 1 : 0.6 }}>
                    <td style={{ padding: "6px 10px", color: C.text, whiteSpace: "nowrap" }}>{r.dataDate || r.versionLabel}</td>
                    <td style={{ padding: "6px 10px", color: C.muted }}>{r.present ? (r.forecastFinish || "—") : "Not present in this version"}</td>
                    <td style={{ padding: "6px 10px", color: r.actualFinish ? C.healthy : C.muted }}>{r.present ? (r.actualFinish || "—") : "—"}</td>
                    <td style={{ padding: "6px 10px", color: C.muted }}>{r.present && r.totalFloat != null ? `${r.totalFloat}d` : "—"}</td>
                    <td style={{ padding: "6px 10px", color: C.text, fontWeight: 700 }}>{milestoneMovementLabel(r)}</td>
                    <td style={{ padding: "6px 10px", color: C.muted }}>{r.present && r.baselineVarianceDays != null ? formatMovementDays(r.baselineVarianceDays) : "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ))}
    </div>
  );
}

// ─── Tab: Activity History (multi-version, one activity) ─────────────────

function ActivityHistoryTab({ C, ctx, versionRange, selectedHistoryActivity, setSelectedHistoryActivity, activityHistoryData, activityHistoryLoading, activityHistoryError }: any) {
  const lifecycleNote = activityHistoryData ? activityLifecycleNote(activityHistoryData) : null;
  return (
    <div>
      <div style={{ marginBottom: 16 }}>
        <ActivityIdPicker C={C} label="Activity" placeholder="Search activity ID or name…"
          projectId={ctx.projectId} startVersionId={versionRange.startVersionId} endVersionId={versionRange.endVersionId}
          onPick={(r: ActivitySearchResult) => setSelectedHistoryActivity({ id: r.activityId, name: r.activityName })} />
      </div>

      {!selectedHistoryActivity && <div style={{ color: C.muted, padding: 12 }}>Search for an activity above to see its full history across every version in the selected range.</div>}
      {activityHistoryLoading && <div style={{ color: C.gold, padding: 12 }}>Loading activity history…</div>}
      {activityHistoryError && <div style={{ color: C.criticalOnly, padding: 12 }}>{activityHistoryError}</div>}

      {activityHistoryData && (
        <>
          <div style={{ fontSize: 13, fontWeight: 800, color: C.text, marginBottom: 10 }}>
            {activityHistoryData.activityId} <span style={{ color: C.muted2, fontWeight: 400 }}>— {selectedHistoryActivity?.name}</span>
          </div>
          {lifecycleNote && (
            <div style={{ background: `${C.amber}18`, border: `1px solid ${C.amber}60`, borderRadius: 8, padding: "9px 14px", marginBottom: 12, fontSize: 12, color: C.text }}>
              ⚠ {lifecycleNote}
            </div>
          )}
          <div style={{ border: `1px solid ${C.border}`, borderRadius: 10, overflow: "hidden", overflowX: "auto" }}>
            <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12 }}>
              <thead>
                <tr style={{ background: C.card2 }}>
                  {["Version", "Status", "Name", "Start", "Finish", "% Complete", "Total Float", "Criticality", "Longest Path", "Predecessors", "Successors"].map(h => (
                    <th key={h} style={{ textAlign: "left", padding: "7px 10px", fontSize: 10, color: C.muted, textTransform: "uppercase", borderBottom: `1px solid ${C.border}`, whiteSpace: "nowrap" }}>{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {activityHistoryData.rows.map((r: any) => (
                  <tr key={r.versionId} style={{ borderBottom: `1px solid ${C.border}`, opacity: r.present ? 1 : 0.55 }}>
                    <td style={{ padding: "6px 10px", color: C.text, whiteSpace: "nowrap" }}>{r.dataDate || r.versionLabel}</td>
                    <td style={{ padding: "6px 10px", color: r.present ? C.healthy : C.muted2, fontWeight: 700 }}>{activityPresenceLabel(r)}</td>
                    {r.present ? (
                      <>
                        <td style={{ padding: "6px 10px", color: C.muted }}>{r.activityName}</td>
                        <td style={{ padding: "6px 10px", color: C.muted }}>{r.start || "—"}</td>
                        <td style={{ padding: "6px 10px", color: C.muted }}>{r.finish || "—"}</td>
                        <td style={{ padding: "6px 10px", color: C.muted }}>{r.pctComplete != null ? `${r.pctComplete}%` : "—"}</td>
                        <td style={{ padding: "6px 10px", color: C.muted }}>{r.totalFloat != null ? `${r.totalFloat}d` : "—"}</td>
                        <td style={{ padding: "6px 10px", color: r.totalFloatCriticality ? C.criticalOnly : C.muted }}>{totalFloatCriticalityLabel(r.totalFloatCriticality)}</td>
                        <td style={{ padding: "6px 10px", color: r.longestPathStatus === "YES" ? C.longestOnly : C.muted }}>{longestPathStatusLabel(r.longestPathStatus)}</td>
                        <td style={{ padding: "6px 10px", color: C.muted }}>{r.predecessorCount}</td>
                        <td style={{ padding: "6px 10px", color: C.muted }}>{r.successorCount}</td>
                      </>
                    ) : (
                      <td colSpan={9} style={{ padding: "6px 10px", color: C.muted2, fontStyle: "italic" }}>Not present in this version</td>
                    )}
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

// ─── Tab: Criticality & Float Trends (multi-version) ──────────────────────

function CriticalityTrendsTab({ C, mode, selectStyle, trendWbs, setTrendWbs, trendArea, setTrendArea, trendData, trendLoading, trendError, trendChartRows, trendHasVerifiedLongestPath }: any) {
  return (
    <div>
      <div style={{ display: "flex", gap: 8, marginBottom: 16, flexWrap: "wrap" }}>
        <input value={trendWbs} onChange={(e: any) => setTrendWbs(e.target.value)} placeholder="Filter by WBS…"
          style={{ background: C.card, border: `1px solid ${C.border}`, borderRadius: 7, padding: "7px 10px", fontSize: 12, fontFamily: "inherit", color: C.text, width: 180 }} />
        <input value={trendArea} onChange={(e: any) => setTrendArea(e.target.value)} placeholder="Filter by Area…"
          style={{ background: C.card, border: `1px solid ${C.border}`, borderRadius: 7, padding: "7px 10px", fontSize: 12, fontFamily: "inherit", color: C.text, width: 180 }} />
      </div>

      {trendLoading && <div style={{ color: C.gold, padding: 12 }}>Loading version trend…</div>}
      {trendError && <div style={{ color: C.criticalOnly, padding: 12 }}>{trendError}</div>}

      {trendData && (
        <>
          <div style={{ fontSize: 10, color: C.muted2, fontStyle: "italic", marginBottom: 10 }}>
            Criticality uses ScheduleIQ's Total Float ≤ 0 convention ({trendData.criticalityBasis}) — independent from the verified Longest Path series below.
          </div>

          <div style={{ background: C.card, border: `1px solid ${C.border}`, borderRadius: 10, padding: 14, marginBottom: 14 }}>
            <ResponsiveContainer width="100%" height={260}>
              <LineChart data={trendChartRows} margin={{ left: -10 }}>
                <CartesianGrid strokeDasharray="3 3" stroke={C.border} />
                <XAxis dataKey="label" tick={{ fill: C.muted, fontSize: 10 }} />
                <YAxis tick={{ fill: C.muted, fontSize: 10 }} />
                <Tooltip contentStyle={{ background: C.card, border: `1px solid ${C.border}`, fontSize: 12, color: C.text }} />
                <Legend wrapperStyle={{ fontSize: 11 }} />
                <Line type="monotone" dataKey="criticalCount" name="Critical (Total Float ≤ 0)" stroke={C.criticalOnly} strokeWidth={2.5} dot />
                <Line type="monotone" dataKey="negativeFloatCount" name="Negative Float" stroke={C.amber} strokeWidth={2} dot />
                {trendHasVerifiedLongestPath && (
                  <Line type="monotone" dataKey="longestPathVerifiedCount" name="Verified on Longest Path" stroke={C.longestOnly} strokeWidth={2} dot connectNulls={false} />
                )}
              </LineChart>
            </ResponsiveContainer>
          </div>

          {!trendHasVerifiedLongestPath && (
            <div style={{ background: `${C.criticalOnly}18`, border: `1.5px solid ${C.criticalOnly}70`, borderRadius: 8, padding: "9px 14px", marginBottom: 14, fontSize: 13, fontWeight: 800, color: C.criticalOnly }}>
              Unavailable — 0% verified Longest Path coverage across this entire range.
            </div>
          )}

          <div style={{ fontSize: 13, fontWeight: 800, color: C.text, marginBottom: 10 }}>Step-by-Step Transitions</div>
          <div style={{ border: `1px solid ${C.border}`, borderRadius: 10, overflow: "hidden", overflowX: "auto" }}>
            <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12 }}>
              <thead>
                <tr style={{ background: C.card2 }}>
                  {["Step", "Added", "Removed", "Newly Critical", "No Longer Critical", "Became Longest Path", "Left Longest Path"].map(h => (
                    <th key={h} style={{ textAlign: "left", padding: "7px 10px", fontSize: 10, color: C.muted, textTransform: "uppercase", borderBottom: `1px solid ${C.border}`, whiteSpace: "nowrap" }}>{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {trendData.steps.map((s: any, i: number) => {
                  const lpMeaningful = isLongestPathStepMeaningful(s);
                  return (
                    <tr key={i} style={{ borderBottom: `1px solid ${C.border}` }}>
                      <td style={{ padding: "6px 10px", color: C.text }}>{stepRangeLabel(s, trendData.points)}</td>
                      <td style={{ padding: "6px 10px", color: C.muted }}>{formatSignedCount(s.activitiesAdded)}</td>
                      <td style={{ padding: "6px 10px", color: C.muted }}>{formatSignedCount(-s.activitiesRemoved)}</td>
                      <td style={{ padding: "6px 10px", color: s.newlyCritical ? C.criticalOnly : C.muted }}>{formatSignedCount(s.newlyCritical)}</td>
                      <td style={{ padding: "6px 10px", color: s.noLongerCritical ? C.healthy : C.muted }}>{formatSignedCount(s.noLongerCritical)}</td>
                      <td style={{ padding: "6px 10px", color: lpMeaningful ? C.longestOnly : C.muted2 }}>{lpMeaningful ? formatSignedCount(s.becameOnLongestPath) : "Unavailable"}</td>
                      <td style={{ padding: "6px 10px", color: lpMeaningful ? C.muted : C.muted2 }}>{lpMeaningful ? formatSignedCount(s.leftLongestPath) : "Unavailable"}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </>
      )}
    </div>
  );
}

// ─── Tab: Logic Changes (relationship deep comparison) ────────────────────

function LogicChangesTab({ C, data, loading, error }: any) {
  if (loading) return <div style={{ color: C.gold, padding: 12 }}>Comparing relationships…</div>;
  if (error) return <div style={{ color: C.criticalOnly, padding: 12 }}>{error}</div>;
  if (!data) return <div style={{ color: C.muted, padding: 12 }}>Select a Reference and Comparison version above to compare schedule logic.</div>;

  const counts = relationshipChangeCounts(data);
  if (!hasAnyRelationshipChanges(data)) {
    return <div style={{ color: C.healthy, padding: 12 }}>No relationship changes detected between these two versions.</div>;
  }

  const sections: { title: string; rows: any[]; render: (r: any) => any }[] = [
    { title: `Added Relationships (${counts.added})`, rows: data.added, render: (r: any) => <>{relationshipPairLabel(r)} <span style={{ color: C.muted2 }}>({r.relationshipType}, lag {formatLagDays(r.lagDays)})</span></> },
    { title: `Removed Relationships (${counts.removed})`, rows: data.removed, render: (r: any) => <>{relationshipPairLabel(r)} <span style={{ color: C.muted2 }}>({r.relationshipType}, lag {formatLagDays(r.lagDays)})</span></> },
    { title: `Relationship Type Changes (${counts.typeChanged})`, rows: data.typeChanged, render: (r: any) => <>{relationshipPairLabel(r)} <span style={{ color: C.text, fontWeight: 700 }}>{r.previousType} → {r.currentType}</span></> },
    { title: `Lag Changes (${counts.lagChanged})`, rows: data.lagChanged, render: (r: any) => <>{relationshipPairLabel(r)} <span style={{ color: C.text, fontWeight: 700 }}>{formatLagDays(r.previousLagDays)} → {formatLagDays(r.currentLagDays)}</span></> },
    { title: `Unmatched References (${counts.unmatched})`, rows: data.unmatchedReferences, render: (r: any) => <>{relationshipPairLabel(r)} <span style={{ color: C.amber }}>— endpoint not present in both versions ({r.side})</span></> },
    { title: `Dangling Relationships (${counts.dangling})`, rows: data.danglingRelationships, render: (r: any) => <>{r.activityId} <span style={{ color: C.amber }}>— unresolved {r.direction} reference in {r.version} version (raw id {r.unresolvedActId})</span></> },
  ];

  return (
    <div>
      {sections.filter(s => s.rows.length > 0).map(s => (
        <div key={s.title} style={{ marginBottom: 18 }}>
          <div style={{ fontSize: 13, fontWeight: 800, color: C.text, marginBottom: 8 }}>{s.title}</div>
          <div style={{ border: `1px solid ${C.border}`, borderRadius: 10, overflow: "hidden" }}>
            {s.rows.map((r: any, i: number) => (
              <div key={i} style={{ padding: "7px 12px", fontSize: 12, color: C.muted, borderBottom: i < s.rows.length - 1 ? `1px solid ${C.border}` : "none", fontFamily: "monospace" }}>
                {s.render(r)}
              </div>
            ))}
          </div>
        </div>
      ))}
    </div>
  );
}

// ─── Tab: Calendar Changes ─────────────────────────────────────────────────

function CalendarChangesTab({ C, data, loading, error }: any) {
  if (loading) return <div style={{ color: C.gold, padding: 12 }}>Comparing calendars…</div>;
  if (error) return <div style={{ color: C.criticalOnly, padding: 12 }}>{error}</div>;
  if (!data) return <div style={{ color: C.muted, padding: 12 }}>Select a Reference and Comparison version above to compare calendars.</div>;

  const assignments = data.assignments?.assignmentChanges || [];
  const defs = data.definitions || { added: [], removed: [], changed: [] };

  return (
    <div>
      <div style={{ fontSize: 13, fontWeight: 800, color: C.text, marginBottom: 8 }}>Calendar Assignment Changes ({assignments.length})</div>
      {assignments.length === 0 ? (
        <div style={{ color: C.healthy, padding: 12, marginBottom: 18 }}>No activity changed its assigned calendar between these two versions.</div>
      ) : (
        <div style={{ border: `1px solid ${C.border}`, borderRadius: 10, overflow: "hidden", marginBottom: 18 }}>
          {assignments.map((a: any, i: number) => (
            <div key={i} style={{ padding: "7px 12px", fontSize: 12, color: C.muted, borderBottom: i < assignments.length - 1 ? `1px solid ${C.border}` : "none" }}>
              <span style={{ fontFamily: "monospace", color: C.gold }}>{a.activityId}</span> — {calendarAssignmentLabel(a)}
            </div>
          ))}
        </div>
      )}

      <div style={{ fontSize: 13, fontWeight: 800, color: C.text, marginBottom: 8 }}>Calendar Definitions</div>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(200px,1fr))", gap: 10, marginBottom: 14 }}>
        <KpiTile C={C} label="Added Calendars" value={String(defs.added.length)} color={C.longestOnly} />
        <KpiTile C={C} label="Removed Calendars" value={String(defs.removed.length)} color={C.muted} />
        <KpiTile C={C} label="Changed Calendars" value={String(defs.changed.length)} color={defs.changed.length ? C.amber : C.healthy} />
      </div>
      {defs.changed.map((c: any, i: number) => (
        <div key={i} style={{ background: C.card, border: `1px solid ${C.border}`, borderRadius: 10, padding: 12, marginBottom: 10 }}>
          <div style={{ fontWeight: 800, color: C.text, marginBottom: 6 }}>{c.name}</div>
          {Object.entries(c.fieldChanges || {}).map(([field, change]: any) => (
            <div key={field} style={{ fontSize: 12, color: C.muted }}>{calendarFieldChangeLabel(field, change)}</div>
          ))}
          <div style={{ fontSize: 11, color: C.muted2, marginTop: 6 }}>Workweek/Exceptions: {workweekComparisonStatusLabel(c.workweekComparisonStatus)}</div>
        </div>
      ))}
    </div>
  );
}

// ─── Tab: WBS Changes ───────────────────────────────────────────────────────

function WbsChangesTab({ C, data, loading, error }: any) {
  if (loading) return <div style={{ color: C.gold, padding: 12 }}>Comparing WBS structure…</div>;
  if (error) return <div style={{ color: C.criticalOnly, padding: 12 }}>{error}</div>;
  if (!data) return <div style={{ color: C.muted, padding: 12 }}>Select a Reference and Comparison version above to compare WBS structure.</div>;

  const counts = wbsChangeCounts(data);

  return (
    <div>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(170px,1fr))", gap: 10, marginBottom: 14 }}>
        <KpiTile C={C} label="Added WBS Nodes" value={String(counts.added)} color={C.longestOnly} />
        <KpiTile C={C} label="Removed WBS Nodes" value={String(counts.removed)} color={C.muted} />
        <KpiTile C={C} label="Candidate Renames" value={String(counts.candidateRenames)} color={counts.candidateRenames ? C.amber : C.healthy} />
        <KpiTile C={C} label="Parent Hierarchy Changes" value={String(counts.parentChanged)} color={counts.parentChanged ? C.amber : C.healthy} />
        <KpiTile C={C} label="Observed WBS Path Changes" value={String(counts.activitiesMoved)} color={counts.activitiesMoved ? C.amber : C.healthy} />
      </div>

      {!hasAnyWbsChanges(data) && <div style={{ color: C.healthy, padding: 12, marginBottom: 14 }}>No WBS structural changes detected between these two versions.</div>}

      {data.candidateRenames.length > 0 && (
        <div style={{ marginBottom: 18 }}>
          <div style={{ fontSize: 13, fontWeight: 800, color: C.text, marginBottom: 8 }}>Candidate Renames</div>
          {data.candidateRenames.map((r: any, i: number) => (
            <div key={i} style={{ fontSize: 12, color: C.muted, padding: "5px 0" }}>{wbsRenameLabel(r)}</div>
          ))}
        </div>
      )}

      {data.activitiesMoved.length > 0 && (
        <div style={{ marginBottom: 18 }}>
          <div style={{ fontSize: 13, fontWeight: 800, color: C.text, marginBottom: 8 }}>Observed WBS Path Changes ({data.activitiesMoved.length})</div>
          <div style={{ fontSize: 11, color: C.muted2, marginBottom: 8 }}>
            Each row is an activity whose resolved WBS path text differs between the two versions. This does NOT necessarily mean the activity itself was individually reassigned —
            when the project's own WBS row ids don't persist between these two imports (see the note below), a single parent-level restructuring can change many descendants' paths at once.
            Read these as observed path changes, not confirmed individual moves, unless corroborated by the source schedule.
          </div>
          <div style={{ border: `1px solid ${C.border}`, borderRadius: 10, overflow: "hidden" }}>
            {data.activitiesMoved.map((m: any, i: number) => (
              <div key={i} style={{ padding: "7px 12px", fontSize: 12, color: C.muted, borderBottom: i < data.activitiesMoved.length - 1 ? `1px solid ${C.border}` : "none" }}>
                <span style={{ fontFamily: "monospace", color: C.gold }}>{m.activityId}</span> — {m.previousWbsCode} → {m.currentWbsCode}
              </div>
            ))}
          </div>
        </div>
      )}

      <div style={{ fontSize: 10, color: C.muted2, fontStyle: "italic" }}>{data.coverageNote}</div>
    </div>
  );
}

// ─── Tab: Executive Overview (multi-version, orchestrates every other
// engine — see scheduler/executive_overview.py's own docstring) ──────────

function ExecutiveOverviewTab({ C, selectStyle, ctx, baselineVersionId, setBaselineVersionId, data, loading, error }: any) {
  return (
    <div>
      <div style={{ marginBottom: 14 }}>
        <div style={{ fontSize: 10, color: C.muted, marginBottom: 3, textTransform: "uppercase" }}>Baseline Version (optional)</div>
        <select value={baselineVersionId} onChange={(e: any) => setBaselineVersionId(e.target.value)} style={{ ...selectStyle, maxWidth: 300 }}>
          <option value="">No baseline</option>
          {ctx.versions.map((v: any) => <option key={v.id} value={v.id}>{versionSelectLabel(v)}</option>)}
        </select>
      </div>

      {loading && <div style={{ color: C.gold, padding: 12 }}>Building executive overview…</div>}
      {error && <div style={{ color: C.criticalOnly, padding: 12 }}>{error}</div>}
      {!data && !loading && <div style={{ color: C.muted, padding: 12 }}>Select a project and version range above to build the executive overview.</div>}

      {data && (
        <>
          <div style={{ display: "flex", flexWrap: "wrap", gap: 18, background: C.panel, border: `1px solid ${C.border}`, borderRadius: 10, padding: "10px 16px", marginBottom: 14 }}>
            <div><span style={{ fontSize: 10, color: C.muted, textTransform: "uppercase" }}>Project</span><div style={{ fontSize: 13, fontWeight: 700, color: C.text }}>{data.projectName}</div></div>
            <div><span style={{ fontSize: 10, color: C.muted, textTransform: "uppercase" }}>Analysis Period</span><div style={{ fontSize: 13, fontWeight: 700, color: C.text }}>{data.historicalAnalysisPeriod.startDataDate || "Unavailable"} → {data.historicalAnalysisPeriod.endDataDate || "Unavailable"}</div></div>
            <div><span style={{ fontSize: 10, color: C.muted, textTransform: "uppercase" }}>Versions Analyzed</span><div style={{ fontSize: 13, fontWeight: 700, color: C.text }}>{data.historicalAnalysisPeriod.versionsAnalyzedCount}</div></div>
            <div><span style={{ fontSize: 10, color: C.muted, textTransform: "uppercase" }}>Baseline Supplied</span><div style={{ fontSize: 13, fontWeight: 700, color: C.text }}>{data.hasBaseline ? "Yes" : "No"}</div></div>
          </div>

          <div style={{ fontSize: 13, fontWeight: 800, color: C.text, marginBottom: 10 }}>Whole-Period Net Movement (first vs. last version)</div>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(170px,1fr))", gap: 10, marginBottom: 20 }}>
            <KpiTile C={C} label="Net Newly Critical" value={String(data.completionIndicators.netNewlyCriticalCount ?? "Unavailable")} color={C.criticalOnly} sub="Total Float ≤ 0" />
            <KpiTile C={C} label="Net No Longer Critical" value={String(data.completionIndicators.netNoLongerCriticalCount ?? "Unavailable")} color={C.healthy} />
            <KpiTile C={C} label="Net Activities Added" value={String(data.completionIndicators.netActivitiesAdded ?? "Unavailable")} color={C.longestOnly} />
            <KpiTile C={C} label="Net Activities Removed" value={String(data.completionIndicators.netActivitiesRemoved ?? "Unavailable")} color={C.muted} />
          </div>

          <div style={{ fontSize: 13, fontWeight: 800, color: C.text, marginBottom: 10 }}>Schedule Logic Intelligence Summary</div>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(170px,1fr))", gap: 10, marginBottom: 20 }}>
            <KpiTile C={C} label="Relationships Added" value={String(data.relationshipChangeSummary.addedCount)} color={C.longestOnly} />
            <KpiTile C={C} label="Relationships Removed" value={String(data.relationshipChangeSummary.removedCount)} color={C.muted} />
            <KpiTile C={C} label="Calendar Assignment Changes" value={String(data.calendarChangeSummary.assignmentChangedCount)} color={data.calendarChangeSummary.assignmentChangedCount ? C.amber : C.healthy} />
            <KpiTile C={C} label="WBS Nodes Added/Removed" value={`${data.wbsChangeSummary.addedCount} / ${data.wbsChangeSummary.removedCount}`} color={C.text} />
            <KpiTile C={C} label="Observed WBS Path Changes" value={String(data.wbsChangeSummary.activitiesMovedCount)} color={data.wbsChangeSummary.activitiesMovedCount ? C.amber : C.healthy} sub="Not necessarily individual reassignment" />
          </div>

          <div style={{ fontSize: 13, fontWeight: 800, color: C.text, marginBottom: 10 }}>Contractual Milestones ({data.milestoneSummary.contractualMilestoneCount})</div>
          {data.milestoneSummary.milestones.length === 0 ? (
            <div style={{ color: C.muted, padding: 12, marginBottom: 20 }}>No contractual milestones are designated for this project.</div>
          ) : (
            <div style={{ border: `1px solid ${C.border}`, borderRadius: 10, overflow: "hidden", marginBottom: 20 }}>
              <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12 }}>
                <thead>
                  <tr style={{ background: C.card2 }}>
                    {["Activity ID", "Name", "Peak Delay", "Current Delay", "Latest Recovery"].map(h => (
                      <th key={h} style={{ textAlign: "left", padding: "7px 10px", fontSize: 10, color: C.muted, textTransform: "uppercase", borderBottom: `1px solid ${C.border}` }}>{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {data.milestoneSummary.milestones.map((m: any) => (
                    <tr key={m.activityId} style={{ borderBottom: `1px solid ${C.border}` }}>
                      <td style={{ padding: "6px 10px", fontFamily: "monospace", color: C.gold }}>{m.activityId}</td>
                      <td style={{ padding: "6px 10px", color: C.text }}>{m.activityName}</td>
                      <td style={{ padding: "6px 10px", color: C.muted }}>{m.hasBaseline ? formatMovementDays(m.peakDelayDays) : "No baseline set"}</td>
                      <td style={{ padding: "6px 10px", color: C.muted }}>{m.hasBaseline ? formatMovementDays(m.currentDelayDays) : "No baseline set"}</td>
                      <td style={{ padding: "6px 10px", color: C.muted }}>{m.latestRecoveryDays != null ? `-${m.latestRecoveryDays}d` : "None observed"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <div style={{ fontSize: 13, fontWeight: 800, color: C.text, marginBottom: 10 }}>Data Quality & Coverage Limitations</div>
          {data.dataQualityWarnings.map((w: string, i: number) => (
            <div key={i} style={{ background: `${C.amber}18`, border: `1px solid ${C.amber}60`, borderRadius: 8, padding: "7px 12px", marginBottom: 6, fontSize: 11, color: C.text }}>⚠ {w}</div>
          ))}
        </>
      )}
    </div>
  );
}

// ─── Tab: Historical Reports (Excel export download links) ───────────────

function HistoricalReportsTab({ C, ctx, versionRange, baselineVersionId, selectedMilestones }: any) {
  const base = `${API}/api/projects/${ctx.projectId}`;
  const rangeParams = `startVersion=${versionRange.startVersionId}&endVersion=${versionRange.endVersionId}`;
  const pairParams = `referenceVersion=${ctx.referenceId}&comparisonVersion=${ctx.comparisonId}`;
  const milestoneIdsParam = selectedMilestones.map((m: any) => m.id).join(",");

  const reports = [
    { label: "Executive Summary", href: `${base}/time-machine/export/executive-summary/?${rangeParams}${baselineVersionId ? `&baselineVersion=${baselineVersionId}` : ""}`, enabled: !!versionRange.startVersionId && !!versionRange.endVersionId },
    { label: "Milestone Evolution", href: `${base}/time-machine/export/milestone-evolution/?${rangeParams}&milestoneActivityIds=${milestoneIdsParam}${baselineVersionId ? `&baselineVersion=${baselineVersionId}` : ""}`, enabled: !!versionRange.startVersionId && milestoneIdsParam.length > 0 },
    { label: "Criticality & Float Trends", href: `${base}/time-machine/export/criticality-trend/?${rangeParams}`, enabled: !!versionRange.startVersionId && !!versionRange.endVersionId },
    { label: "Relationship Changes", href: `${base}/time-machine/export/relationship-changes/?${pairParams}`, enabled: !!ctx.referenceId && !!ctx.comparisonId && ctx.referenceId !== ctx.comparisonId },
    { label: "Calendar Changes", href: `${base}/time-machine/export/calendar-changes/?${pairParams}`, enabled: !!ctx.referenceId && !!ctx.comparisonId && ctx.referenceId !== ctx.comparisonId },
    { label: "WBS Changes", href: `${base}/time-machine/export/wbs-changes/?${pairParams}`, enabled: !!ctx.referenceId && !!ctx.comparisonId && ctx.referenceId !== ctx.comparisonId },
  ];

  return (
    <div>
      <div style={{ fontSize: 12, color: C.muted, marginBottom: 14 }}>
        Each report reuses the exact figures already shown in its corresponding tab — nothing is recalculated for export.
        Milestone Evolution requires milestones selected on that tab; Relationship/Calendar/WBS Changes require a Reference and Comparison version selected on the Two-Version Comparison tab.
      </div>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(220px,1fr))", gap: 10 }}>
        {reports.map(r => (
          <a key={r.label} href={r.enabled ? r.href : undefined}
            style={{
              display: "block", background: C.card, border: `1px solid ${C.border}`, borderRadius: 10, padding: 14,
              color: r.enabled ? C.text : C.muted2, fontWeight: 700, fontSize: 13, textDecoration: "none",
              cursor: r.enabled ? "pointer" : "default", opacity: r.enabled ? 1 : 0.5, boxShadow: r.enabled ? C.shadow : undefined,
            }}
            onClick={e => { if (!r.enabled) e.preventDefault(); }}>
            {r.label}
            <div style={{ fontSize: 10, color: C.muted, fontWeight: 400, marginTop: 4 }}>{r.enabled ? "Download .xlsx" : "Select the required versions first"}</div>
          </a>
        ))}
      </div>
    </div>
  );
}

type TimeMachineTab ="executiveOverview" | "comparison" | "milestoneEvolution" | "activityHistory" | "criticalityTrends" | "logicChanges" | "calendarChanges" | "wbsChanges" | "historicalReports";

const TABS: { key: TimeMachineTab; label: string }[] = [
  { key: "executiveOverview", label: "Executive Overview" },
  { key: "comparison", label: "Two-Version Comparison" },
  { key: "milestoneEvolution", label: "Milestone Evolution" },
  { key: "activityHistory", label: "Activity History" },
  { key: "criticalityTrends", label: "Criticality & Float Trends" },
  { key: "logicChanges", label: "Logic Changes" },
  { key: "calendarChanges", label: "Calendar Changes" },
  { key: "wbsChanges", label: "WBS Changes" },
  { key: "historicalReports", label: "Historical Reports" },
];

// Tabs that compare an explicit reference/comparison PAIR (same selector
// as Two-Version Comparison) rather than a multi-version START..END range.
const PAIR_BASED_TABS: TimeMachineTab[] = ["comparison", "logicChanges", "calendarChanges", "wbsChanges"];

export default function TimeMachine({
  initialProjectId, initialTab, initialActivityId, initialActivityName, initialMilestoneId, initialMilestoneName,
}: {
  initialProjectId?: string; initialTab?: TimeMachineTab;
  initialActivityId?: string; initialActivityName?: string;
  initialMilestoneId?: string; initialMilestoneName?: string;
} = {}) {
  const { tokens: C, mode } = useTheme();
  const ctx = useTimeMachineContext(initialProjectId);
  const [tab, setTab] = useState<TimeMachineTab>(initialTab || "comparison");
  const { data: summary, loading: summaryLoading, error: summaryError } = useTimeMachineSummary(ctx.projectId, ctx.referenceId, ctx.comparisonId);
  const { rows: milestoneRows, loading: milestonesLoading } = useMilestoneEvolution(ctx.projectId, ctx.referenceId, ctx.comparisonId);

  // ── Multi-version history tabs' own state (independent of the
  // Two-Version Comparison tab's reference/comparison pair) ──
  const versionRange = useVersionRange(ctx.versions);
  const [trendWbs, setTrendWbs] = useState("");
  const [trendArea, setTrendArea] = useState("");
  const { data: trendData, loading: trendLoading, error: trendError } = useVersionTrend(ctx.projectId, versionRange.startVersionId, versionRange.endVersionId, trendWbs, trendArea);

  const [selectedMilestones, setSelectedMilestones] = useState<{ id: string; name: string }[]>([]);
  const [visibleMilestoneIds, setVisibleMilestoneIds] = useState<Set<string>>(new Set());
  const [pickerWbs, setPickerWbs] = useState("");
  const [pickerArea, setPickerArea] = useState("");
  const [contractualOnly, setContractualOnly] = useState(false);
  const contractualIds = useContractualMilestoneIds(ctx.projectId);
  const [baselineVersionId, setBaselineVersionId] = useState("");
  const milestoneIds = useMemo(() => selectedMilestones.map(m => m.id), [selectedMilestones]);
  const { entries: milestoneEntries, loading: milestoneHistoryLoading, error: milestoneHistoryError } = useMilestoneHistory(ctx.projectId, versionRange.startVersionId, versionRange.endVersionId, milestoneIds, baselineVersionId);

  // Newly-added milestones default to visible — never silently hidden.
  useEffect(() => {
    setVisibleMilestoneIds(prev => {
      const next = new Set(prev);
      for (const m of selectedMilestones) next.add(m.id);
      return next;
    });
  }, [selectedMilestones]);

  const [selectedHistoryActivity, setSelectedHistoryActivity] = useState<{ id: string; name: string } | null>(
    initialActivityId ? { id: initialActivityId, name: initialActivityName || initialActivityId } : null,
  );
  const { data: activityHistoryData, loading: activityHistoryLoading, error: activityHistoryError } = useActivityHistory(ctx.projectId, versionRange.startVersionId, versionRange.endVersionId, selectedHistoryActivity?.id || "");

  // A cross-module navigation's own requested milestone (Phase 4C item
  // 6) is applied once the project context resolves — never re-applied
  // on a later re-render, so a user's own later milestone picks are
  // never silently overwritten.
  const appliedInitialMilestone = useRef(false);
  useEffect(() => {
    if (appliedInitialMilestone.current || !initialMilestoneId) return;
    if (initialProjectId && ctx.projectId !== initialProjectId) return;
    appliedInitialMilestone.current = true;
    setSelectedMilestones([{ id: initialMilestoneId, name: initialMilestoneName || initialMilestoneId }]);
  }, [ctx.projectId, initialMilestoneId, initialMilestoneName, initialProjectId]);

  const { data: relationshipData, loading: relationshipLoading, error: relationshipError } = useRelationshipChanges(ctx.projectId, ctx.referenceId, ctx.comparisonId);
  const { data: calendarChangesData, loading: calendarChangesLoading, error: calendarChangesError } = useCalendarChanges(ctx.projectId, ctx.referenceId, ctx.comparisonId);
  const { data: wbsChangesData, loading: wbsChangesLoading, error: wbsChangesError } = useWbsChanges(ctx.projectId, ctx.referenceId, ctx.comparisonId);
  const { data: executiveOverviewData, loading: executiveOverviewLoading, error: executiveOverviewError } = useExecutiveOverview(ctx.projectId, versionRange.startVersionId, versionRange.endVersionId, baselineVersionId);

  const trendChartRows = useMemo(() => trendData ? buildTrendChartRows(trendData.points) : [], [trendData]);
  const trendHasVerifiedLongestPath = trendData ? hasAnyVerifiedLongestPathCoverageInTrend(trendData.points) : false;
  // One row per version, one column per selected milestone's
  // baselineVarianceDays — all entries share the SAME version range, so
  // row index aligns 1:1 across them.
  const combinedChartRows = useMemo(() => {
    if (milestoneEntries.length === 0) return [];
    const rowCount = milestoneEntries[0].rows.length;
    const rows: any[] = [];
    for (let i = 0; i < rowCount; i++) {
      const base = milestoneEntries[0].rows[i];
      const row: any = { label: base.dataDate || base.versionLabel };
      for (const entry of milestoneEntries) {
        const r = entry.rows[i];
        row[entry.activityId] = r && r.present ? r.baselineVarianceDays : null;
      }
      rows.push(row);
    }
    return rows;
  }, [milestoneEntries]);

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
          Compare two schedule versions, or trace milestones, activities, criticality, and float across the project's full version history — always what the evidence shows, never more.
        </div>
      </div>

      {/* ── Tab bar ── */}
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

      {/* ── Context: project selector (shared across every tab) ── */}
      <div style={{ display: "flex", gap: 14, alignItems: "flex-end", marginBottom: 16, flexWrap: "wrap" }}>
        <div>
          <div style={{ fontSize: 10, color: C.muted, marginBottom: 3, textTransform: "uppercase" }}>Project</div>
          <select value={ctx.projectId} onChange={e => ctx.setProjectId(e.target.value)} style={selectStyle}>
            <option value="">Select a project…</option>
            {ctx.projects.map((p: any) => <option key={p.id} value={p.id}>{p.name} ({p.versionCount})</option>)}
          </select>
        </div>
        {PAIR_BASED_TABS.includes(tab) && ctx.projectId && ctx.versions.length > 0 && (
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
        {!PAIR_BASED_TABS.includes(tab) && ctx.projectId && ctx.versions.length > 1 && (
          <VersionRangePicker C={C} versions={ctx.versions} startVersionId={versionRange.startVersionId} endVersionId={versionRange.endVersionId}
            onChangeStart={versionRange.setStartVersionId} onChangeEnd={versionRange.setEndVersionId} selectStyle={selectStyle} />
        )}
      </div>

      {!ctx.projectId && (
        <div style={{ textAlign: "center", color: C.muted, padding: 40, background: C.panel, border: `1px solid ${C.border}`, borderRadius: 10 }}>
          Select a project above to begin.
        </div>
      )}
      {ctx.projectId && !PAIR_BASED_TABS.includes(tab) && ctx.versions.length < 2 && (
        <div style={{ textAlign: "center", color: C.muted, padding: 40, background: C.panel, border: `1px solid ${C.border}`, borderRadius: 10 }}>
          This project needs at least two schedule versions for historical analysis.
        </div>
      )}

      {tab === "milestoneEvolution" && ctx.projectId && ctx.versions.length > 1 && (
        <MilestoneEvolutionTab C={C} mode={mode} selectStyle={selectStyle} ctx={ctx} versionRange={versionRange}
          selectedMilestones={selectedMilestones} setSelectedMilestones={setSelectedMilestones}
          visibleMilestoneIds={visibleMilestoneIds} setVisibleMilestoneIds={setVisibleMilestoneIds}
          pickerWbs={pickerWbs} setPickerWbs={setPickerWbs} pickerArea={pickerArea} setPickerArea={setPickerArea}
          contractualOnly={contractualOnly} setContractualOnly={setContractualOnly} contractualIds={contractualIds}
          baselineVersionId={baselineVersionId} setBaselineVersionId={setBaselineVersionId}
          milestoneEntries={milestoneEntries} milestoneHistoryLoading={milestoneHistoryLoading} milestoneHistoryError={milestoneHistoryError}
          combinedChartRows={combinedChartRows} />
      )}

      {tab === "activityHistory" && ctx.projectId && ctx.versions.length > 1 && (
        <ActivityHistoryTab C={C} ctx={ctx} versionRange={versionRange}
          selectedHistoryActivity={selectedHistoryActivity} setSelectedHistoryActivity={setSelectedHistoryActivity}
          activityHistoryData={activityHistoryData} activityHistoryLoading={activityHistoryLoading} activityHistoryError={activityHistoryError} />
      )}

      {tab === "criticalityTrends" && ctx.projectId && ctx.versions.length > 1 && (
        <CriticalityTrendsTab C={C} mode={mode} selectStyle={selectStyle}
          trendWbs={trendWbs} setTrendWbs={setTrendWbs} trendArea={trendArea} setTrendArea={setTrendArea}
          trendData={trendData} trendLoading={trendLoading} trendError={trendError}
          trendChartRows={trendChartRows} trendHasVerifiedLongestPath={trendHasVerifiedLongestPath} />
      )}

      {tab === "logicChanges" && ctx.projectId && ctx.referenceId !== ctx.comparisonId && (
        <LogicChangesTab C={C} data={relationshipData} loading={relationshipLoading} error={relationshipError} />
      )}
      {tab === "calendarChanges" && ctx.projectId && ctx.referenceId !== ctx.comparisonId && (
        <CalendarChangesTab C={C} data={calendarChangesData} loading={calendarChangesLoading} error={calendarChangesError} />
      )}
      {tab === "wbsChanges" && ctx.projectId && ctx.referenceId !== ctx.comparisonId && (
        <WbsChangesTab C={C} data={wbsChangesData} loading={wbsChangesLoading} error={wbsChangesError} />
      )}
      {PAIR_BASED_TABS.includes(tab) && tab !== "comparison" && ctx.projectId && ctx.referenceId === ctx.comparisonId && ctx.versions.length > 1 && (
        <div style={{ color: C.amber, padding: 12 }}>Reference and Comparison must be different versions.</div>
      )}

      {tab === "executiveOverview" && ctx.projectId && ctx.versions.length > 1 && (
        <ExecutiveOverviewTab C={C} selectStyle={selectStyle} ctx={ctx} baselineVersionId={baselineVersionId} setBaselineVersionId={setBaselineVersionId}
          data={executiveOverviewData} loading={executiveOverviewLoading} error={executiveOverviewError} />
      )}

      {tab === "historicalReports" && ctx.projectId && (
        <HistoricalReportsTab C={C} ctx={ctx} versionRange={versionRange} baselineVersionId={baselineVersionId} selectedMilestones={selectedMilestones} />
      )}

      {tab === "comparison" && ctx.projectId && ctx.referenceId === ctx.comparisonId && ctx.versions.length > 1 && (
        <div style={{ color: C.amber, padding: 12 }}>Reference and Comparison must be different versions.</div>
      )}
      {tab === "comparison" && summaryLoading && <div style={{ color: C.gold, padding: 12 }}>Comparing versions…</div>}
      {tab === "comparison" && summaryError && <div style={{ color: C.criticalOnly, padding: 12 }}>{summaryError}</div>}

      {tab === "comparison" && summary && (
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
