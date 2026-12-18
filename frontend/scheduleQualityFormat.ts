// Pure, testable helpers for the Schedule Quality Gate (ScheduleIQ 2.0
// Phase 1). All checks/severities/findings are computed server-side by
// quality_engine.assess_quality() — nothing here recomputes a check, a
// count, or a severity. This file only sorts/summarizes/labels what the
// API already returned, and resolves a finding's "checkKey" to the
// affected-activity-id evidence the matching entry in `checks` carries
// (different checks store that evidence under different field names —
// see EVIDENCE_FIELDS below — so this is a lookup table, not a guess).

export const SEVERITY_RANK: Record<string, number> = { RED: 0, YELLOW: 1, INFO: 2, OK: 3 };

export const SEVERITY_LABEL: Record<string, string> = {
  RED: 'Critical', YELLOW: 'Warning', INFO: 'Informational', OK: 'Healthy',
};

export const QUALITY_SEVERITY_COLOR: Record<string, string> = {
  RED: '#b91c1c', YELLOW: '#c47c00', INFO: '#7a6454', OK: '#00936b',
};

export function severityLabel(sev: string | null | undefined): string {
  return SEVERITY_LABEL[sev || 'OK'] || 'Healthy';
}

export function severityColor(sev: string | null | undefined): string {
  return QUALITY_SEVERITY_COLOR[sev || 'OK'] || QUALITY_SEVERITY_COLOR.OK;
}

export type QualityFinding = {
  check: string;
  checkKey?: string;
  severity: string;
  detail: string;
  recommendation?: string;
  notImplemented?: boolean;
};

/** Stable sort, most severe first (RED, then YELLOW, then INFO, then OK) —
 * so the dashboard's findings list never relies on the API's own array
 * order, which is just the order checks happen to run in. */
export function sortFindingsBySeverity(findings: QualityFinding[]): QualityFinding[] {
  return [...findings].sort((a, b) => {
    const ra = SEVERITY_RANK[a.severity] ?? 9;
    const rb = SEVERITY_RANK[b.severity] ?? 9;
    return ra - rb;
  });
}

export type FindingSeveritySummary = { RED: number; YELLOW: number; INFO: number; OK: number };

export function summarizeFindingsBySeverity(findings: QualityFinding[]): FindingSeveritySummary {
  const out: FindingSeveritySummary = { RED: 0, YELLOW: 0, INFO: 0, OK: 0 };
  for (const f of findings) {
    const key = (f.severity in out ? f.severity : 'OK') as keyof FindingSeveritySummary;
    out[key]++;
  }
  return out;
}

export type ScoreBand = { label: string; tone: 'good' | 'fair' | 'poor' };

/** Illustrative bands only — NOT a claim of formal DCMA compliance or any
 * universal standard; the underlying checks' own tolerances are the real
 * configurable thresholds (ThresholdProfile), this is purely a quick
 * visual read of the resulting 0-100 score. */
export function qualityScoreBand(score: number): ScoreBand {
  if (score >= 85) return { label: 'Good', tone: 'good' };
  if (score >= 60) return { label: 'Fair', tone: 'fair' };
  return { label: 'Needs Attention', tone: 'poor' };
}

// Each quality_engine check stores its affected-activity-id evidence
// under its own field name(s) — this is the one place that mapping is
// recorded, so a dashboard component never has to guess or duplicate it.
const EVIDENCE_FIELDS: Record<string, string[]> = {
  open_ends: ['no_predecessor_ids', 'no_successor_ids'],
  lags: ['negative_lag_ids', 'excessive_lag_ids'],
  constraints: ['hard_constrained_ids'],
  durations: ['no_duration_ids', 'long_duration_ids'],
  negative_float: ['activity_ids'],
  missed_tasks: ['activity_ids'],
  out_of_sequence: ['activity_ids'],
  invalid_actuals: ['activity_ids'],
  wbs_integrity: ['activity_ids'],
  calendar_integrity: ['activity_ids'],
  relationship_integrity: ['activity_ids'],
};

/** De-duplicated affected-activity IDs for one finding, pulled from the
 * matching entry in `checks` by the finding's own checkKey. Returns []
 * for checks with no per-activity evidence (circular_logic, high_float,
 * longest_path_provenance, critical_path_discontinuities — count/coverage
 * only, by design). */
export function findingEvidenceIds(checks: Record<string, any> | null | undefined, checkKey: string | undefined): string[] {
  if (!checks || !checkKey) return [];
  const check = checks[checkKey];
  if (!check) return [];
  const fields = EVIDENCE_FIELDS[checkKey] || [];
  const ids: string[] = [];
  for (const field of fields) {
    for (const id of (check[field] || [])) {
      if (id && !ids.includes(id)) ids.push(id);
    }
  }
  return ids;
}
