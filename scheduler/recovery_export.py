"""
Recovery Scenario Simulator — Excel Exports (ScheduleIQ 2.0 Phase 3B).

Same discipline as time_machine_export.py: these functions hand back
exactly the already-computed result dicts recovery_engine.py's
run_scenario/compute_control_run/compare_recovery_scenarios already
produced — nothing here recalculates a date, float, recovery-days
figure, or confidence classification. A missing value is written as the
literal text "Unavailable", never as 0 or a blank cell. The same two
protections apply to every exported cell: spreadsheet formula-injection
guarding (_safe/_display) and an explicit text number format for every
Activity ID column, so a scenario built from a real P6 import carrying
untrusted activity names/notes can never execute a formula on open or
lose a leading zero in an Activity Code.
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


def _sum_dict_values(d: Optional[Dict[str, int]]) -> int:
    return sum((d or {}).values())


# ─── Single Scenario Report ─────────────────────────────────────────────────

def generate_scenario_excel(
    scenario_name: str, project_name: str, source_version_label: str,
    assumptions: List[Dict[str, Any]], result: Dict[str, Any],
) -> bytes:
    """`result` is exactly recovery_engine.run_scenario()'s own return
    value, as persisted on the RecoveryScenario row — never
    recalculated here."""
    wb = Workbook()
    ws = wb.active
    ws.title = 'Scenario Summary'[:31]

    if result.get('available') is False:
        header_row = _write_header(ws, project_name, 'Recovery Scenario — Calculation Blocked', [
            f'Scenario: {scenario_name}', f'Source Version: {source_version_label}',
        ])
        _write_table(ws, header_row, ['Reason'], [[result.get('reason')]])
        return _finish(wb)

    header_row = _write_header(ws, project_name, 'Recovery Scenario Report', [
        f'Scenario: {scenario_name}', f'Source Version: {source_version_label}',
        'ScheduleIQ Scenario Calculation — calculated from the schedule\'s relationship network, '
        'never presented as imported Primavera P6 CPM.',
    ])
    cc = result.get('calendarConfidence') or {}
    summary_rows = [
        ['Control (Unmodified) Forecast Finish', result.get('currentForecastFinish')],
        ['Scenario Forecast Finish', result.get('scenarioForecastFinish')],
        ['Recovery vs. Control (days)', result.get('recoveryDays')],
        ['Affected Activities', len(result.get('affectedActivityIds') or [])],
        ['Unresolved (Circular) Groups', result.get('unresolvedGroups')],
        ['Calendar Usage in CPM', f"{cc.get('activitiesWithCalendar', 0)} of {cc.get('totalActivities', 0)} activities"],
        ['Constraints Applied', _sum_dict_values((result.get('constraintCoverage') or {}).get('applied'))],
        ['Constraints Recorded but Unsupported', _sum_dict_values((result.get('constraintCoverage') or {}).get('unsupported'))],
        ['Out-of-Sequence Activities', (result.get('progressHandling') or {}).get('outOfSequenceCount')],
    ]
    _write_table(ws, header_row, ['Metric', 'Value'], summary_rows)

    warn_row = ws.max_row + 2
    ws.cell(row=warn_row, column=1, value=_safe('Warnings')).font = _HEADER_FONT
    for i, w in enumerate(result.get('warnings') or []):
        ws.cell(row=warn_row + 1 + i, column=1, value=_safe(w))
    disclaimer_row = warn_row + 1 + len(result.get('warnings') or []) + 1
    ws.cell(row=disclaimer_row, column=1, value=_safe(result.get('disclaimer') or ''))

    ws2 = wb.create_sheet('Applied Actions'[:31])
    header_row2 = _write_header(ws2, project_name, 'Applied Scenario Actions', [f'Scenario: {scenario_name}'])
    action_rows = []
    for a in assumptions or []:
        action_rows.append([
            a.get('type'), a.get('activityId'), a.get('predecessorId'), a.get('successorId'),
            a.get('newDuration'), a.get('newLagDays'), a.get('newRelType') or a.get('relType'),
            a.get('delayAmount'), a.get('unit'), a.get('newConstraintType'), a.get('newConstraintDate'),
            a.get('notes'),
        ])
    _write_table(ws2, header_row2, [
        'Action Type', 'Activity ID', 'Predecessor ID', 'Successor ID', 'New Duration',
        'New Lag (days)', 'Relationship Type', 'Delay Amount', 'Unit', 'New Constraint Type',
        'New Constraint Date', 'Notes',
    ], action_rows, text_cols=[1, 2, 3])

    ws3 = wb.create_sheet('Milestone Impact'[:31])
    header_row3 = _write_header(ws3, project_name, 'Milestone Impact', [f'Scenario: {scenario_name}'])
    milestone_rows = [
        [m['activityId'], m.get('activityName'), m.get('currentForecastFinish'), m.get('scenarioForecastFinish'),
         m.get('movementDays'), m.get('currentBaselineVarianceDays'), m.get('scenarioBaselineVarianceDays'), m.get('varianceRecoveredDays')]
        for m in result.get('milestoneImpact') or []
    ]
    _write_table(ws3, header_row3, [
        'Activity ID', 'Activity Name', 'Current Forecast Finish', 'Scenario Forecast Finish',
        'Movement (days)', 'Current Baseline Variance', 'Scenario Baseline Variance', 'Variance Recovered',
    ], milestone_rows, date_cols=[2, 3], text_cols=[0])

    ws4 = wb.create_sheet('Before-After Activities'[:31])
    header_row4 = _write_header(ws4, project_name, 'Before-and-After Activity Comparison', [
        f'Scenario: {scenario_name}',
        'Scoped to activities directly targeted by this scenario, a milestone, or one that genuinely '
        'changed — never the full schedule network.',
    ])
    gantt_rows = [
        [g['activityId'], g.get('activityName'), 'Yes' if g.get('isMilestone') else 'No',
         g.get('currentStart'), g.get('currentFinish'), g.get('scenarioStart'), g.get('scenarioFinish'),
         'Yes' if g.get('currentCritical') else 'No', 'Yes' if g.get('scenarioCritical') else 'No', g.get('movementDays'),
         'Yes' if g.get('hasActualStart') else 'No', 'Yes' if g.get('hasActualFinish') else 'No']
        for g in result.get('ganttComparison') or []
    ]
    _write_table(ws4, header_row4, [
        'Activity ID', 'Activity Name', 'Milestone', 'Before Start', 'Before Finish',
        'After Start', 'After Finish', 'Before Critical', 'After Critical', 'Movement (days)',
        'Before Start Is Actual', 'Before Finish Is Actual',
    ], gantt_rows, date_cols=[3, 4, 5, 6], text_cols=[0])

    ws5 = wb.create_sheet('Side Effects'[:31])
    header_row5 = _write_header(ws5, project_name, 'Risks and Side Effects Summary', [f'Scenario: {scenario_name}'])
    se = result.get('sideEffects') or {}
    side_effect_rows = [
        ['Improved', se.get('improvedCount')], ['Worsened', se.get('worsenedCount')],
        ['Unchanged', se.get('unchangedCount')], ['Newly Critical', se.get('newlyCriticalCount')],
        ['Left Critical Path', se.get('leftCriticalPathCount')],
        ['Newly Negative Float', se.get('newlyNegativeFloatCount')],
        ['Recovered From Negative Float', se.get('recoveredFromNegativeFloatCount')],
    ]
    _write_table(ws5, header_row5, ['Category', 'Activity Count'], side_effect_rows)

    return _finish(wb)


# ─── Scenario Comparison Report ─────────────────────────────────────────────

def generate_scenario_comparison_excel(comparison: Dict[str, Any], project_name: str) -> bytes:
    """`comparison` is exactly recovery_engine.compare_recovery_scenarios()'s
    own return value."""
    wb = Workbook()
    ws = wb.active
    ws.title = 'Scenario Comparison'[:31]

    if not comparison.get('available'):
        header_row = _write_header(ws, project_name, 'Recovery Scenario Comparison — Unavailable', [])
        _write_table(ws, header_row, ['Reason'], [[comparison.get('reason')]])
        return _finish(wb)

    header_row = _write_header(ws, project_name, 'Recovery Scenario Comparison', [
        f'Best Scenario: {next((r["scenarioName"] for r in comparison["rows"] if r["scenarioId"] == comparison.get("bestScenarioId")), "Unavailable")}',
        # Phase 4 item 2 — never let "Best Scenario" stand alone. The
        # caveat is always populated by compare_recovery_scenarios
        # (hard-blocked / positive-recovery / no-recovery cases each get
        # their own explicit text), so this line is never blank here.
        comparison.get('recommendationCaveat') or '',
    ])
    rows = [
        [r['scenarioName'], r.get('importedForecastFinish'), r.get('controlForecastFinish'), r.get('scenarioForecastFinish'),
         r.get('contractualCompletionDate'), r.get('recoveryDaysAgainstControl'), r.get('remainingContractualDelayDays'),
         r.get('newlyCriticalCount'), r.get('affectedActivityCount'), 'Yes' if r['scenarioId'] == comparison.get('bestScenarioId') else 'No']
        for r in comparison.get('rows') or []
    ]
    _write_table(ws, header_row, [
        'Scenario', 'Imported Forecast', 'Control Forecast', 'Scenario Forecast', 'Contractual Completion',
        'Recovery vs. Control (days)', 'Remaining Contractual Delay (days)', 'Newly Critical', 'Affected Activities', 'Best Scenario',
    ], rows, date_cols=[1, 2, 3, 4])

    disclaimer_row = ws.max_row + 2
    ws.cell(row=disclaimer_row, column=1, value=_safe(comparison.get('disclaimer') or ''))
    return _finish(wb)
