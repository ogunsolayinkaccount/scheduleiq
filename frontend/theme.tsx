// ScheduleIQ 2.0 design tokens + Dark Mode. Scope, honestly: this is new
// shared infrastructure, applied to the new surfaces built in this and the
// prior increment (Sidebar, Command Center, Schedule Quality Gate). The
// ~30 pre-existing legacy demo-data views (Portfolio, Gantt, S-Curves,
// etc.) and the other Field Dashboard panels each hardcode their own
// color object independently — retrofitting every one of them to this
// token system is a separate, much larger follow-up, not attempted here,
// to avoid a sprawling rewrite of files this task did not ask to touch.
import { createContext, useContext, useEffect, useState, type ReactNode } from "react";

export type ThemeMode = "light" | "dark";

export type ThemeTokens = {
  mode: ThemeMode;
  bg: string;            // main content background
  sidebarBg: string;     // deep navy, same in both modes (brand identity)
  sidebarBgActive: string;
  sidebarBorder: string;
  sidebarText: string;
  sidebarTextMuted: string;
  sidebarTextActive: string;
  card: string;
  card2: string;
  panel: string;
  border: string;
  text: string;
  muted: string;
  muted2: string;
  gold: string;          // primary brand accent
  goldText: string;      // text color safe to pair with gold backgrounds
  criticalOnly: string;  // deep red
  longestOnly: string;   // deep blue
  both: string;          // purple
  healthy: string;       // emerald green
  amber: string;
  shadow: string;
};

const SHARED = {
  sidebarBg: "#0f1b33",
  sidebarBgActive: "#1b2c52",
  sidebarBorder: "#223258",
  sidebarText: "#aeb9d4",
  sidebarTextMuted: "#6f7b9c",
  sidebarTextActive: "#ffffff",
  gold: "#c9a227",
  goldText: "#1c1410",
  criticalOnly: "#b91c1c",
  longestOnly: "#1d4ed8",
  both: "#6d28d9",
  healthy: "#0f9d6e",
  amber: "#c47c00",
};

export const LIGHT_TOKENS: ThemeTokens = {
  mode: "light",
  bg: "#f5f2ec",
  card: "#ffffff",
  card2: "#f7f4ee",
  panel: "#ede9df",
  border: "#dcd4c4",
  text: "#1c1410",
  muted: "#6b5d50",
  muted2: "#9a8b7a",
  shadow: "0 2px 8px rgba(28,20,16,0.06)",
  ...SHARED,
};

export const DARK_TOKENS: ThemeTokens = {
  mode: "dark",
  bg: "#11161f",
  card: "#171d29",
  card2: "#1c2330",
  panel: "#1a2030",
  border: "#2a3344",
  text: "#e8e6e0",
  muted: "#9aa3b5",
  muted2: "#6b7488",
  shadow: "0 2px 10px rgba(0,0,0,0.45)",
  ...SHARED,
};

const STORAGE_KEY = "scheduleiq.themeMode";

function readStoredMode(): ThemeMode {
  try {
    const v = localStorage.getItem(STORAGE_KEY);
    return v === "dark" ? "dark" : "light";
  } catch {
    return "light";
  }
}

type ThemeContextValue = { tokens: ThemeTokens; mode: ThemeMode; toggle: () => void; setMode: (m: ThemeMode) => void };

const ThemeContext = createContext<ThemeContextValue>({
  tokens: LIGHT_TOKENS, mode: "light", toggle: () => {}, setMode: () => {},
});

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [mode, setModeState] = useState<ThemeMode>(() => readStoredMode());

  useEffect(() => {
    try { localStorage.setItem(STORAGE_KEY, mode); } catch { /* private window etc. — Dark Mode still works for this session */ }
  }, [mode]);

  const setMode = (m: ThemeMode) => setModeState(m);
  const toggle = () => setModeState(m => (m === "light" ? "dark" : "light"));
  const tokens = mode === "dark" ? DARK_TOKENS : LIGHT_TOKENS;

  return <ThemeContext.Provider value={{ tokens, mode, toggle, setMode }}>{children}</ThemeContext.Provider>;
}

export function useTheme(): ThemeContextValue {
  return useContext(ThemeContext);
}
