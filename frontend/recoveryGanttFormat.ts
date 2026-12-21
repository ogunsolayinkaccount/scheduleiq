// Before-and-after Gantt panel's own date/geometry math — pulled out of
// RecoverySimulator.tsx so it is unit-testable without a React/DOM
// harness, matching the dashboardFormat.ts/dateFormat.ts pattern. Every
// date/criticality value the panel renders still comes verbatim from
// recovery_engine.py's run_scenario (`ganttComparison`) — this module
// only lays out pixels from dates it is given, never recalculates one.

export function parseISODate(v: any): Date | null {
  if (!v) return null;
  const s = String(v).slice(0, 10);
  const m = s.match(/^(\d{4})-(\d{2})-(\d{2})/);
  return m ? new Date(+m[1], +m[2] - 1, +m[3]) : null;
}

export type GanttDateRange = { start: Date; end: Date; totalDays: number; pxPerDay: number };

// Scans every row's current/scenario start/finish for the overall plot
// range. Returns null when no row has a single usable date (nothing to
// plot) — never fabricates a default range.
export function computeGanttDateRange(
  rows: Array<{ currentStart?: string | null; currentFinish?: string | null; scenarioStart?: string | null; scenarioFinish?: string | null }>,
  trackWidthPx: number,
): GanttDateRange | null {
  const dates: Date[] = [];
  for (const r of rows) {
    for (const v of [r.currentStart, r.currentFinish, r.scenarioStart, r.scenarioFinish]) {
      const d = parseISODate(v);
      if (d) dates.push(d);
    }
  }
  if (dates.length === 0) return null;
  const start = new Date(Math.min(...dates.map(d => d.getTime())));
  const end = new Date(Math.max(...dates.map(d => d.getTime())));
  const totalDays = Math.max(1, Math.round((end.getTime() - start.getTime()) / 86400000));
  return { start, end, totalDays, pxPerDay: trackWidthPx / totalDays };
}

export type GanttBarGeometry = { left: number; width: number } | null;

// A milestone (zero-duration) bar has width 0 by convention — callers
// render it as a marker, not a rectangle. Returns null when there is no
// start date to plot at all.
export function computeGanttBarGeometry(
  startISO: string | null | undefined, finishISO: string | null | undefined,
  range: GanttDateRange, isMilestone: boolean,
): GanttBarGeometry {
  const s = parseISODate(startISO ?? null);
  if (!s) return null;
  const f = parseISODate(finishISO ?? null) || s;
  const left = Math.max(0, Math.round((s.getTime() - range.start.getTime()) / 86400000 * range.pxPerDay));
  const width = isMilestone ? 0 : Math.max(2, Math.round((f.getTime() - s.getTime()) / 86400000 * range.pxPerDay));
  return { left, width };
}
