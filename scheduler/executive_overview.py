"""
Historical Executive Overview — ScheduleIQ 2.0 Phase 2D.

Pure orchestration only: every figure here is produced by calling the
EXISTING time_machine_history.py / schedule_logic_intelligence.py
engines (already covered by their own test suites) and assembling their
results into one consolidated payload. Nothing in this module computes a
date, float, criticality, or relationship/calendar/WBS change itself —
see each called function's own docstring for how that figure is derived
and what it deliberately does NOT claim.

Reuses the Observed / Potential Contributor / Verified Driver framing
established in update_intelligence.py / timeMachineFormat.ts: every
figure here is an OBSERVED fact about the schedule data across the
period, never a causal claim about why something moved.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from . import time_machine_history as tmh
from . import schedule_logic_intelligence as sli


def build_executive_overview(
    project_name: str,
    versions: List[Dict[str, Any]],
    contractual_milestones: List[Dict[str, str]],
    baseline_activities: Optional[List[dict]] = None,
    wbs: Optional[str] = None, area: Optional[str] = None,
) -> Dict[str, Any]:
    """`versions` — oldest-first [{versionId, versionLabel, dataDate,
    activities}], same shape every Phase 2C/2D endpoint already uses.
    `contractual_milestones` — [{activityId, activityName}] for the
    project's own designated contractual milestones (MilestoneDefinition
    rows) — the view layer's responsibility to resolve, never guessed
    from a milestone's name here. `baseline_activities` — an explicit
    baseline SCHEDULE VERSION's activities, optional, same meaning as
    build_milestone_history's own parameter."""
    first, last = versions[0], versions[-1]

    trend = tmh.build_version_trend(versions, wbs=wbs, area=area)
    # A single first->last step, reusing the SAME engine, to summarize
    # the WHOLE period's net movement without a second calculation path.
    whole_period_trend = tmh.build_version_trend([first, last], wbs=wbs, area=area)
    whole_period_step = whole_period_trend['steps'][0] if whole_period_trend['steps'] else None

    milestone_ids = [m['activityId'] for m in contractual_milestones]
    milestone_history = tmh.build_milestone_history(versions, milestone_ids, baseline_activities) if milestone_ids else {'milestones': []}

    relationship_changes = sli.compare_relationships(first['activities'], last['activities'])
    calendar_assignment_changes = sli.compare_calendar_assignments(first['activities'], last['activities'])
    wbs_changes = sli.compare_wbs(first['activities'], last['activities'])

    first_coverage = tmh.longest_path_coverage(first['activities'])
    last_coverage = tmh.longest_path_coverage(last['activities'])

    data_quality_warnings = []
    if last_coverage['verifiedCount'] == 0:
        data_quality_warnings.append('Verified Longest Path coverage is 0% as of the most recent version in this period — Longest Path transition counts below are not meaningful.')
    if not milestone_ids:
        data_quality_warnings.append('No contractual milestones are designated for this project — milestone delay/recovery figures below are empty by construction, not because nothing moved.')
    data_quality_warnings.append(wbs_changes['coverageNote'])

    return {
        'engineVersion': tmh.ENGINE_VERSION,
        'projectName': project_name,
        'historicalAnalysisPeriod': {'startDataDate': first['dataDate'], 'endDataDate': last['dataDate'], 'versionsAnalyzedCount': len(versions)},
        'hasBaseline': bool(baseline_activities),
        'completionIndicators': {
            'netNewlyCriticalCount': whole_period_step['newlyCritical'] if whole_period_step else None,
            'netNoLongerCriticalCount': whole_period_step['noLongerCritical'] if whole_period_step else None,
            'netActivitiesAdded': whole_period_step['activitiesAdded'] if whole_period_step else None,
            'netActivitiesRemoved': whole_period_step['activitiesRemoved'] if whole_period_step else None,
        },
        'criticalityTrend': {'criticalityBasis': trend['criticalityBasis'], 'points': trend['points']},
        'milestoneSummary': {
            'contractualMilestoneCount': len(milestone_ids),
            'milestones': [
                {'activityId': m['activityId'], 'activityName': m['activityName'], 'peakDelayDays': m['peakDelayDays'], 'currentDelayDays': m['currentDelayDays'], 'latestRecoveryDays': m['latestRecoveryDays'], 'hasBaseline': m['hasBaseline']}
                for m in milestone_history['milestones']
            ],
        },
        'longestPathCoverage': {'start': first_coverage, 'end': last_coverage},
        'relationshipChangeSummary': {
            'addedCount': len(relationship_changes['added']), 'removedCount': len(relationship_changes['removed']),
            'typeChangedCount': len(relationship_changes['typeChanged']), 'lagChangedCount': len(relationship_changes['lagChanged']),
            'unmatchedCount': len(relationship_changes['unmatchedReferences']), 'danglingCount': len(relationship_changes['danglingRelationships']),
        },
        'calendarChangeSummary': {'assignmentChangedCount': calendar_assignment_changes['changedCount']},
        'wbsChangeSummary': {
            'addedCount': len(wbs_changes['added']), 'removedCount': len(wbs_changes['removed']),
            'candidateRenameCount': len(wbs_changes['candidateRenames']), 'parentHierarchyChangedCount': len(wbs_changes['parentHierarchyChanged']),
            'activitiesMovedCount': len(wbs_changes['activitiesMoved']),
        },
        'dataQualityWarnings': data_quality_warnings,
    }
