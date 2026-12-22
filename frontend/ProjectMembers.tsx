// Project Membership Administration — ScheduleIQ 2.0 Phase 5D item 4.
// A presentation layer only — every membership row, role, and audit
// entry here is computed/stored server-side (project_members/
// project_member_detail in views.py, reusing the existing ProjectMembership
// model and AuditLog infrastructure). ADMINISTRATOR-only: the backend
// enforces this on every request regardless of what this page shows,
// but a non-Administrator is told so clearly here too rather than
// shown a confusing wall of 403s.
import { useEffect, useState } from "react";
import { sfetch } from "./projectScope";
import { useTheme, type ThemeTokens } from "./theme";
import { useAuth } from "./AuthContext";

const API = "";

function useProjectsList() {
  const [projects, setProjects] = useState<any[]>([]);
  useEffect(() => {
    fetch(`${API}/api/projects/?withVersions=true`).then(r => r.json()).then(d => setProjects(d.projects || [])).catch(() => {});
  }, []);
  return projects;
}

export default function ProjectMembers() {
  const { tokens: C, mode } = useTheme();
  const { user } = useAuth();
  const projects = useProjectsList();
  const [projectId, setProjectId] = useState("");
  const [members, setMembers] = useState<any[]>([]);
  const [allUsers, setAllUsers] = useState<any[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [newUsername, setNewUsername] = useState("");
  const [pendingRemoveId, setPendingRemoveId] = useState<string | null>(null);

  const isAdministrator = user?.role === "ADMINISTRATOR";
  const selectStyle: any = { background: C.card, border: `1px solid ${C.border}`, borderRadius: 7, padding: "7px 12px", fontSize: 13, fontFamily: "inherit", color: C.text, minWidth: 220, colorScheme: mode };

  const loadMembers = (pid: string) => {
    if (!pid) { setMembers([]); return; }
    setLoading(true); setError(null);
    sfetch(`${API}/api/projects/${pid}/members/`)
      .then(async r => { const t = await r.text(); if (!r.ok) throw new Error(t); return JSON.parse(t); })
      .then(d => setMembers(d.members || [])).catch((e: any) => setError(e.message || String(e))).finally(() => setLoading(false));
  };

  useEffect(() => { loadMembers(projectId); }, [projectId]);
  useEffect(() => {
    if (!isAdministrator) return;
    fetch(`${API}/api/auth/users/`).then(r => r.json()).then(d => setAllUsers(d.users || [])).catch(() => {});
  }, [isAdministrator]);

  const roleFor = (username: string) => allUsers.find((u: any) => u.username === username)?.role;

  const addMember = () => {
    if (!projectId || !newUsername.trim()) return;
    setError(null);
    sfetch(`${API}/api/projects/${projectId}/members/`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username: newUsername.trim() }),
    }).then(async r => { const t = await r.text(); if (!r.ok) throw new Error(t); return JSON.parse(t); })
      .then(() => { setNewUsername(""); loadMembers(projectId); })
      .catch((e: any) => setError(e.message || String(e)));
  };

  const confirmRemove = (membershipId: string) => {
    sfetch(`${API}/api/projects/${projectId}/members/${membershipId}/`, { method: "DELETE" })
      .then(async r => { const t = await r.text(); if (!r.ok) throw new Error(t); })
      .then(() => { setPendingRemoveId(null); loadMembers(projectId); })
      .catch((e: any) => setError(e.message || String(e)));
  };

  if (!isAdministrator) {
    return (
      <div style={{ background: C.bg, margin: -22, padding: 22, minHeight: "calc(100vh - 140px)" }}>
        <div style={{ textAlign: "center", color: C.muted, padding: 40, background: C.panel, border: `1px solid ${C.border}`, borderRadius: 10 }}>
          Project membership administration requires the Administrator role. (This page-level notice is a convenience only — every action here is independently enforced by the server regardless.)
        </div>
      </div>
    );
  }

  return (
    <div style={{ background: C.bg, margin: -22, padding: 22, minHeight: "calc(100vh - 140px)" }}>
      <div style={{ marginBottom: 16 }}>
        <div style={{ fontSize: 24, fontWeight: 900, color: C.text, letterSpacing: "-0.01em" }}>
          Project <span style={{ color: C.gold }}>Membership</span>
        </div>
        <div style={{ fontSize: 12, color: C.muted, marginTop: 2 }}>
          Explicit user-to-project access. Enforcement is currently {" "}
          <strong>disabled</strong> application-wide — every authenticated user with the required role reaches every project until an Administrator deliberately enables enforcement. Membership never grants a permission beyond a user's own existing global role.
        </div>
      </div>

      <div style={{ marginBottom: 16 }}>
        <div style={{ fontSize: 10, color: C.muted, marginBottom: 3, textTransform: "uppercase" }}>Project</div>
        <select value={projectId} onChange={e => setProjectId(e.target.value)} style={selectStyle}>
          <option value="">Select a project…</option>
          {projects.map((p: any) => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select>
      </div>

      {!projectId && (
        <div style={{ textAlign: "center", color: C.muted, padding: 40, background: C.panel, border: `1px solid ${C.border}`, borderRadius: 10 }}>
          Select a project above to view and manage its members.
        </div>
      )}

      {projectId && (
        <>
          {error && <div style={{ color: C.criticalOnly, padding: "8px 0", fontSize: 12 }}>{error}</div>}
          {loading && <div style={{ color: C.gold, padding: "8px 0", fontSize: 12 }}>Loading…</div>}

          <div style={{ display: "flex", gap: 8, marginBottom: 16 }}>
            <input value={newUsername} onChange={e => setNewUsername(e.target.value)}
              onKeyDown={e => { if (e.key === "Enter") addMember(); }}
              placeholder="Existing username to authorize…"
              style={{ flex: 1, maxWidth: 320, background: C.card, border: `1px solid ${C.border}`, borderRadius: 7, padding: "8px 12px", fontSize: 13, fontFamily: "inherit", color: C.text }} />
            <button onClick={addMember} disabled={!newUsername.trim()}
              style={{ background: C.gold, border: "none", borderRadius: 7, padding: "8px 16px", fontSize: 13, fontWeight: 700, color: "#1c1410", cursor: "pointer" }}>
              Add Member
            </button>
          </div>

          <div style={{ border: `1px solid ${C.border}`, borderRadius: 10, overflow: "hidden" }}>
            <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12 }}>
              <thead><tr style={{ background: C.card2 }}>
                {["Username", "Global Role", "Granted By", "Granted At", ""].map(h => (
                  <th key={h} style={{ textAlign: "left", padding: "7px 10px", fontSize: 10, color: C.muted, textTransform: "uppercase", borderBottom: `1px solid ${C.border}` }}>{h}</th>
                ))}
              </tr></thead>
              <tbody>
                {members.length === 0 && (
                  <tr><td colSpan={5} style={{ padding: 16, color: C.muted, textAlign: "center" }}>No explicit members yet — Administrators always have access regardless.</td></tr>
                )}
                {members.map((m: any) => (
                  <tr key={m.id} style={{ borderBottom: `1px solid ${C.border}` }}>
                    <td style={{ padding: "6px 10px", color: C.text, fontWeight: 700 }}>{m.username}</td>
                    <td style={{ padding: "6px 10px", color: C.muted }}>{roleFor(m.username) || "—"}</td>
                    <td style={{ padding: "6px 10px", color: C.muted }}>{m.grantedBy || "—"}</td>
                    <td style={{ padding: "6px 10px", color: C.muted }}>{new Date(m.grantedAt).toLocaleString()}</td>
                    <td style={{ padding: "6px 10px" }}>
                      {pendingRemoveId === m.id ? (
                        <span style={{ display: "flex", gap: 6 }}>
                          <button onClick={() => confirmRemove(m.id)} style={{ background: C.criticalOnly, border: "none", borderRadius: 5, padding: "3px 8px", fontSize: 10, color: "#fff", cursor: "pointer" }}>Confirm Remove</button>
                          <button onClick={() => setPendingRemoveId(null)} style={{ background: "transparent", border: `1px solid ${C.border}`, borderRadius: 5, padding: "3px 8px", fontSize: 10, color: C.muted, cursor: "pointer" }}>Cancel</button>
                        </span>
                      ) : (
                        <button onClick={() => setPendingRemoveId(m.id)} style={{ background: "transparent", border: `1px solid ${C.border}`, borderRadius: 5, padding: "3px 8px", fontSize: 10, color: C.muted, cursor: "pointer" }}>Remove</button>
                      )}
                    </td>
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
