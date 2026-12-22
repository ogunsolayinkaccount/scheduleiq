"""
Professional Weekly Executive Briefing and Weekly Schedule Narrative —
ScheduleIQ 2.0 Phase 5D items 6/7.

Both functions here do exactly ONE thing: reorganize the Copilot's own
already-computed, bounded evidence list (copilot_evidence.py) into named
sections. NEITHER function recalculates a score, date, float, or
classification — every figure already came from an existing
deterministic engine before it ever reached this module. A section with
no matching evidence reports an explicit "Unavailable" reason, never a
blank or fabricated value.
"""
from __future__ import annotations

from typing import Any, Dict, List

from .copilot_evidence import CONFIDENCE_UNAVAILABLE

_UNAVAILABLE_TEXT = 'Unavailable for this project/version.'


def _items(evidence: List[Dict[str, Any]], source_module: str) -> List[Dict[str, Any]]:
    return [e for e in evidence if e['sourceModule'] == source_module]


def _available(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [i for i in items if i['confidence'] != CONFIDENCE_UNAVAILABLE and i['metricValue'] != 'Unavailable']


def _delay_radar_evidence_was_truncated(delay_radar_items: List[Dict[str, Any]]) -> bool:
    """Phase 5D honesty fix — build_delay_radar_evidence bounds its
    per-warning items to the TOP N by riskScore ACROSS ALL CATEGORIES
    combined. A category that scores lower than others (e.g. LOGIC_
    CHANGE vs. FLOAT_EROSION) can be entirely absent from that bounded
    list even when the real register has thousands of that category —
    confirmed on real Project Barn data (1,747 real LOGIC_CHANGE
    warnings existed, zero appeared in the bounded top-8). Any section
    below that filters delay_radar evidence BY CATEGORY must disclose
    this when its own category-filtered result is empty, never imply
    "zero of this category exist" when the truth is "truncated out"."""
    coverage_item = next((i for i in delay_radar_items if i['metricName'] == 'detailedWarningsCoverage'), None)
    return bool(coverage_item and 'Only the top' in (coverage_item.get('limitations') or ''))


def _findings_text(items: List[Dict[str, Any]], empty_reason: str = _UNAVAILABLE_TEXT, truncation_risk: bool = False) -> Dict[str, Any]:
    available = _available(items)
    if not available:
        unavailable_reason = next((i.get('limitations') for i in items if i.get('limitations')), empty_reason)
        if truncation_risk:
            unavailable_reason += (
                ' This reflects only the bounded, highest-scored evidence included in this report — it does NOT '
                'confirm zero such items exist in the full register; see totalActiveWarnings/detailedWarningsCoverage.'
            )
        return {'available': False, 'reason': unavailable_reason, 'findings': []}
    return {
        'available': True,
        'findings': [f"{i['metricName']}: {i['metricValue']}" + (f" {i['unit']}" if i.get('unit') else '') for i in available],
        'evidenceIds': [i['evidenceId'] for i in available],
    }


def build_executive_briefing(evidence: List[Dict[str, Any]], project_meta: Dict[str, Any], version_meta: Dict[str, Any]) -> Dict[str, Any]:
    """The 14-section structured report — ScheduleIQ 2.0 Phase 5D item
    6. `evidence` should be the FULL evidence list from a weekly_briefing
    intent request (all 9 modules) — a narrower evidence set still
    produces a valid report, just with more sections correctly reporting
    "Unavailable" rather than silently omitting themselves."""
    delay_radar = _items(evidence, 'delay_radar')
    quality_gate = _items(evidence, 'quality_gate')
    time_machine = _items(evidence, 'time_machine')
    critical_path = _items(evidence, 'critical_path')
    lookahead = _items(evidence, 'lookahead')
    field_manpower = _items(evidence, 'field_manpower')
    cost_evm = _items(evidence, 'cost_evm')
    recovery_simulator = _items(evidence, 'recovery_simulator')
    risk_register = _items(evidence, 'risk_register')

    milestone_items = (
        [i for i in time_machine if i['metricName'] == 'milestoneForecastFinish']
        + [i for i in delay_radar if (i.get('navigationContext') or {}).get('category') == 'MILESTONE_FORECAST_DETERIORATION']
    )
    float_items = [i for i in delay_radar if (i.get('navigationContext') or {}).get('category') in ('FLOAT_EROSION', 'PROCUREMENT_RISK')] + critical_path
    priority_risk_items = [i for i in delay_radar if i['metricName'] not in ('totalActiveWarnings', 'uniqueAffectedEntities', 'historicalFindingsExcludedFromActiveRisk', 'detailedWarningsCoverage')] + risk_register
    procurement_items = [i for i in delay_radar if (i.get('navigationContext') or {}).get('category') == 'PROCUREMENT_RISK']
    reliability_items = [i for i in time_machine if 'ReliabilityPct' in i['metricName']]

    quality_score_item = next((i for i in quality_gate if i['metricName'] == 'overallQualityScore'), None)
    warning_count_item = next((i for i in delay_radar if i['metricName'] == 'totalActiveWarnings'), None)
    critical_count_item = next((i for i in critical_path if i['metricName'] == 'totalFloatCriticalActivityCount'), None)

    executive_summary_parts = []
    if critical_count_item and critical_count_item['metricValue'] != 'Unavailable':
        executive_summary_parts.append(f"{critical_count_item['metricValue']} Total-Float-critical activities")
    if warning_count_item and warning_count_item['metricValue'] != 'Unavailable':
        executive_summary_parts.append(f"{warning_count_item['metricValue']} active Delay Radar warnings")
    if quality_score_item and quality_score_item['metricValue'] != 'Unavailable':
        executive_summary_parts.append(f"a schedule quality score of {quality_score_item['metricValue']}")
    executive_summary = (
        ('This update shows ' + ', '.join(executive_summary_parts) + '.') if executive_summary_parts
        else 'Insufficient evidence was available to generate an executive summary for this project/version.'
    )

    recommended_investigations = []
    if critical_count_item and isinstance(critical_count_item['metricValue'], (int, float)) and critical_count_item['metricValue'] > 0:
        recommended_investigations.append(f"Review the {critical_count_item['metricValue']} Total-Float-critical activities for recoverable causes.")
    if warning_count_item and isinstance(warning_count_item['metricValue'], (int, float)) and warning_count_item['metricValue'] > 0:
        recommended_investigations.append('Review the Predictive Delay Radar register for priority warnings requiring acknowledgement.')
    if procurement_items:
        recommended_investigations.append('Review procurement-classified activities for material/delivery exposure.')
    if not recommended_investigations:
        recommended_investigations.append('No specific investigations are indicated by the available evidence.')

    return {
        'reportType': 'EXECUTIVE_BRIEFING',
        'project': project_meta, 'version': version_meta,
        'sections': {
            'executiveSummary': {'text': executive_summary},
            'projectAndDataDate': {'project': project_meta, 'version': version_meta},
            'milestoneAndTurnoverStatus': _findings_text(milestone_items, 'No imported schedule milestones were found in scope.'),
            'baselineAndForecastMovement': _findings_text(reliability_items, 'No designated baseline/insufficient version history for forecast-movement reliability.'),
            'criticalityAndFloatConcerns': _findings_text(float_items, truncation_risk=_delay_radar_evidence_was_truncated(delay_radar)),
            'priorityRiskIndicators': _findings_text(priority_risk_items, truncation_risk=_delay_radar_evidence_was_truncated(delay_radar)),
            'procurementExposure': _findings_text(procurement_items, 'No procurement-classified activities were found at risk.', truncation_risk=_delay_radar_evidence_was_truncated(delay_radar)),
            'scheduleCommitmentReliability': _findings_text(reliability_items, 'Insufficient version history for a reliability calculation.'),
            'fourWeekLookahead': _findings_text(lookahead),
            'fieldAndManpowerFindings': _findings_text(field_manpower),
            'costAndEvmFindings': _findings_text(cost_evm),
            'existingRecoveryOptions': _findings_text(recovery_simulator, 'No saved recovery scenarios exist for this project/version.'),
            'recommendedManagementInvestigations': {'available': True, 'findings': recommended_investigations},
            'supportingEvidenceAndLimitations': {
                'evidenceCount': len(evidence),
                'evidenceIds': [e['evidenceId'] for e in evidence],
                'limitations': sorted({e['limitations'] for e in evidence if e.get('limitations')}),
            },
        },
    }


def build_weekly_schedule_narrative(evidence: List[Dict[str, Any]], project_meta: Dict[str, Any], version_meta: Dict[str, Any]) -> Dict[str, Any]:
    """The senior-scheduler-focused narrative — ScheduleIQ 2.0 Phase 5D
    item 7. A DIFFERENT shape from the executive briefing (never the
    same report under two names) — oriented around observed schedule
    MOVEMENT and open items the project team must address, never a
    claim about who or what caused a delay."""
    delay_radar = _items(evidence, 'delay_radar')
    time_machine = _items(evidence, 'time_machine')
    critical_path = _items(evidence, 'critical_path')
    lookahead = _items(evidence, 'lookahead')
    risk_register = _items(evidence, 'risk_register')

    logic_constraint_items = [i for i in delay_radar if (i.get('navigationContext') or {}).get('category') in ('LOGIC_CHANGE', 'CONSTRAINT_RISK', 'CALENDAR_ASSIGNMENT_CHANGE')]
    milestone_items = [i for i in time_machine if i['metricName'] == 'milestoneForecastFinish']
    critical_items = [i for i in critical_path if i['metricName'] == 'totalFloat']
    float_erosion_items = [i for i in delay_radar if (i.get('navigationContext') or {}).get('category') == 'FLOAT_EROSION']

    lp_coverage_item = next((i for i in critical_path if i['metricName'] == 'verifiedLongestPathActivityCount'), None)
    outstanding_info = []
    if not milestone_items:
        outstanding_info.append('No imported schedule milestones were found — confirm milestone designation with the scheduling team.')
    if lp_coverage_item is not None and lp_coverage_item['confidence'] == 'UNAVAILABLE':
        outstanding_info.append('No verified Longest Path coverage exists in this schedule — confirm driving_path_flag export settings with the scheduling software/team.')
    if not outstanding_info:
        outstanding_info.append('No outstanding information gaps were identified from the available evidence.')

    return {
        'reportType': 'WEEKLY_SCHEDULE_NARRATIVE',
        'project': project_meta, 'version': version_meta,
        'sections': {
            'dataDates': {'currentDataDate': version_meta.get('dataDate'), 'note': 'Prior-update Data Date and approved-baseline context come from the evidence items below, when available.'},
            'completionForecastMovement': _findings_text([i for i in time_machine if 'ReliabilityPct' in i['metricName']], 'Insufficient version history for forecast-movement reliability.'),
            'contractualAndTurnoverMilestoneMovement': _findings_text(milestone_items, 'No imported schedule milestones were found.'),
            'criticalAndNearCriticalActivities': _findings_text(critical_items, 'No verified Total-Float-critical activities in scope.'),
            'materialActivityForecastChanges': _findings_text(float_erosion_items, 'No float-erosion warnings in scope.', truncation_risk=_delay_radar_evidence_was_truncated(delay_radar)),
            'progressAndCommitmentReliability': _findings_text([i for i in time_machine if 'ReliabilityPct' in i['metricName']]),
            'observedLogicAndConstraintChanges': _findings_text(
                logic_constraint_items, 'No logic/constraint/calendar changes observed in this version range.',
                truncation_risk=_delay_radar_evidence_was_truncated(delay_radar),
            ),
            'procurementExposure': _findings_text(
                [i for i in delay_radar if (i.get('navigationContext') or {}).get('category') == 'PROCUREMENT_RISK'],
                'No procurement-classified activities at risk.', truncation_risk=_delay_radar_evidence_was_truncated(delay_radar),
            ),
            'fourWeekLookahead': _findings_text(lookahead),
            'riskRegisterStatus': _findings_text(risk_register),
            'outstandingInformationRequired': {'available': True, 'findings': outstanding_info},
            'analyticalLimitations': {
                'available': True,
                'findings': sorted({e['limitations'] for e in evidence if e.get('limitations')}),
            },
        },
    }
