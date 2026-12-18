// ScheduleIQ 2.0 — collapsible left navigation sidebar. Replaces the old
// three-row horizontal nav. Every item here routes through the EXACT same
// `view` state machine App.tsx already had — nothing is a new page, only
// a new way to reach an existing one (see navigation.ts's own docstring
// and its regression test for the full preserved-destination list).
import { useState } from "react";
import { useTheme } from "./theme";
import { NAV_GROUPS, isDestinationActive, isGroupActive, type NavDestination, type ExpandPanel } from "./navigation";

const COLLAPSE_STORAGE_KEY = "scheduleiq.sidebarCollapsed";

function readStoredCollapsed(): boolean {
  try { return localStorage.getItem(COLLAPSE_STORAGE_KEY) === "1"; } catch { return false; }
}
function writeStoredCollapsed(v: boolean) {
  try { localStorage.setItem(COLLAPSE_STORAGE_KEY, v ? "1" : "0"); } catch { /* per-viewer convenience only */ }
}

function ChevronIcon({ direction }: { direction: "left" | "right" | "up" | "down" }) {
  const rot = { left: 0, up: 90, right: 180, down: 270 }[direction];
  return (
    <svg width="10" height="10" viewBox="0 0 16 16" fill="none" style={{ transform: `rotate(${rot}deg)`, flexShrink: 0 }}>
      <path d="M10 2L4 8l6 6" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}
function SunIcon() {
  return (
    <svg width="14" height="14" viewBox="0 0 16 16" fill="none">
      <circle cx="8" cy="8" r="3" stroke="currentColor" strokeWidth="1.4" />
      <path d="M8 1v2M8 13v2M1 8h2M13 8h2M3 3l1.4 1.4M11.6 11.6L13 13M13 3l-1.4 1.4M4.4 11.6L3 13" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
    </svg>
  );
}
function MoonIcon() {
  return (
    <svg width="14" height="14" viewBox="0 0 16 16" fill="none">
      <path d="M13.5 9.5A6 6 0 116.5 2.5a5 5 0 107 7z" stroke="currentColor" strokeWidth="1.3" strokeLinejoin="round" />
    </svg>
  );
}

export default function Sidebar({ view, onNavigate }: {
  view: string;
  onNavigate: (view: string, expandPanel?: ExpandPanel) => void;
}) {
  const { tokens, mode, toggle } = useTheme();
  const [collapsed, setCollapsedState] = useState(() => readStoredCollapsed());
  const [openGroups, setOpenGroups] = useState<Set<string>>(() => new Set(NAV_GROUPS.map(g => g.id)));

  const setCollapsed = (v: boolean) => { setCollapsedState(v); writeStoredCollapsed(v); };
  const toggleGroup = (id: string) => setOpenGroups(prev => {
    const next = new Set(prev);
    if (next.has(id)) next.delete(id); else next.add(id);
    return next;
  });

  const width = collapsed ? 56 : 236;

  return (
    <nav aria-label="Primary navigation" style={{
      width, flexShrink: 0, background: tokens.sidebarBg,
      borderRight: `1px solid ${tokens.sidebarBorder}`, transition: "width 0.18s ease",
      overflowX: "hidden", overflowY: "auto", display: "flex", flexDirection: "column",
      position: "sticky", top: 0, alignSelf: "flex-start", height: "100vh",
    }}>
      <div style={{ display: "flex", alignItems: "center", justifyContent: collapsed ? "center" : "space-between", padding: "16px 12px", borderBottom: `1px solid ${tokens.sidebarBorder}`, flexShrink: 0 }}>
        {!collapsed && (
          <div style={{ fontSize: 15, fontWeight: 900, color: tokens.sidebarTextActive, letterSpacing: "-0.01em", whiteSpace: "nowrap" }}>
            Schedule<span style={{ color: tokens.gold }}>IQ</span> <span style={{ fontSize: 9, fontWeight: 700, color: tokens.sidebarTextMuted }}>2.0</span>
          </div>
        )}
        <button onClick={() => setCollapsed(!collapsed)} aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          style={{ background: "transparent", border: `1px solid ${tokens.sidebarBorder}`, borderRadius: 5, color: tokens.sidebarText, cursor: "pointer", padding: 5, display: "flex", alignItems: "center" }}>
          <ChevronIcon direction={collapsed ? "right" : "left"} />
        </button>
      </div>

      <div style={{ flex: 1, padding: "8px 6px", overflowY: "auto" }}>
        {NAV_GROUPS.map(group => {
          const active = isGroupActive(group, view);
          const open = collapsed ? true : openGroups.has(group.id);
          return (
            <div key={group.id} style={{ marginBottom: 2 }}>
              {!collapsed && (
                <button onClick={() => toggleGroup(group.id)} aria-expanded={open} aria-controls={`navgroup-${group.id}`}
                  style={{
                    width: "100%", textAlign: "left", background: "transparent", border: "none", cursor: "pointer",
                    display: "flex", alignItems: "center", justifyContent: "space-between", gap: 4,
                    padding: "9px 10px", fontSize: 10, fontWeight: 800, letterSpacing: "0.06em", textTransform: "uppercase",
                    color: active ? tokens.gold : tokens.sidebarTextMuted,
                  }}>
                  <span>{group.label}</span>
                  <ChevronIcon direction={open ? "up" : "down"} />
                </button>
              )}
              {open && (
                <div id={`navgroup-${group.id}`}>
                  {group.items.map(item => (
                    <SidebarItem key={item.id} item={item} active={isDestinationActive(item, view)}
                      collapsed={collapsed} onNavigate={onNavigate} themeMode={mode} onToggleTheme={toggle} tokens={tokens} />
                  ))}
                </div>
              )}
            </div>
          );
        })}
      </div>
    </nav>
  );
}

function SidebarItem({ item, active, collapsed, onNavigate, themeMode, onToggleTheme, tokens }: {
  item: NavDestination; active: boolean; collapsed: boolean;
  onNavigate: (view: string, expandPanel?: ExpandPanel) => void;
  themeMode: "light" | "dark"; onToggleTheme: () => void; tokens: any;
}) {
  if (item.isThemeToggle) {
    return (
      <button onClick={onToggleTheme}
        title={collapsed ? `Theme: ${themeMode === "dark" ? "Dark" : "Light"} — click to switch` : undefined}
        style={{
          width: "100%", display: "flex", alignItems: "center", gap: 8, background: "transparent", border: "none",
          borderRadius: 6, padding: collapsed ? "8px 0" : "7px 10px", cursor: "pointer", color: tokens.sidebarText,
          fontSize: 12, fontFamily: "inherit", justifyContent: collapsed ? "center" : "flex-start", marginBottom: 1,
        }}>
        {themeMode === "dark" ? <MoonIcon /> : <SunIcon />}
        {!collapsed && <span>{themeMode === "dark" ? "Dark Mode" : "Light Mode"}</span>}
      </button>
    );
  }

  const disabled = !!item.comingSoon;
  return (
    <button
      onClick={disabled ? undefined : () => onNavigate(item.view, item.expandPanel)}
      disabled={disabled}
      aria-current={active ? "page" : undefined}
      title={collapsed ? `${item.label}${disabled ? " (Coming Soon)" : ""}` : (disabled ? "Coming Soon" : undefined)}
      style={{
        width: "100%", display: "flex", alignItems: "center", gap: 8, justifyContent: collapsed ? "center" : "space-between",
        background: active ? tokens.sidebarBgActive : "transparent", border: "none", borderRadius: 6,
        padding: collapsed ? "8px 0" : "7px 10px", cursor: disabled ? "default" : "pointer",
        color: disabled ? tokens.sidebarTextMuted : active ? tokens.sidebarTextActive : tokens.sidebarText,
        fontSize: 12, fontFamily: "inherit", fontWeight: active ? 700 : 500, opacity: disabled ? 0.55 : 1,
        marginBottom: 1, textAlign: "left",
      }}>
      <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
        {collapsed ? item.label.charAt(0) : item.label}
      </span>
      {!collapsed && disabled && (
        <span style={{ fontSize: 8, fontWeight: 700, color: tokens.sidebarTextMuted, background: "rgba(255,255,255,0.08)", borderRadius: 4, padding: "1px 5px", whiteSpace: "nowrap", flexShrink: 0 }}>
          SOON
        </span>
      )}
    </button>
  );
}
