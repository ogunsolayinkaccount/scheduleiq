// AI Project Controls Copilot — ScheduleIQ 2.0 Phase 5A foundation.
// A presentation layer only — every evidence item, score, date, and
// deterministic summary here is computed server-side (copilot_evidence.py,
// reusing the EXISTING Quality Gate/Delay Radar/Time Machine engines,
// never a duplicate calculation). "ScheduleIQ calculates; AI interprets
// and explains" — this page never lets the AI invent a number; every
// AI-generated claim must cite a real evidenceId, and a fabricated one
// is stripped server-side (rejectedEvidenceReferences below). External
// AI processing is fail-closed by design — this page always shows the
// deterministic, evidence-backed summary even when no provider is
// configured or this project isn't explicitly authorized for external
// AI processing.
import { useState } from "react";
import { sfetch } from "./projectScope";
import { versionSelectLabel } from "./dateFormat";
import { useTheme, type ThemeTokens } from "./theme";
import { useEffect } from "react";
import { formatConfidenceLabel, evidenceNavigationTarget, summarizeRejectedClaimReasons, humanizeSectionKey, formatSectionAsText, formatStructuredReportAsText } from "./aiCopilotFormat";

const API = "";

const SUGGESTED_QUESTIONS = [
  "What should management prioritize this week?",
  "How is our schedule quality gate looking?",
  "Which milestones have deteriorated over the last four updates?",
  "What is driving the current project completion forecast?",
  "Which activities are threatening the next milestone?",
  "Give me the weekly project controls briefing.",
];

function useCopilotContext() {
  const [projects, setProjects] = useState<any[]>([]);
  const [projectId, setProjectId] = useState("");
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
      const current = vs.find((v: any) => v.role === "CURRENT");
      setVersionId(current?.id || vs[0]?.id || "");
    }).catch(() => { if (!cancelled) setVersions([]); });
    return () => { cancelled = true; };
  }, [projectId]);

  const onSetProjectId = (id: string) => { setProjectId(id); setVersions([]); setVersionId(""); };
  return { projects, projectId, setProjectId: onSetProjectId, versions, versionId, setVersionId };
}

export type AICopilotNavProps = {
  onNavigateToTimeMachine?: (projectId: string, tab?: string, activityId?: string, milestoneId?: string) => void;
  onNavigateToFieldPanel?: (projectId: string, versionId: string, panel: "quality" | "explorer" | "weekly") => void;
  onNavigateToRiskRegister?: (projectId: string, versionId?: string) => void;
};

function EvidenceCard({ C, item, projectId, nav }: { C: ThemeTokens; item: any; projectId: string } & { nav: AICopilotNavProps }) {
  const target = evidenceNavigationTarget(item);
  const navigate = () => {
    if (!target || !nav.onNavigateToTimeMachine) return;
    if (target.destination === "timeMachineMilestone") {
      nav.onNavigateToTimeMachine(projectId, "milestoneEvolution", undefined, target.activityOrMilestoneId);
    } else {
      nav.onNavigateToTimeMachine(projectId, "activityHistory", target.activityOrMilestoneId);
    }
  };
  return (
    <div style={{ background: C.card, border: `1px solid ${C.border}`, borderRadius: 8, padding: "10px 12px", fontSize: 12 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 8 }}>
        <div>
          <span style={{ fontFamily: "monospace", color: C.gold, fontSize: 10 }}>{item.evidenceId}</span>
          <div style={{ fontWeight: 700, color: C.text, marginTop: 2 }}>{item.metricName}: {String(item.metricValue)}{item.unit ? ` ${item.unit}` : ""}</div>
        </div>
        {target && nav.onNavigateToTimeMachine && (
          <button onClick={navigate} style={{ background: "transparent", border: `1px solid ${C.border}`, borderRadius: 5, padding: "2px 7px", fontSize: 10, color: C.text, cursor: "pointer", whiteSpace: "nowrap" }}>
            Investigate
          </button>
        )}
      </div>
      <div style={{ fontSize: 10, color: item.confidence === "INFERRED_RISK_INDICATOR" ? C.amber : C.muted, marginTop: 4 }}>
        {formatConfidenceLabel(item.confidence)}
      </div>
      {item.limitations && <div style={{ fontSize: 10, color: C.muted2, marginTop: 4, fontStyle: "italic" }}>{item.limitations}</div>}
    </div>
  );
}

function SectionBlock({ C, sectionKey, section }: { C: ThemeTokens; sectionKey: string; section: any }) {
  const [copied, setCopied] = useState(false);
  const copySection = () => {
    navigator.clipboard?.writeText(formatSectionAsText(sectionKey, section)).then(() => { setCopied(true); setTimeout(() => setCopied(false), 1500); });
  };
  const title = humanizeSectionKey(sectionKey);
  return (
    <div style={{ borderBottom: `1px solid ${C.border}`, padding: "10px 0" }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 4 }}>
        <div style={{ fontSize: 12, fontWeight: 700, color: C.text }}>{title}</div>
        <button onClick={copySection} style={{ background: "transparent", border: `1px solid ${C.border}`, borderRadius: 5, padding: "2px 8px", fontSize: 10, color: C.muted, cursor: "pointer" }}>
          {copied ? "Copied" : "Copy"}
        </button>
      </div>
      {section?.text && <div style={{ fontSize: 12, color: C.text }}>{section.text}</div>}
      {section?.available === false && <div style={{ fontSize: 12, color: C.muted, fontStyle: "italic" }}>Unavailable: {section.reason || "No evidence was available."}</div>}
      {Array.isArray(section?.findings) && section.findings.length > 0 && (
        <ul style={{ margin: 0, paddingLeft: 18, fontSize: 12, color: C.text }}>{section.findings.map((f: string, i: number) => <li key={i}>{f}</li>)}</ul>
      )}
      {(section?.project || section?.version) && (
        <div style={{ fontSize: 12, color: C.text }}>
          {section.project?.name && <span>Project: {section.project.name}  </span>}
          {section.version?.dataDate && <span>Data Date: {section.version.dataDate}</span>}
        </div>
      )}
    </div>
  );
}

function StructuredReportView({ C, report }: { C: ThemeTokens; report: any }) {
  const [copiedAll, setCopiedAll] = useState(false);
  const copyAll = () => {
    navigator.clipboard?.writeText(formatStructuredReportAsText(report)).then(() => { setCopiedAll(true); setTimeout(() => setCopiedAll(false), 1500); });
  };
  return (
    <div style={{ background: C.card, border: `1px solid ${C.border}`, borderRadius: 10, padding: "14px 18px", marginBottom: 16 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 10 }}>
        <div style={{ fontSize: 15, fontWeight: 800, color: C.text }}>
          {report.reportType === "EXECUTIVE_BRIEFING" ? "Weekly Executive Briefing" : "Weekly Schedule Narrative"}
        </div>
        <div style={{ display: "flex", gap: 6 }}>
          <button onClick={copyAll} style={{ background: C.gold, border: "none", borderRadius: 7, padding: "5px 12px", fontSize: 11, fontWeight: 700, color: "#1c1410", cursor: "pointer" }}>
            {copiedAll ? "Copied Report" : "Copy Full Report"}
          </button>
          <button onClick={() => window.print()} style={{ background: "transparent", border: `1px solid ${C.border}`, borderRadius: 7, padding: "5px 12px", fontSize: 11, color: C.muted, cursor: "pointer" }}>
            Print
          </button>
        </div>
      </div>
      {Object.entries(report.sections || {}).map(([key, section]: [string, any]) => (
        <SectionBlock key={key} C={C} sectionKey={key} section={section} />
      ))}
    </div>
  );
}

export default function AICopilot({ onNavigateToTimeMachine, onNavigateToFieldPanel, onNavigateToRiskRegister }: AICopilotNavProps = {}) {
  const { tokens: C, mode } = useTheme();
  const ctx = useCopilotContext();
  const [question, setQuestion] = useState("");
  const [result, setResult] = useState<any>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [showEvidence, setShowEvidence] = useState(false);
  // Phase 5C item 9 — bounded, CLIENT-managed conversation context: the
  // server never stores this between requests (see views.py's own
  // docstring) — this component is the ONLY place it lives, and it is
  // dropped entirely (never resent) the moment the project/version
  // changes or "New Conversation" is clicked, so a follow-up can never
  // silently reach across a topic change.
  const [conversationContext, setConversationContext] = useState<any>(null);
  const [history, setHistory] = useState<{ question: string; answer: string }[]>([]);

  const selectStyle: any = { background: C.card, border: `1px solid ${C.border}`, borderRadius: 7, padding: "7px 12px", fontSize: 13, fontFamily: "inherit", color: C.text, minWidth: 220, colorScheme: mode };

  const resetConversation = () => { setConversationContext(null); setHistory([]); setResult(null); };

  // A project/version change is a topic change — never carry a prior
  // conversation's entity/intent focus across it.
  useEffect(() => { resetConversation(); }, [ctx.projectId, ctx.versionId]);

  const ask = (q: string) => {
    if (!ctx.projectId || !ctx.versionId || !q.trim()) return;
    setLoading(true); setError(null); setResult(null);
    sfetch(`${API}/api/projects/${ctx.projectId}/copilot/`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question: q, version: ctx.versionId, conversationContext }),
    }).then(async r => {
      const t = await r.text();
      if (r.status === 429) {
        const j = JSON.parse(t);
        const seconds = j.rateLimit?.windowSeconds;
        throw new Error(`You're asking questions faster than this project's limit allows (${j.rateLimit?.limit ?? "a few"} per ${seconds ? `${seconds}s` : "minute"}). Please wait a moment and try again.`);
      }
      if (!r.ok) throw new Error(t);
      return JSON.parse(t);
    })
      .then((body: any) => {
        setResult(body);
        setConversationContext(body.conversationContext || null);
        const answerSummary = body.aiGenerated ? body.answer : (body.deterministicSummary?.keyFindings?.[0] || "(deterministic summary — see evidence below)");
        setHistory(h => [...h, { question: q, answer: answerSummary }]);
      })
      .catch((e: any) => setError(e.message || String(e))).finally(() => setLoading(false));
  };

  const nav: AICopilotNavProps = { onNavigateToTimeMachine, onNavigateToFieldPanel, onNavigateToRiskRegister };

  return (
    <div style={{ background: C.bg, margin: -22, padding: 22, minHeight: "calc(100vh - 140px)" }}>
      <div style={{ marginBottom: 16 }}>
        <div style={{ fontSize: 24, fontWeight: 900, color: C.text, letterSpacing: "-0.01em" }}>
          AI Project Controls <span style={{ color: C.gold }}>Copilot</span>
        </div>
        <div style={{ fontSize: 12, color: C.muted, marginTop: 2 }}>
          ScheduleIQ calculates; the Copilot interprets and explains. Every answer is grounded in evidence from your project's own existing analytical engines — never an invented number.
        </div>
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
            <div style={{ fontSize: 10, color: C.muted, marginBottom: 3, textTransform: "uppercase" }}>Schedule Version</div>
            <select value={ctx.versionId} onChange={e => ctx.setVersionId(e.target.value)} style={selectStyle}>
              {ctx.versions.map((v: any) => <option key={v.id} value={v.id}>{versionSelectLabel(v)}</option>)}
            </select>
          </div>
        )}
      </div>

      {!ctx.projectId && (
        <div style={{ textAlign: "center", color: C.muted, padding: 40, background: C.panel, border: `1px solid ${C.border}`, borderRadius: 10 }}>
          Select a project and schedule version above to begin.
        </div>
      )}

      {ctx.projectId && ctx.versionId && (
        <>
          {history.length > 0 && (
            <div style={{ marginBottom: 12 }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 6 }}>
                <div style={{ fontSize: 10, fontWeight: 700, color: C.muted, textTransform: "uppercase" }}>This Conversation</div>
                <button onClick={resetConversation} style={{ background: "transparent", border: `1px solid ${C.border}`, borderRadius: 7, padding: "4px 10px", fontSize: 11, color: C.muted, cursor: "pointer" }}>
                  New Conversation
                </button>
              </div>
              {history.slice(0, -1).map((h, i) => (
                <div key={i} style={{ fontSize: 11, color: C.muted, marginBottom: 6, paddingLeft: 10, borderLeft: `2px solid ${C.border}` }}>
                  <div style={{ fontWeight: 700, color: C.text }}>{h.question}</div>
                  <div>{h.answer}</div>
                </div>
              ))}
            </div>
          )}
          <div style={{ display: "flex", gap: 8, marginBottom: 10 }}>
            <input value={question} onChange={e => setQuestion(e.target.value)}
              onKeyDown={e => { if (e.key === "Enter") ask(question); }}
              placeholder={history.length > 0 ? "Ask a follow-up…" : "Ask a project controls question…"}
              style={{ flex: 1, background: C.card, border: `1px solid ${C.border}`, borderRadius: 7, padding: "9px 12px", fontSize: 13, fontFamily: "inherit", color: C.text }} />
            <button onClick={() => { ask(question); setQuestion(""); }} disabled={loading || !question.trim()}
              style={{ background: C.gold, border: "none", borderRadius: 7, padding: "9px 18px", fontSize: 13, fontWeight: 700, color: "#1c1410", cursor: loading ? "default" : "pointer", opacity: loading ? 0.6 : 1 }}>
              Ask
            </button>
          </div>

          <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginBottom: 20 }}>
            {SUGGESTED_QUESTIONS.map(q => (
              <button key={q} onClick={() => { setQuestion(q); ask(q); }}
                style={{ background: "transparent", border: `1px solid ${C.border}`, borderRadius: 14, padding: "5px 12px", fontSize: 11, color: C.muted, cursor: "pointer" }}>
                {q}
              </button>
            ))}
          </div>

          {loading && <div style={{ color: C.gold, padding: 12 }}>Gathering evidence from your project's analytical engines…</div>}
          {error && <div style={{ color: C.criticalOnly, padding: 12 }}>{error}</div>}

          {result && (
            <div>
              {!result.configured && (
                <div style={{ background: `${C.amber}18`, border: `1px solid ${C.amber}60`, borderRadius: 8, padding: "10px 14px", marginBottom: 16, fontSize: 12, color: C.text }}>
                  <div style={{ fontWeight: 700, marginBottom: 2 }}>External AI processing is not active</div>
                  {result.externalAiAuthorization?.reason || "AI analysis is not configured."} The deterministic summary below is computed entirely from ScheduleIQ's own engines — no project data has left this application.
                </div>
              )}
              {result.configured && !result.aiGenerated && (
                <div style={{ background: `${C.amber}18`, border: `1px solid ${C.amber}60`, borderRadius: 8, padding: "10px 14px", marginBottom: 16, fontSize: 12, color: C.text }}>
                  The AI provider could not complete this request ({result.error || "unknown error"}) — showing the deterministic summary instead.
                </div>
              )}

              {result.structuredReport && <StructuredReportView C={C} report={result.structuredReport} />}

              <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 10 }}>
                <span style={{ fontSize: 10, fontWeight: 700, padding: "3px 9px", borderRadius: 12, background: result.aiGenerated ? `${C.gold}30` : `${C.muted}20`, color: result.aiGenerated ? C.gold : C.muted }}>
                  {result.aiGenerated ? "AI-GENERATED EXPLANATION" : "DETERMINISTIC SUMMARY"}
                </span>
                <span style={{ fontSize: 11, color: C.muted }}>{result.intentLabel}</span>
              </div>

              {result.aiGenerated ? (
                <div style={{ background: C.card, border: `1px solid ${C.border}`, borderRadius: 10, padding: "14px 18px", marginBottom: 16 }}>
                  <div style={{ fontSize: 14, color: C.text, marginBottom: 10 }}>{result.answer}</div>
                  {result.keyFindings?.length > 0 && (
                    <>
                      <div style={{ fontSize: 10, fontWeight: 700, color: C.muted, textTransform: "uppercase", marginTop: 10, marginBottom: 4 }}>Key Findings</div>
                      <ul style={{ margin: 0, paddingLeft: 18, fontSize: 12, color: C.text }}>{result.keyFindings.map((f: string, i: number) => <li key={i}>{f}</li>)}</ul>
                    </>
                  )}
                  {result.limitations?.length > 0 && (
                    <>
                      <div style={{ fontSize: 10, fontWeight: 700, color: C.muted, textTransform: "uppercase", marginTop: 10, marginBottom: 4 }}>Limitations</div>
                      <ul style={{ margin: 0, paddingLeft: 18, fontSize: 11, color: C.muted }}>{result.limitations.map((f: string, i: number) => <li key={i}>{f}</li>)}</ul>
                    </>
                  )}
                  {result.recommendedInvestigations?.length > 0 && (
                    <>
                      <div style={{ fontSize: 10, fontWeight: 700, color: C.muted, textTransform: "uppercase", marginTop: 10, marginBottom: 4 }}>Recommended Investigations</div>
                      <ul style={{ margin: 0, paddingLeft: 18, fontSize: 12, color: C.text }}>{result.recommendedInvestigations.map((f: string, i: number) => <li key={i}>{f}</li>)}</ul>
                    </>
                  )}
                  {result.suggestedFollowUpQuestions?.length > 0 && (
                    <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginTop: 12 }}>
                      {result.suggestedFollowUpQuestions.map((q: string, i: number) => (
                        <button key={i} onClick={() => { setQuestion(q); ask(q); }}
                          style={{ background: "transparent", border: `1px solid ${C.border}`, borderRadius: 14, padding: "4px 10px", fontSize: 10, color: C.muted, cursor: "pointer" }}>
                          {q}
                        </button>
                      ))}
                    </div>
                  )}
                  {result.rejectedEvidenceReferences?.length > 0 && (
                    <div style={{ fontSize: 10, color: C.criticalOnly, marginTop: 10 }}>
                      {result.rejectedEvidenceReferences.length} citation(s) in the AI's response did not match real evidence and were removed.
                    </div>
                  )}
                  {result.rejectedAnalyticalClaims?.length > 0 && (
                    <div style={{ fontSize: 10, color: C.criticalOnly, marginTop: 6 }}>
                      {result.rejectedAnalyticalClaims.length} numerical claim(s) could not be verified against evidence and were rejected
                      {" "}({Object.entries(summarizeRejectedClaimReasons(result.rejectedAnalyticalClaims)).map(([reason, count]) => `${reason}: ${count}`).join(", ")}).
                    </div>
                  )}
                </div>
              ) : (
                <div style={{ background: C.card, border: `1px solid ${C.border}`, borderRadius: 10, padding: "14px 18px", marginBottom: 16 }}>
                  {result.deterministicSummary?.keyFindings?.length > 0 ? (
                    <ul style={{ margin: 0, paddingLeft: 18, fontSize: 13, color: C.text }}>
                      {result.deterministicSummary.keyFindings.map((f: string, i: number) => <li key={i}>{f}</li>)}
                    </ul>
                  ) : (
                    <div style={{ color: C.muted, fontSize: 12 }}>No evidence was available for this question in the selected version range.</div>
                  )}
                  {result.deterministicSummary?.limitations?.length > 0 && (
                    <div style={{ fontSize: 10, color: C.muted2, marginTop: 10, fontStyle: "italic" }}>
                      {result.deterministicSummary.limitations.join(" ")}
                    </div>
                  )}
                </div>
              )}

              <button onClick={() => setShowEvidence(s => !s)}
                style={{ background: "transparent", border: `1px solid ${C.border}`, borderRadius: 7, padding: "6px 12px", fontSize: 11, color: C.text, cursor: "pointer", marginBottom: 10 }}>
                {showEvidence ? "Hide" : "Show"} Supporting Evidence ({(result.evidence || []).length})
              </button>
              {showEvidence && (
                <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(260px, 1fr))", gap: 10 }}>
                  {(result.evidence || []).map((e: any) => <EvidenceCard key={e.evidenceId} C={C} item={e} projectId={ctx.projectId} nav={nav} />)}
                </div>
              )}
            </div>
          )}
        </>
      )}
    </div>
  );
}
