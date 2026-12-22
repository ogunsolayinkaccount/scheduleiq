"""
Predictive Delay Radar — Excel Export (ScheduleIQ 2.0 Phase 4C item 5).

Same discipline as recovery_export.py / time_machine_export.py: every
function here hands back exactly the already-computed dicts
delay_radar_engine.py's build_early_warnings()/build_historical_risk_trend()
(and the view's own riskKey/riskRegisterStatus attachment) already
produced — nothing here recalculates a score, date, float, or
classification. A missing value is written as the literal text
"Unavailable", never as 0 or a blank cell. The same two protections
apply to every exported cell: spreadsheet formula-injection guarding
(_safe/_display) and an explicit text number format for every
Activity/Milestone ID column, so a workbook built from a real P6 import
carrying untrusted activity names/notes can never execute a formula on
open or lose a leading zero in an Activity Code.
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
    if isinstance(value, (list, tuple)):
        return _safe('; '.join(str(v) for v in value)) if value else _UNAVAILABLE
    if isinstance(value, bool):
        return 'Yes' if value else 'No'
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


_WARNING_COLUMNS = [
    'Severity', 'Category', 'Entity Type', 'Entity ID', 'Entity Name', 'Risk Score', 'Confidence',
    'Exposure Type', 'Activity Status', 'Data Date', 'Source Version', 'Risk Register Status', 'Reason', 'Evidence', 'Suggested Action',
]


def _warning_row(w: Dict[str, Any]) -> List[Any]:
    status = (w.get('riskRegisterStatus') or {}).get('status') if isinstance(w.get('riskRegisterStatus'), dict) else None
    return [
        w.get('severity'), w.get('category'), w.get('entityType'), w.get('entityId'), w.get('entityName'),
        w.get('riskScore'), w.get('confidence'), w.get('exposureType') or EXPOSURE_ACTIVE_FUTURE_RISK_LABEL,
        w.get('activityStatus'), w.get('dataDate'), w.get('sourceVersionLabel'), status or 'Not acknowledged',
        w.get('reason'), w.get('evidence'), w.get('suggestedAction'),
    ]


EXPOSURE_ACTIVE_FUTURE_RISK_LABEL = 'ACTIVE_FUTURE_RISK'


def generate_delay_radar_excel(
    result: Dict[str, Any], project_name: str,
    historical_trend: Optional[Dict[str, Any]] = None,
) -> bytes:
    """`result` is exactly the dict delay_radar_engine.build_early_warnings()
    returns, after the view has attached each warning's own `riskKey`/
    `riskRegisterStatus` (never recalculated here) — the same already-
    computed-data contract recovery_export.py's functions follow.
    `historical_trend` is exactly build_historical_risk_trend()'s own
    return value, or None if the caller never requested it (an opt-in,
    doubled-cost computation — this export never silently recomputes it)."""
    wb = Workbook()
    ws = wb.active
    ws.title = 'Executive Risk Summary'[:31]

    if not result.get('warnings') and not result.get('available', True):
        header_row = _write_header(ws, project_name, 'Predictive Delay Radar — Unavailable', [])
        _write_table(ws, header_row, ['Reason'], [[result.get('reason')]])
        return _finish(wb)

    _write_executive_summary_sheet(ws, project_name, result)
    _write_register_sheet(wb.create_sheet('Early Warning Register'[:31]), project_name, result, EXPOSURE_ACTIVE_FUTURE_RISK_LABEL, result.get('warnings') or [])
    _write_register_sheet(wb.create_sheet('Historical Findings'[:31]), project_name, result, 'HISTORICAL_FINDING', result.get('historicalFindings') or [],
                           note='Completed-activity findings — reported for lessons-learned review only, never counted as active future risk.')
    _write_milestone_sheet(wb.create_sheet('Milestone Risk'[:31]), project_name, result)
    _write_activity_risk_sheet(wb.create_sheet('Activity Risk'[:31]), project_name, result)
    _write_procurement_sheet(wb.create_sheet('Procurement Risk'[:31]), project_name, result)
    _write_float_erosion_sheet(wb.create_sheet('Float Erosion'[:31]), project_name, result)
    _write_reliability_sheet(wb.create_sheet('Schedule Reliability'[:31]), project_name, result)
    _write_logic_sheet(wb.create_sheet('Logic and Constraint Risk'[:31]), project_name, result)
    _write_historical_trend_sheet(wb.create_sheet('Historical Risk Trends'[:31]), project_name, historical_trend)
    _write_methodology_sheet(wb.create_sheet('Scoring Methodology'[:31]), project_name, result)

    return _finish(wb)


def _write_executive_summary_sheet(ws: Worksheet, project_name: str, result: Dict[str, Any]):
    header_row = _write_header(ws, project_name, 'Predictive Delay Radar — Executive Risk Summary', [
        f"Engine Version: {result.get('engineVersion')}",
        'Evidence-backed early warnings from this project\'s own historical updates — ordinal prioritization '
        'indicators, never fabricated delay probabilities.',
    ])
    by_sev = result.get('countsBySeverity') or {}
    summary_rows = [
        ['Total Early Warnings (Active Future Risk)', result.get('warningCount')],
        ['Unique Affected Entities', result.get('uniqueEntityCount')],
        ['Historical Findings (Completed Activities)', result.get('historicalFindingCount')],
        ['Critical', by_sev.get('CRITICAL', 0)], ['High', by_sev.get('HIGH', 0)],
        ['Medium', by_sev.get('MEDIUM', 0)], ['Low', by_sev.get('LOW', 0)],
        ['Versions Analyzed', len(result.get('versionsAnalyzed') or [])],
        ['Imported Schedule Milestones', result.get('importedMilestoneCount')],
        ['User-Designated Milestones', result.get('userDesignatedMilestoneCount')],
        ['Contractual Milestones', result.get('contractualMilestoneCount')],
    ]
    _write_table(ws, header_row, ['Metric', 'Value'], summary_rows)

    cat_row = ws.max_row + 2
    ws.cell(row=cat_row, column=1, value=_safe('Warnings by Category')).font = _HEADER_FONT
    cat_header = cat_row + 1
    _write_table(ws, cat_header, ['Category', 'Count'],
                 [[cat, count] for cat, count in (result.get('countsByCategory') or {}).items()])


def _write_register_sheet(ws: Worksheet, project_name: str, result: Dict[str, Any], exposure_label: str, warnings: List[dict], note: str = ''):
    extra = [
        'A warning count is NOT a count of unique affected entities — one entity can carry warnings in more '
        'than one category.',
    ]
    if note:
        extra.append(note)
    header_row = _write_header(ws, project_name, 'Early Warning Register', extra)
    rows = [_warning_row(w) for w in warnings]
    _write_table(ws, header_row, _WARNING_COLUMNS, rows, date_cols=[9], text_cols=[3])


def _write_milestone_sheet(ws: Worksheet, project_name: str, result: Dict[str, Any]):
    history = result.get('milestoneHistory') or {}
    header_row = _write_header(ws, project_name, 'Milestone Risk', [
        f"{result.get('importedMilestoneCount')} imported schedule milestone(s), "
        f"{result.get('userDesignatedMilestoneCount')} user-designated, "
        f"{result.get('contractualMilestoneCount')} explicitly marked Contractual Completion. "
        'Contractual status is never inferred from a milestone\'s name or finish date.',
    ])
    warnings_by_id = {w['entityId']: w for w in (result.get('warnings') or []) if w['category'] == 'MILESTONE_FORECAST_DETERIORATION'}
    rows = []
    for m in history.get('milestones') or []:
        present = [r for r in (m.get('rows') or []) if r.get('present')]
        latest = present[-1] if present else {}
        w = warnings_by_id.get(m['activityId'])
        rows.append([
            m['activityId'], m.get('activityName'),
            w.get('milestoneSource') if w else 'IMPORTED_SCHEDULE_MILESTONE',
            w.get('isContractual') if w else False,
            latest.get('finish'), m.get('peakDelayDays'), m.get('currentDelayDays'),
            w.get('riskScore') if w else None, w.get('severity') if w else None,
        ])
    _write_table(ws, header_row, [
        'Milestone ID', 'Milestone Name', 'Source', 'Contractual', 'Current Forecast Finish',
        'Peak Delay (days)', 'Current Delay (days)', 'Risk Score', 'Severity',
    ], rows, date_cols=[4], text_cols=[0])


_ACTIVITY_RISK_CATEGORIES = {'FLOAT_EROSION', 'LOGIC_CHANGE', 'CONSTRAINT_RISK', 'CALENDAR_ASSIGNMENT_CHANGE', 'WBS_PATH_CHANGE', 'PROCUREMENT_RISK'}


def _write_activity_risk_sheet(ws: Worksheet, project_name: str, result: Dict[str, Any]):
    header_row = _write_header(ws, project_name, 'Activity Risk — Aggregated Across All Categories', [
        'Groups every warning category by affected activity — the same aggregation the Activity Risk dashboard '
        'tab presents, never a new calculation.',
    ])
    by_entity: Dict[str, Dict[str, Any]] = {}
    for w in result.get('warnings') or []:
        if w['category'] not in _ACTIVITY_RISK_CATEGORIES:
            continue
        e = by_entity.setdefault(w['entityId'], {'name': w.get('entityName'), 'categories': [], 'maxScore': 0, 'maxSeverity': 'LOW'})
        e['categories'].append(w['category'])
        if w['riskScore'] > e['maxScore']:
            e['maxScore'] = w['riskScore']
            e['maxSeverity'] = w['severity']
    rows = [
        [aid, e['name'], len(e['categories']), ', '.join(sorted(set(e['categories']))), e['maxScore'], e['maxSeverity']]
        for aid, e in by_entity.items()
    ]
    rows.sort(key=lambda r: -r[4])
    _write_table(ws, header_row, ['Activity ID', 'Activity Name', 'Warning Category Count', 'Categories', 'Highest Risk Score', 'Highest Severity'], rows, text_cols=[0])


def _write_procurement_sheet(ws: Worksheet, project_name: str, result: Dict[str, Any]):
    procurement = result.get('procurementRisk') or {}
    header_row = _write_header(ws, project_name, 'Procurement Risk', [
        f"{procurement.get('verifiedCount', 0)} classified from verified source metadata, "
        f"{procurement.get('inferredCount', 0)} inferred from activity-name keyword matching — review inferred "
        'classifications before relying on them.',
    ])
    class_rows = [
        [c['activityId'], c['activityName'], c['procurementPhase'], c['classificationSource']]
        for c in procurement.get('classifications') or []
    ]
    _write_table(ws, header_row, ['Activity ID', 'Activity Name', 'Procurement Phase', 'Classification Source'], class_rows, text_cols=[0])

    warn_row = ws.max_row + 2
    ws.cell(row=warn_row, column=1, value=_safe('Procurement Risk Warnings')).font = _HEADER_FONT
    _write_table(ws, warn_row + 1, _WARNING_COLUMNS, [_warning_row(w) for w in procurement.get('warnings') or []], date_cols=[9], text_cols=[3])

    exposure_rows = [
        [e['procurementActivityId'], e['procurementActivityName'], e['procurementPhase'], e['classificationSource'], e['downstreamActivityRawId'], e['relationshipType']]
        for e in procurement.get('installationExposure') or []
    ]
    exp_row = ws.max_row + 2
    ws.cell(row=exp_row, column=1, value=_safe('Downstream Installation Exposure (real relationship edges only)')).font = _HEADER_FONT
    _write_table(ws, exp_row + 1, ['Procurement Activity ID', 'Procurement Activity Name', 'Phase', 'Classification Source', 'Downstream Activity (Raw ID)', 'Relationship Type'], exposure_rows, text_cols=[0])


def _write_float_erosion_sheet(ws: Worksheet, project_name: str, result: Dict[str, Any]):
    summary = result.get('floatErosionSummary')
    if not result.get('floatErosionAvailable') or not summary:
        header_row = _write_header(ws, project_name, 'Float Erosion — Unavailable', [])
        _write_table(ws, header_row, ['Reason'], [[result.get('floatErosionUnavailableReason')]])
        return
    header_row = _write_header(ws, project_name, 'Float Erosion', [])
    summary_rows = [
        ['Activities Tracked', summary.get('activitiesTracked')], ['Newly Critical', summary.get('newlyCriticalCount')],
        ['Newly Negative Float', summary.get('newlyNegativeFloatCount')], ['Persistent Negative Float', summary.get('persistentNegativeFloatCount')],
        ['Repeated Erosion', summary.get('repeatedErosionCount')], ['Active Warnings', summary.get('activeWarningCount')],
        ['Historical Findings', summary.get('historicalFindingCount')],
    ]
    _write_table(ws, header_row, ['Metric', 'Value'], summary_rows)

    warn_row = ws.max_row + 2
    ws.cell(row=warn_row, column=1, value=_safe('Float Erosion Warnings (Active + Historical)')).font = _HEADER_FONT
    float_warnings = [w for w in (result.get('warnings') or []) + (result.get('historicalFindings') or []) if w['category'] == 'FLOAT_EROSION']
    _write_table(ws, warn_row + 1, _WARNING_COLUMNS, [_warning_row(w) for w in float_warnings], date_cols=[9], text_cols=[3])


def _write_reliability_sheet(ws: Worksheet, project_name: str, result: Dict[str, Any]):
    reliability = result.get('scheduleReliability') or {}
    if not reliability.get('available'):
        header_row = _write_header(ws, project_name, 'Schedule Reliability — Insufficient History', [])
        _write_table(ws, header_row, ['Reason', 'Detail'], [[reliability.get('reason'), reliability.get('detail')]])
        return
    header_row = _write_header(ws, project_name, 'Schedule Reliability', [])
    summary_rows = [
        ['Start Reliability %', reliability.get('startReliabilityPct')], ['Finish Reliability %', reliability.get('finishReliabilityPct')],
        ['Total Planned Starts', reliability.get('totalPlannedStarts')], ['Total Actual Starts', reliability.get('totalActualStarts')],
        ['Total Planned Finishes', reliability.get('totalPlannedFinishes')], ['Total Actual Finishes', reliability.get('totalActualFinishes')],
        ['Observation Window Steps', reliability.get('observationWindowStepCount')],
    ]
    _write_table(ws, header_row, ['Metric', 'Value'], summary_rows)

    step_row = ws.max_row + 2
    ws.cell(row=step_row, column=1, value=_safe('Pairwise Steps')).font = _HEADER_FONT
    step_rows = [
        [s.get('fromDataDate'), s.get('toDataDate'), s.get('observationWindowDays'),
         (s.get('reliability') or {}).get('startReliabilityPct'), (s.get('reliability') or {}).get('finishReliabilityPct')]
        for s in reliability.get('steps') or []
    ]
    _write_table(ws, step_row + 1, ['From Data Date', 'To Data Date', 'Window (days)', 'Start Reliability %', 'Finish Reliability %'], step_rows, date_cols=[0, 1])


def _write_logic_sheet(ws: Worksheet, project_name: str, result: Dict[str, Any]):
    logic = result.get('logicAndConstraintRisk') or {}
    if not logic.get('available'):
        header_row = _write_header(ws, project_name, 'Logic and Constraint Risk — Unavailable', [])
        _write_table(ws, header_row, ['Reason'], [[logic.get('reason')]])
        return
    header_row = _write_header(ws, project_name, 'Logic and Constraint Risk', [
        'WBS path changes are OBSERVED only — never a confirmed individual relocation (may reflect inherited '
        'parent-WBS restructuring).',
    ])
    quality = logic.get('qualityTrend')
    quality_rows = []
    if quality:
        quality_rows = [
            ['First Score', quality.get('firstScore')], ['Last Score', quality.get('lastScore')],
            ['Deteriorated', quality.get('deteriorated')], ['Deterioration Threshold', quality.get('deteriorationThreshold')],
        ]
    _write_table(ws, header_row, ['Quality Trend Metric', 'Value'], quality_rows)

    warn_row = ws.max_row + 2
    ws.cell(row=warn_row, column=1, value=_safe('Logic, Constraint, Calendar, WBS, and Quality Warnings')).font = _HEADER_FONT
    _write_table(ws, warn_row + 1, _WARNING_COLUMNS, [_warning_row(w) for w in logic.get('warnings') or []], date_cols=[9], text_cols=[3])


def _write_historical_trend_sheet(ws: Worksheet, project_name: str, trend: Optional[Dict[str, Any]]):
    if trend is None:
        header_row = _write_header(ws, project_name, 'Historical Risk Trends — Not Requested', [
            'This export was generated without the opt-in Historical Risk Trend comparison '
            '(roughly doubles computation cost) — re-export with that option enabled to include it.',
        ])
        _write_table(ws, header_row, ['Note'], [['Historical Risk Trend not requested for this export.']])
        return
    if not trend.get('available'):
        header_row = _write_header(ws, project_name, 'Historical Risk Trends — Unavailable', [])
        _write_table(ws, header_row, ['Reason'], [[trend.get('reason')]])
        return
    header_row = _write_header(ws, project_name, 'Historical Risk Trends', [trend.get('caveat') or ''])
    summary_rows = [
        ['Newly Detected', trend.get('newlyDetectedCount')], ['Persistent', trend.get('persistentCount')],
        ['No Longer Detected', trend.get('noLongerDetectedCount')],
        ['Current Warning Count', trend.get('currentWarningCount')], ['Previous Warning Count', trend.get('previousWarningCount')],
    ]
    _write_table(ws, header_row, ['Metric', 'Value'], summary_rows)

    for label, key in (('Newly Detected', 'newlyDetected'), ('Persistent', 'persistent'), ('No Longer Detected', 'noLongerDetected')):
        section_row = ws.max_row + 2
        ws.cell(row=section_row, column=1, value=_safe(label)).font = _HEADER_FONT
        _write_table(ws, section_row + 1, _WARNING_COLUMNS, [_warning_row(w) for w in trend.get(key) or []], date_cols=[9], text_cols=[3])


def _write_methodology_sheet(ws: Worksheet, project_name: str, result: Dict[str, Any]):
    methodology = result.get('methodology') or {}
    header_row = _write_header(ws, project_name, 'Scoring Methodology and Limitations', [])
    rows = [
        ['Risk Scoring', methodology.get('riskScoring')],
        ['Warning Count Caveat', methodology.get('warningCountCaveat')],
        ['Same-Day Revision Handling', methodology.get('sameDayRevisionHandling')],
        ['Milestone Deterioration Threshold (consecutive updates)', methodology.get('milestoneDeteriorationThreshold')],
        ['Near-Critical Float Threshold (days)', methodology.get('nearCriticalFloatThresholdDays')],
        ['Minimum Versions for Reliability', methodology.get('minimumVersionsForReliability')],
    ]
    _write_table(ws, header_row, ['Item', 'Description'], rows)

    conf_row = ws.max_row + 2
    ws.cell(row=conf_row, column=1, value=_safe('Confidence Vocabulary')).font = _HEADER_FONT
    conf_rows = [[level, text] for level, text in (methodology.get('confidenceVocabulary') or {}).items()]
    _write_table(ws, conf_row + 1, ['Confidence Level', 'Meaning'], conf_rows)

    # Final checkpoint verification gap fix — the JSON API's own
    # observationPeriods (documenting which same-day revisions were
    # collapsed to one observation point, and which raw version id was
    # kept) was never previously surfaced in the exported workbook.
    # Every raw version is still listed — this table only documents the
    # collapse, never hides a version.
    periods = result.get('observationPeriods') or []
    period_row = ws.max_row + 2
    ws.cell(row=period_row, column=1, value=_safe('Observation Periods (Same-Day Revision Collapse)')).font = _HEADER_FONT
    period_rows = [
        [p.get('observationDataDate'), ', '.join(str(v) for v in (p.get('versionIds') or [])), p.get('keptVersionId'), p.get('isSameDayRevision')]
        for p in periods
    ]
    _write_table(ws, period_row + 1, ['Observation Data Date', 'Raw Version IDs', 'Kept Version ID', 'Same-Day Revision'], period_rows, date_cols=[0])
