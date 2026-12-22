// ScheduleIQ 2.0 — AI Project Controls Command Center. The default
// authenticated landing page: an executive overview (real numbers from
// the existing field-dashboard-summary/schedule-quality-gate endpoints —
// nothing here recalculates anything) plus navigation cards into the
// eight planned modules. Schedule Quality, Critical Path, and Field &
// Manpower are existing panels inside the Field Dashboard, opened here
// with a deep-link hint to land already expanded; Time Machine,
// Recovery Simulator, and Predictive Delay Radar are their own
// dedicated pages (Phase 2D, Phase 3B, and Phase 4 respectively).
// Every remaining card is explicitly "Coming Soon"
// with no placeholder numbers, per the ScheduleIQ 2.0 directive's own
// rule: never present a future module as if it already has verified
// data behind it.
import { useEffect, useState, type ReactNode } from "react";
import { sfetch } from "./projectScope";
import { formatDataDate, versionSelectLabel } from "./dateFormat";
import { useProjectsAndVersions } from "./FieldDashboard";
import { useTheme, type ThemeTokens } from "./theme";

const API = "";

// ── Module icons — professional inline SVG, no emoji (ScheduleIQ 2.0 §3) ──
function Icon({ children }: { children: ReactNode }) {
  return <svg width="22" height="22" viewBox="0 0 24 24" fill="none">{children}</svg>;
}
const ICONS: Record<string, ReactNode> = {
  quality: <Icon><path d="M12 3l7 3v5c0 5-3.5 8-7 9-3.5-1-7-4-7-9V6l7-3z" stroke="currentColor" strokeWidth="1.6" strokeLinejoin="round" /><path d="M9 12l2 2 4-4" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" /></Icon>,
  criticalPath: <Icon><circle cx="5" cy="6" r="2" stroke="currentColor" strokeWidth="1.6" /><circle cx="12" cy="18" r="2" stroke="currentColor" strokeWidth="1.6" /><circle cx="19" cy="6" r="2" stroke="currentColor" strokeWidth="1.6" /><path d="M7 7l3.5 9M17 7l-3.5 9" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" /></Icon>,
  fieldManpower: <Icon><circle cx="9" cy="7" r="2.3" stroke="currentColor" strokeWidth="1.6" /><circle cx="17" cy="8" r="1.8" stroke="currentColor" strokeWidth="1.6" /><path d="M3.5 19c0-3 2.5-5 5.5-5s5.5 2 5.5 5" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" /><path d="M15 15c2.3.3 4 2 4 4.5" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" /></Icon>,
  timeMachine: <Icon><circle cx="12" cy="12" r="8" stroke="currentColor" strokeWidth="1.6" /><path d="M12 8v4l3 2" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" /></Icon>,
  recoverySimulator: <Icon><path d="M14.7 6.3a4 4 0 00-5.4 5.4L4 17l1.5 1.5 5.3-5.3a4 4 0 005.4-5.4l-2.1 2.1-1.8-.5-.5-1.8 2.1-2.1z" stroke="currentColor" strokeWidth="1.5" strokeLinejoin="round" /></Icon>,
  delayRadar: <Icon><circle cx="12" cy="12" r="1.6" fill="currentColor" /><path d="M12 12a5 5 0 00-5 5M12 12a8.5 8.5 0 00-8.5 8.5M12 12a5 5 0 015-5" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" /><path d="M12 3v3M21 12h-3" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" /></Icon>,
  aiCopilot: <Icon><path d="M12 3l1.8 4.2L18 9l-4.2 1.8L12 15l-1.8-4.2L6 9l4.2-1.8L12 3z" stroke="currentColor" strokeWidth="1.4" strokeLinejoin="round" /><path d="M18 15l.9 2.1L21 18l-2.1.9L18 21l-.9-2.1L15 18l2.1-.9L18 15z" stroke="currentColor" strokeWidth="1.2" strokeLinejoin="round" /></Icon>,
  decisionMemory: <Icon><rect x="4" y="7" width="16" height="13" rx="1.5" stroke="currentColor" strokeWidth="1.6" /><path d="M4 11h16M9 7V5a1 1 0 011-1h4a1 1 0 011 1v2" stroke="currentColor" strokeWidth="1.6" strokeLinejoin="round" /></Icon>,
};

function useCommandCenterOverview(projectId: string, versionId: string) {
  const [summary, setSummary] = useState<any>(null);
  const [quality, setQuality] = useState<any>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!projectId || !versionId) { setSummary(null); setQuality(null); return; }
    setLoading(true); setError(null);
    Promise.all([
      sfetch(`${API}/api/projects/${projectId}/field-dashboard-summary/?currentVersion=${versionId}`)
        .then(async r => { const t = await r.text(); if (!r.ok) throw new Error(t); return JSON.parse(t); }),
      sfetch(`${API}/api/projects/${projectId}/schedule-quality-gate/?currentVersion=${versionId}`)
        .then(async r => { const t = await r.text(); if (!r.ok) throw new Error(t); return JSON.parse(t); }),
    ]).then(([s, q]) => { setSummary(s); setQuality(q); })
      .catch((e: any) => setError(e.message || String(e)))
      .finally(() => setLoading(false));
  }, [projectId, versionId]);

  return { summary, quality, loading, error };
}

type ExpandPanel = "quality" | "explorer" | "weekly";
type ModuleCard = {
  id: string; title: string; description: string;
  status: "live" | "comingSoon"; navView?: string; expandPanel?: ExpandPanel;
};

const MODULES: ModuleCard[] = [
  { id: "quality", title: "Schedule Quality", status: "live", navView: "fieldDashboard", expandPanel: "quality",
    description: "DCMA-style checks — logic, float, constraints, durations, calendars, WBS, relationship integrity." },
  { id: "criticalPath", title: "Critical Path", status: "live", navView: "fieldDashboard", expandPanel: "explorer",
    description: "Unified Critical & Longest Path Schedule Explorer with hierarchical WBS filtering." },
  { id: "fieldManpower", title: "Field & Manpower", status: "live", navView: "fieldDashboard", expandPanel: "weekly",
    description: "Weekly field reports, manpower, and production tracking against forecast." },
  { id: "timeMachine", title: "Time Machine", status: "live", navView: "timeMachine",
    description: "Compare any two schedule versions — movement, criticality transitions, milestone evolution, evidence." },
  { id: "recoverySimulator", title: "Recovery Simulator", status: "live", navView: "recoverySimulator",
    description: "What-if recovery scenarios on a ScheduleIQ Scenario Calculation CPM engine, without touching the official schedule. Limited-confidence results are clearly disclosed." },
  { id: "delayRadar", title: "Delay Radar", status: "live", navView: "delayRadar",
    description: "Early-warning indicators from float consumption, update history, and field productivity." },
  { id: "aiCopilot", title: "AI Copilot", status: "live", navView: "aiCopilot",
    description: "Natural-language Q&A grounded in your actual, authorized schedule data. External AI processing is off by default until explicitly authorized." },
  { id: "decisionMemory", title: "Decision Memory", status: "comingSoon",
    description: "Track proposed recovery actions against predicted vs. actual outcomes." },
];

function KpiTile({ label, value, color, C }: { label: string; value: string; color: string; C: ThemeTokens }) {
  return (
    <div style={{ background: C.card, border: `1px solid ${C.border}`, borderRadius: 10, padding: "12px 14px", boxShadow: C.shadow }}>
      <div style={{ fontSize: 10, color: C.muted, textTransform: "uppercase", letterSpacing: "0.04em", marginBottom: 4 }}>{label}</div>
      <div style={{ fontSize: 16, fontWeight: 800, color }}>{value}</div>
    </div>
  );
}

function ModuleCardTile({ module, disabled, onOpen, C }: { module: ModuleCard; disabled: boolean; onOpen: () => void; C: ThemeTokens }) {
  const isLive = module.status === "live";
  const clickable = isLive && !disabled;
  // Coming Soon cards stay fully legible in both themes — differentiated
  // from live cards by border/badge/icon color, never by crushing opacity.
  const iconColor = isLive ? C.gold : C.muted;
  const titleColor = isLive ? C.text : C.muted;
  return (
    <div
      onClick={clickable ? onOpen : undefined}
      style={{
        background: C.card, border: `1.5px solid ${isLive ? C.gold + "70" : C.border}`, borderRadius: 12, padding: "18px 20px",
        cursor: clickable ? "pointer" : "default",
        boxShadow: isLive ? C.shadow : "none",
        transition: "transform 0.12s, box-shadow 0.12s, border-color 0.12s",
      }}
      onMouseEnter={clickable ? (e: any) => { e.currentTarget.style.transform = "translateY(-3px)"; e.currentTarget.style.boxShadow = `0 10px 24px rgba(0,0,0,0.18)`; e.currentTarget.style.borderColor = C.gold; } : undefined}
      onMouseLeave={clickable ? (e: any) => { e.currentTarget.style.transform = "none"; e.currentTarget.style.boxShadow = C.shadow; e.currentTarget.style.borderColor = C.gold + "70"; } : undefined}
    >
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 12 }}>
        <div style={{ color: iconColor, display: "flex" }}>{ICONS[module.id]}</div>
        {isLive ? (
          <span style={{ fontSize: 10, fontWeight: 700, color: C.healthy, background: `${C.healthy}1c`, border: `1px solid ${C.healthy}50`, borderRadius: 5, padding: "2px 8px", whiteSpace: "nowrap" }}>● Live</span>
        ) : (
          <span style={{ fontSize: 10, fontWeight: 700, color: C.text, background: C.panel, border: `1px solid ${C.border}`, borderRadius: 5, padding: "2px 8px", whiteSpace: "nowrap" }}>Coming Soon</span>
        )}
      </div>
      <div style={{ fontSize: 14, fontWeight: 800, color: titleColor, marginBottom: 6 }}>{module.title}</div>
      <div style={{ fontSize: 11, color: C.muted, lineHeight: 1.45, minHeight: 32 }}>{module.description}</div>
      {isLive && disabled && <div style={{ fontSize: 10, color: C.muted2, marginTop: 8, fontStyle: "italic" }}>Select a project above to open</div>}
    </div>
  );
}

export default function CommandCenter({ onNavigate }: {
  onNavigate: (view: string, projectId: string, versionId: string, expandPanel?: ExpandPanel) => void;
}) {
  const { tokens: C, mode } = useTheme();
  const ctx = useProjectsAndVersions();
  const { summary, quality, loading, error } = useCommandCenterOverview(ctx.projectId, ctx.versionId);

  const scheduleHealth = summary?.scheduleHealth;
  const criticalCount = scheduleHealth?.available ? scheduleHealth.criticalCount : null;
  const dataDate = summary?.context?.currentDataDate;
  const versionLabel = summary?.context?.currentVersionLabel;
  const qualityRedCount = Array.isArray(quality?.findings) ? quality.findings.filter((f: any) => f.severity === "RED").length : null;
  const qualityScore = typeof quality?.overall_score === "number" ? quality.overall_score : null;

  // Native <select> popups are OS-rendered in some browsers regardless of
  // CSS — this hint makes Chromium/Firefox render them in the matching
  // theme instead of always-light, closing most of the remaining gap.
  const selectStyle: any = { background: C.card, border: `1px solid ${C.border}`, borderRadius: 7, padding: "7px 12px", fontSize: 13, fontFamily: "inherit", color: C.text, minWidth: 240, colorScheme: mode };

  return (
    // Full-bleed: cancels the shared layout's fixed 22px page padding on
    // every side and repaints it in the current theme, so Dark Mode never
    // leaves a light gutter around the Command Center (ScheduleIQ 2.0 §2).
    <div style={{ background: C.bg, margin: -22, padding: 22, minHeight: "calc(100vh - 140px)" }}>
      <div style={{ marginBottom: 18 }}>
        <div style={{ fontSize: 24, fontWeight: 900, color: C.text, letterSpacing: "-0.01em" }}>
          Schedule<span style={{ color: C.gold }}>IQ</span> 2.0 <span style={{ color: C.muted, fontWeight: 600, fontSize: 16 }}>— AI Project Controls Command Center</span>
        </div>
        <div style={{ fontSize: 12, color: C.muted, marginTop: 2 }}>Executive overview, schedule quality, and project-controls modules in one place.</div>
      </div>

      <div style={{ display: "flex", gap: 14, alignItems: "flex-end", marginBottom: 10, flexWrap: "wrap" }}>
        <div>
          <div style={{ fontSize: 10, color: C.muted, marginBottom: 3, textTransform: "uppercase" }}>Project (database-backed)</div>
          <select value={ctx.projectId} onChange={e => ctx.setProjectId(e.target.value)} style={selectStyle}>
            <option value="">Select a project…</option>
            {ctx.projects.map((p: any) => <option key={p.id} value={p.id}>{p.name} ({p.versionCount})</option>)}
          </select>
        </div>
        {ctx.projectId && ctx.versions.length > 0 && (
          <div>
            <div style={{ fontSize: 10, color: C.muted, marginBottom: 3, textTransform: "uppercase" }}>Schedule Version</div>
            <select value={ctx.versionId} onChange={e => ctx.setVersionId(e.target.value)} style={selectStyle}>
              {ctx.versions.map((v: any) => <option key={v.id} value={v.id}>{versionSelectLabel(v)}</option>)}
            </select>
          </div>
        )}
        {ctx.projectId && (
          <div style={{ fontSize: 10, fontWeight: 700, color: C.muted, background: C.panel, border: `1px solid ${C.border}`, borderRadius: 7, padding: "7px 12px" }}>
            Analysis Mode: <span style={{ color: C.healthy }}>Current</span> (this project's live current schedule version — never the legacy session Data Date shown elsewhere)
          </div>
        )}
      </div>

      {!ctx.projectId && (
        <div style={{ textAlign: "center", color: C.muted, padding: 40, background: C.panel, border: `1px solid ${C.border}`, borderRadius: 10, marginBottom: 24 }}>
          Select a project above to see its executive overview.
        </div>
      )}
      {ctx.projectId && loading && <div style={{ color: C.gold, padding: 12 }}>Loading executive overview…</div>}
      {ctx.projectId && error && <div style={{ color: C.criticalOnly, padding: 12 }}>{error}</div>}

      {ctx.projectId && !loading && !error && summary && (
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(160px,1fr))", gap: 10, margin: "18px 0 24px" }}>
          <KpiTile C={C} label="Data Date" value={dataDate ? formatDataDate(dataDate) : "—"} color={C.text} />
          <KpiTile C={C} label="Latest Update" value={versionLabel || "—"} color={C.text} />
          <KpiTile C={C} label="Critical Activities" value={criticalCount != null ? criticalCount.toLocaleString() : "Unavailable"} color={criticalCount ? C.criticalOnly : C.healthy} />
          <KpiTile C={C} label="Schedule Quality Score" value={qualityScore != null ? qualityScore.toFixed(0) : "Unavailable"} color={qualityScore != null ? (qualityScore >= 85 ? C.healthy : qualityScore >= 60 ? C.amber : C.criticalOnly) : C.muted2} />
          <KpiTile C={C} label="Quality Alerts (Critical)" value={qualityRedCount != null ? String(qualityRedCount) : "Unavailable"} color={qualityRedCount ? C.criticalOnly : C.healthy} />
        </div>
      )}

      <div style={{ fontSize: 13, fontWeight: 800, color: C.text, marginBottom: 10 }}>Modules</div>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(210px,1fr))", gap: 14 }}>
        {MODULES.map(m => (
          <ModuleCardTile key={m.id} module={m} disabled={!ctx.projectId} C={C}
            onOpen={() => { if (m.navView) onNavigate(m.navView, ctx.projectId, ctx.versionId, m.expandPanel); }} />
        ))}
      </div>
    </div>
  );
}
