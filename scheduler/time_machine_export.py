"""
Project Time Machine — Historical Excel Exports (ScheduleIQ 2.0 Phase 2D).

Live, ad-hoc exports (same discipline as schedule_explorer_export.py /
baseline_progress_export.py): each function hands back exactly the
already-computed result dict a Phase 2C/2D endpoint already returned —
nothing here recalculates a date, float, criticality, or relationship/
calendar/WBS change. If a value is `None`/missing in the source payload,
it is written as the literal text "Unavailable", NEVER as 0 or a blank
cell that could be misread as a verified zero.

Two protections applied to EVERY exported cell, not just activity IDs:
  - Spreadsheet formula injection: openpyxl auto-detects any string cell
    value starting with '=' (also '+'/'-'/'@'/tab/CR per the same OWASP
    CSV-injection class of risk) and marks it a FORMULA, which Excel then
    EVALUATES on open — a real risk here because many exported strings
    (activity names, WBS names, calendar names) come from imported
    schedule files, not from this application. _safe() prefixes a
    leading apostrophe on any such string, which Excel's own "treat as
    text" convention renders invisibly — the cell displays the original
    text, never literally shows the apostrophe, and never evaluates it.
  - Activity/WBS/version IDs are always written with an explicit '@'
    (text) number format, so an all-digit Activity Code is never
    silently reinterpreted as a number (losing leading zeros) or later
    treated as numeric by a formula elsewhere in the workbook.

Dates are written as native Excel date values (not strings) wherever the
source payload provides an ISO date, so the recipient can sort/filter by
date in Excel — never fabricated when the source value is None.
"""
from __future__ import annotations

import io
from datetime import date, datetime
from typing import Any, Dict, List, Optional

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

_HEADER_FILL = PatternFill(start_color='F0ECE4', end_color='F0ECE4', fill_type='solid')
_HEADER_FONT = Font(bold=True, size=10, color='5A4A3E')
_TITLE_FONT = Font(bold=True, size=10, color='5A4A3E')
_UNAVAILABLE = 'Unavailable'

_INJECTION_LEAD_CHARS = ('=', '+', '-', '@', '\t', '\r')


def _safe(value: Any) -> Any:
    if isinstance(value, str) and value[:1] in _INJECTION_LEAD_CHARS:
        return "'" + value
    return value


def _display(value: Any) -> Any:
    """Unavailable text for None, formula-injection-safe otherwise. Never
    writes 0/blank for a missing value — see module docstring."""
    if value is None or value == '':
        return _UNAVAILABLE
    return _safe(value)


def _parse_iso_date(value) -> Optional[date]:
    if value is None or value == '':
        return None
    if isinstance(value, (date, datetime)):
        return value if isinstance(value, date) and not isinstance(value, datetime) else value.date()
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _write_header(ws: Worksheet, project_name: str, title: str, extra_lines: List[str]) -> int:
    ws.append([_safe(f'Project: {project_name}')])
    ws.append([_safe(title)])
    for line in extra_lines:
        ws.append([_safe(line)])
    ws.append([])
    for r in ws[1:1 + 2 + len(extra_lines)]:
        for c in r:
            c.font = _TITLE_FONT
    return ws.max_row + 1


def _write_table(ws: Worksheet, header_row_idx: int, columns: List[str], rows: List[List[Any]], date_cols: Optional[List[int]] = None, text_cols: Optional[List[int]] = None):
    ws.append(columns)
    for c in ws[header_row_idx]:
        c.font = _HEADER_FONT
        c.fill = _HEADER_FILL
    date_cols = date_cols or []
    text_cols = text_cols or []
    for row in rows:
        out_row = []
        for i, v in enumerate(row):
            if i in date_cols:
                d = _parse_iso_date(v)
                out_row.append(d if d else _UNAVAILABLE)
            else:
                out_row.append(_display(v))
        ws.append(out_row)
    for row_idx in range(header_row_idx + 1, ws.max_row + 1):
        for col_idx in text_cols:
            ws.cell(row=row_idx, column=col_idx + 1).number_format = '@'
        for col_idx in date_cols:
            cell = ws.cell(row=row_idx, column=col_idx + 1)
            if isinstance(cell.value, date):
                cell.number_format = 'YYYY-MM-DD'
    for i in range(1, len(columns) + 1):
        ws.column_dimensions[get_column_letter(i)].width = 20


def _finish(wb: Workbook) -> bytes:
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ─── Milestone Evolution ────────────────────────────────────────────────────

def generate_milestone_evolution_excel(entries: List[Dict[str, Any]], project_name: str, period_label: str) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = 'Milestone Evolution'[:31]
    header_row = _write_header(ws, project_name, 'Historical Milestone Evolution', [f'Period: {period_label}', f'Milestones: {len(entries)}'])
    columns = ['Activity ID', 'Activity Name', 'Contractual', 'Version', 'Data Date', 'Present',
               'Current Forecast Finish', 'Actual Finish', 'Total Float', 'Movement vs. Previous (days)', 'Variance vs. Baseline (days)']
    rows = []
    for m in entries:
        for r in m['rows']:
            rows.append([
                m['activityId'], m['activityName'], 'Yes' if m.get('isContractual') else 'No',
                r['versionLabel'], r['dataDate'], 'Yes' if r['present'] else 'No',
                r.get('forecastFinish') if r['present'] else None, r.get('actualFinish') if r['present'] else None,
                r.get('totalFloat') if r['present'] else None, r.get('movementFromPreviousDays') if r['present'] else None,
                r.get('baselineVarianceDays') if r['present'] else None,
            ])
    _write_table(ws, header_row, columns, rows, date_cols=[4], text_cols=[0])
    return _finish(wb)


# ─── Activity History ───────────────────────────────────────────────────────

def generate_activity_history_excel(result: Dict[str, Any], project_name: str, activity_name: str, period_label: str) -> bytes:
    """`result` is exactly time_machine_history.build_activity_history()'s
    return value — one row per version, `present: False` (never a
    fabricated status) when the activity didn't exist in that version.
    Relationships are written on their OWN sheet (one row per
    predecessor/successor per version) rather than packed into the main
    sheet, since a single activity can carry many of each."""
    wb = Workbook()
    ws = wb.active
    ws.title = 'Activity History'[:31]
    lifecycle_notes = []
    if result.get('reappeared'):
        lifecycle_notes.append('This activity disappeared from the schedule and later reappeared — verify against the source schedule before relying on its history across the gap.')
    elif result.get('everDisappeared'):
        lifecycle_notes.append('This activity is missing from at least one version in this range.')
    header_row = _write_header(ws, project_name, 'Historical Activity Evolution', [
        f'Activity ID: {result["activityId"]}', f'Activity Name: {activity_name}', f'Period: {period_label}',
        *lifecycle_notes,
        'Verified Longest Path status (YES/NO/UNAVAILABLE/UNKNOWN_LEGACY) reflects P6 provenance only, independent of Total-Float-based criticality.',
        'Forecast dates are blank once an activity has an actual date for that field — a forecast for something that already happened would be misleading.',
    ])
    columns = ['Version', 'Data Date', 'Present', 'WBS', 'Area', 'Original Duration', 'Remaining Duration',
               'Forecast Start', 'Forecast Finish', 'Actual Start', 'Actual Finish', 'Status', '% Complete',
               'Total Float', 'Criticality (Total Float <= 0)', 'Longest Path Status', 'Calendar',
               'Constraint Type', 'Constraint Date', 'Predecessor Count', 'Successor Count']
    rows = []
    for r in result['rows']:
        if not r['present']:
            rows.append([r['versionLabel'], r['dataDate'], 'No'] + [None] * (len(columns) - 3))
            continue
        criticality = r.get('totalFloatCriticality')
        criticality_display = 'Critical' if criticality is True else ('Not Critical' if criticality is False else None)
        rows.append([
            r['versionLabel'], r['dataDate'], 'Yes', r.get('wbs'), r.get('area'),
            r.get('originalDuration'), r.get('remainingDuration'),
            r.get('forecastStart'), r.get('forecastFinish'), r.get('actualStart'), r.get('actualFinish'),
            r.get('status'), r.get('pctComplete'), r.get('totalFloat'), criticality_display, r.get('longestPathStatus'),
            r.get('calendarName'), r.get('constraintType'), r.get('constraintDate'),
            r.get('predecessorCount'), r.get('successorCount'),
        ])
    _write_table(ws, header_row, columns, rows, date_cols=[1, 7, 8, 9, 10, 18])

    ws2 = wb.create_sheet('Relationships'[:31])
    header_row2 = _write_header(ws2, project_name, 'Relationships by Version (as available in each version)', [f'Activity ID: {result["activityId"]}'])
    rel_rows = []
    for r in result['rows']:
        if not r['present']:
            continue
        for p in (r.get('predecessors') or []):
            rel_rows.append([r['versionLabel'], 'Predecessor', p.get('actId'), p.get('relType'), p.get('lagDays')])
        for s in (r.get('successors') or []):
            rel_rows.append([r['versionLabel'], 'Successor', s.get('actId'), s.get('relType'), s.get('lagDays')])
    _write_table(ws2, header_row2, ['Version', 'Direction', 'Other Activity (raw id, this version only)', 'Relationship Type', 'Lag (days)'], rel_rows, text_cols=[2])
    return _finish(wb)


# ─── Criticality & Float Trends ─────────────────────────────────────────────

def generate_criticality_trend_excel(trend: Dict[str, Any], project_name: str, period_label: str) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = 'Criticality Trend'[:31]
    header_row = _write_header(ws, project_name, 'Historical Criticality & Float Trends', [
        f'Period: {period_label}', f'Criticality Basis: {trend.get("criticalityBasis")}',
    ])
    columns = ['Version', 'Data Date', 'Total Activities', 'Critical Count (Total Float <= 0)', 'Negative Float Count',
               'Longest Path Verified Count', 'Longest Path Coverage %']
    rows = []
    for p in trend['points']:
        lp = p['longestPathCoverage']
        rows.append([
            p['versionLabel'], p['dataDate'], p['totalActivityCount'], p['criticalCount'], p['negativeFloatCount'],
            lp['verifiedCount'] if lp['verifiedCount'] else None, lp['coveragePct'] if lp['verifiedCount'] else None,
        ])
    _write_table(ws, header_row, columns, rows, date_cols=[1])

    ws2 = wb.create_sheet('Step Transitions'[:31])
    header_row2 = _write_header(ws2, project_name, 'Step-by-Step Transitions (adjacent versions only)', [f'Period: {period_label}'])
    columns2 = ['From Version', 'To Version', 'Activities Added', 'Activities Removed', 'Newly Critical',
                'No Longer Critical', 'Became Longest Path', 'Left Longest Path', 'Both Sides Verified LP Count']
    rows2 = []
    points_by_id = {p['versionId']: p for p in trend['points']}
    for s in trend['steps']:
        from_label = points_by_id.get(s['fromVersionId'], {}).get('versionLabel', s['fromVersionId'])
        to_label = points_by_id.get(s['toVersionId'], {}).get('versionLabel', s['toVersionId'])
        meaningful = s['bothSidesVerifiedLongestPathCount'] > 0
        rows2.append([
            from_label, to_label, s['activitiesAdded'], s['activitiesRemoved'], s['newlyCritical'], s['noLongerCritical'],
            s['becameOnLongestPath'] if meaningful else None, s['leftLongestPath'] if meaningful else None, s['bothSidesVerifiedLongestPathCount'],
        ])
    _write_table(ws2, header_row2, columns2, rows2)
    return _finish(wb)


# ─── Relationship / Calendar / WBS changes ──────────────────────────────────

def generate_relationship_changes_excel(result: Dict[str, Any], project_name: str, reference_label: str, comparison_label: str) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = 'Relationship Changes'[:31]
    header_row = _write_header(ws, project_name, 'Schedule Logic Intelligence — Relationship Changes', [f'Reference: {reference_label}', f'Comparison: {comparison_label}'])
    columns = ['Change Type', 'Predecessor ID', 'Successor ID', 'Relationship Type', 'Previous Type', 'Current Type', 'Previous Lag (days)', 'Current Lag (days)', 'Notes']
    rows: List[List[Any]] = []
    for r in result['added']:
        rows.append(['Added', r['predecessorId'], r['successorId'], r['relationshipType'], None, None, None, r['lagDays'], None])
    for r in result['removed']:
        rows.append(['Removed', r['predecessorId'], r['successorId'], r['relationshipType'], None, None, r['lagDays'], None, None])
    for r in result['typeChanged']:
        rows.append(['Type Changed', r['predecessorId'], r['successorId'], None, r['previousType'], r['currentType'], None, None, None])
    for r in result['lagChanged']:
        rows.append(['Lag Changed', r['predecessorId'], r['successorId'], r['relationshipType'], None, None, r['previousLagDays'], r['currentLagDays'], None])
    for r in result['unmatchedReferences']:
        rows.append(['Unmatched Reference', r['predecessorId'], r['successorId'], r['relationshipType'], None, None, None, r['lagDays'], f"Endpoint not present in both versions ({r['side']})"])
    for r in result['danglingRelationships']:
        rows.append(['Dangling Reference', r['activityId'], None, None, None, None, None, None, f"Unresolved {r['direction']} reference in {r['version']} version (raw id {r['unresolvedActId']})"])
    _write_table(ws, header_row, columns, rows, text_cols=[1, 2])
    return _finish(wb)


def generate_calendar_changes_excel(assignments: Dict[str, Any], definitions: Dict[str, Any], project_name: str, reference_label: str, comparison_label: str) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = 'Calendar Assignments'[:31]
    header_row = _write_header(ws, project_name, 'Calendar Intelligence — Assignment Changes', [f'Reference: {reference_label}', f'Comparison: {comparison_label}'])
    _write_table(ws, header_row, ['Activity ID', 'Previous Calendar', 'Current Calendar'],
                 [[a['activityId'], a['previousCalendar'], a['currentCalendar']] for a in assignments['assignmentChanges']], text_cols=[0])

    ws2 = wb.create_sheet('Calendar Definitions'[:31])
    header_row2 = _write_header(ws2, project_name, 'Calendar Intelligence — Definition Changes', [f'Reference: {reference_label}', f'Comparison: {comparison_label}'])
    rows2: List[List[Any]] = []
    for c in definitions['added']:
        rows2.append(['Added', c['name'], c.get('calendarType'), None, None])
    for c in definitions['removed']:
        rows2.append(['Removed', c['name'], c.get('calendarType'), None, None])
    for c in definitions['changed']:
        field_summary = '; '.join(f"{k}: {v['previous']}→{v['current']}" for k, v in (c.get('fieldChanges') or {}).items())
        rows2.append(['Changed', c['name'], None, field_summary or None, workweek_summary(c)])
    _write_table(ws2, header_row2, ['Change Type', 'Calendar Name', 'Calendar Type', 'Field Changes', 'Workweek/Exceptions'], rows2)
    return _finish(wb)


def workweek_summary(c: Dict[str, Any]) -> Optional[str]:
    if c.get('workweekComparisonStatus') != 'COMPARED':
        return 'Unavailable — insufficient calendar detail on one or both sides'
    parts = []
    if c.get('workweekChanged'):
        parts.append('Workweek changed')
    delta = c.get('exceptionsDelta')
    if delta:
        parts.append(f"Exceptions +{delta['added']}/-{delta['removed']}")
    return '; '.join(parts) if parts else 'No change'


def generate_wbs_changes_excel(result: Dict[str, Any], project_name: str, reference_label: str, comparison_label: str) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = 'WBS Changes'[:31]
    header_row = _write_header(ws, project_name, 'WBS Intelligence — Structural Changes', [
        f'Reference: {reference_label}', f'Comparison: {comparison_label}', result['coverageNote'],
    ])
    columns = ['Change Type', 'WBS Code', 'Name/Path', 'Previous Parent/Code', 'Current Parent/Code', 'Notes']
    rows: List[List[Any]] = []
    for w in result['added']:
        rows.append(['Added', w['wbsCode'], w.get('path') or w.get('name'), None, None, None])
    for w in result['removed']:
        rows.append(['Removed', w['wbsCode'], w.get('path') or w.get('name'), None, None, None])
    for w in result['candidateRenames']:
        rows.append(['Candidate Rename', w['currentCode'], None, w['previousCode'], w['currentCode'], 'Same internal WBS id — verify against source schedule'])
    for w in result['parentHierarchyChanged']:
        rows.append(['Parent Hierarchy Changed', w['wbsCode'], None, w.get('previousParentWbsId'), w.get('currentParentWbsId'), None])
    for w in result['activitiesMoved']:
        rows.append(['Observed WBS Path Change', w['activityId'], None, w['previousWbsCode'], w['currentWbsCode'],
                      'Resolved WBS path differs — not necessarily an individual reassignment; may be inherited from a parent-level restructuring (see coverage note above)'])
    _write_table(ws, header_row, columns, rows, text_cols=[1])
    return _finish(wb)


# ─── Historical Executive Summary ───────────────────────────────────────────

def generate_executive_summary_excel(overview: Dict[str, Any], project_name: str) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = 'Executive Summary'[:31]
    period = overview['historicalAnalysisPeriod']
    header_row = _write_header(ws, project_name, 'Historical Executive Overview', [
        f'Analysis Period: {period.get("startDataDate")} to {period.get("endDataDate")}',
        f'Versions Analyzed: {period.get("versionsAnalyzedCount")}',
        f'Baseline Supplied: {"Yes" if overview.get("hasBaseline") else "No"}',
    ])
    ci = overview['completionIndicators']
    summary_rows = [
        ['Net Newly Critical (whole period)', ci.get('netNewlyCriticalCount')],
        ['Net No Longer Critical (whole period)', ci.get('netNoLongerCriticalCount')],
        ['Net Activities Added', ci.get('netActivitiesAdded')],
        ['Net Activities Removed', ci.get('netActivitiesRemoved')],
        ['Relationship Changes Added', overview['relationshipChangeSummary']['addedCount']],
        ['Relationship Changes Removed', overview['relationshipChangeSummary']['removedCount']],
        ['Calendar Assignment Changes', overview['calendarChangeSummary']['assignmentChangedCount']],
        ['WBS Nodes Added', overview['wbsChangeSummary']['addedCount']],
        ['WBS Nodes Removed', overview['wbsChangeSummary']['removedCount']],
        ['Observed WBS Path Changes (not necessarily individual reassignment)', overview['wbsChangeSummary']['activitiesMovedCount']],
        ['Contractual Milestones Tracked', overview['milestoneSummary']['contractualMilestoneCount']],
    ]
    _write_table(ws, header_row, ['Metric', 'Value'], summary_rows)

    ws2 = wb.create_sheet('Contractual Milestones'[:31])
    header_row2 = _write_header(ws2, project_name, 'Contractual Milestone Summary', [])
    rows2 = [[m['activityId'], m['activityName'], m.get('peakDelayDays'), m.get('currentDelayDays'), m.get('latestRecoveryDays'), 'Yes' if m.get('hasBaseline') else 'No']
             for m in overview['milestoneSummary']['milestones']]
    _write_table(ws2, header_row2, ['Activity ID', 'Activity Name', 'Peak Delay (days)', 'Current Delay (days)', 'Latest Recovery (days)', 'Has Baseline'], rows2, text_cols=[0])

    ws3 = wb.create_sheet('Data Quality'[:31])
    header_row3 = _write_header(ws3, project_name, 'Data Quality & Coverage Limitations', [])
    _write_table(ws3, header_row3, ['Warning'], [[w] for w in overview.get('dataQualityWarnings', [])])
    return _finish(wb)
