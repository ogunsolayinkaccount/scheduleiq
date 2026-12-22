"""
Predictive Delay Radar — Early Warning Orchestration Engine
ScheduleIQ 2.0 Phase 4, first increment.

Pure, DB-free engine (same pattern as update_intelligence.py /
schedule_logic_intelligence.py / time_machine_history.py). This module
computes NOTHING that those existing engines already compute — it is an
ORCHESTRATION layer that calls them across a project's ordered,
multi-version history and turns their already-verified outputs into a
single, transparent Early Warning register:

  - time_machine_history.build_milestone_history()   — milestone finish/
    float/baseline-variance trend, reused verbatim for deterioration
    detection.
  - update_intelligence.build_activity_movement() /
    compute_forecast_commitment() / compute_reliability()            —
    per-activity movement, forecast-commitment met/missed, and
    reliability percentages, called PAIRWISE across every consecutive
    step in the ordered version list and aggregated here (the one
    genuinely new thing this module does: nothing upstream already
    walks N>2 versions this way).
  - activity_analysis.classify_total_float_criticality() /
    classify_longest_path_status()                     — the SAME two
    functions every other engine in this codebase uses for these two
    concepts; never redefined, never conflated with each other.

Design rules carried over from every other engine in this codebase:
  - Never fabricate a number. Missing data is None/"Insufficient
    History"/"Unavailable" — never 0, never 100%.
  - Never claim causation. An observed change is reported as an
    observed fact ("float dropped from +20d to -5d across 3 updates");
    "why" is left to the suggestedAction text's own careful wording
    ("investigate", never "caused by").
  - Risk scores are ordinal prioritization indicators built from named,
    capped, non-overlapping drivers — never a black box, never a
    statistically calibrated probability, never a fabricated percentage
    or expected-delay-days figure.
  - Every classification that is INFERRED (not read from verified
    source metadata) is explicitly labeled as such — procurement
    classification in particular, since no real schedule in this
    codebase has carried a verified procurement-phase field so far
    (confirmed against real Project Barn data: `discipline`/
    `primaryResourceType`/`activityCodes` carry no such distinction).
"""
from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Optional, Tuple

from .activity_analysis import classify_longest_path_status, classify_total_float_criticality
from .update_intelligence import build_activity_movement, compute_forecast_commitment, compute_reliability

ENGINE_VERSION = 'delay-radar-v1'

# Confidence vocabulary (Phase 4's own, distinct from recovery_engine.py's
# CONFIDENCE_* tiers, which describe CPM reproduction fidelity — this one
# describes whether a WARNING's own entity classification/evidence is a
# directly-observed fact, a verified source classification, an inferred
# one, or genuinely unavailable).
CONFIDENCE_VERIFIED = 'VERIFIED'
CONFIDENCE_OBSERVED = 'OBSERVED'
CONFIDENCE_INFERRED = 'INFERRED'
CONFIDENCE_UNAVAILABLE = 'UNAVAILABLE'

SEVERITY_LOW, SEVERITY_MEDIUM, SEVERITY_HIGH, SEVERITY_CRITICAL = 'LOW', 'MEDIUM', 'HIGH', 'CRITICAL'

# Exposure type (Phase 4C item 3) — a MATCHED activity pair proves the
# activity existed in both versions, never that it still represents
# FUTURE risk. An activity whose CURRENT status (update_intelligence's
# own _activity_status, already COMPLETE/IN_PROGRESS/NOT_STARTED on
# every movement row) is COMPLETE is reported as a historical finding
# only — it never contributes to the active-future-risk totals a
# dashboard would otherwise prioritize.
EXPOSURE_ACTIVE_FUTURE_RISK = 'ACTIVE_FUTURE_RISK'
EXPOSURE_HISTORICAL_FINDING = 'HISTORICAL_FINDING'

MILESTONE_DETERIORATION_CONSECUTIVE_THRESHOLD = 3
NEAR_CRITICAL_FLOAT_THRESHOLD_DAYS = 5.0
MIN_VERSIONS_FOR_RELIABILITY = 2

# Milestone identity provenance (Phase 4B item 2) — kept strictly
# separate from CONTRACTUAL status, which is NEVER inferred from either
# one; it only ever comes from an explicit MilestoneDefinition flag the
# caller supplies.
MILESTONE_SOURCE_IMPORTED = 'IMPORTED_SCHEDULE_MILESTONE'
MILESTONE_SOURCE_USER_DESIGNATED = 'USER_DESIGNATED'


def _act_id(a: dict) -> str:
    return str(a.get('code') or a.get('id') or '')


def _warning_id(category: str, entity_id: str, source_version_id: str) -> str:
    """Deterministic, never random — the same observation on the same
    entity/version always produces the same id, so a re-run never
    duplicates an already-seen warning under a new identity."""
    return f'{category}:{entity_id}:{source_version_id}'


def derive_imported_milestone_ids(activities: List[dict]) -> List[str]:
    """Phase 4B item 2 — imported schedule milestones, identified from
    `isMilestone` (parsed from the XER source's own task_type field —
    TT_Mile/TT_FinMile, verified source metadata every other engine in
    this codebase already trusts for this concept). Never requires a
    user-configured MilestoneDefinition row to exist first — confirmed
    against real Project Barn data, which has 91 such activities and
    zero MilestoneDefinition rows."""
    return [_act_id(a) for a in activities if a.get('isMilestone') and _act_id(a)]


def _collapse_same_day_versions(ordered_versions: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Phase 4B item 3 — a same-day schedule revision (two uploads
    sharing one Data Date, confirmed real on Project Barn: both
    2026-08-26 uploads) is a second observation of the SAME real-world
    reporting period, not an independent one. Walking both as separate
    steps would let a same-day revision inflate a deterioration streak
    or a commitment-reliability denominator that should only be counted
    once per real calendar day.

    Collapses ADJACENT versions sharing a Data Date into ONE observation
    point — the LATEST upload for that date, which supersedes the
    earlier same-day upload as the most current statement of that day's
    schedule — for streak/commitment calculations ONLY. `ordered_versions`
    is already sorted chronologically by Data Date (version_chronology's
    own guarantee), so same-date versions are always adjacent here; this
    never reorders anything. Raw versions are NEVER deleted or merged —
    every one is still returned in full elsewhere (`versionsAnalyzed`);
    the second return value documents exactly which raw version ids
    collapsed into which single observation point, so the chronology and
    observation-period methodology is never silently hidden."""
    collapsed: List[Dict[str, Any]] = []
    observation_periods: List[Dict[str, Any]] = []
    for v in ordered_versions:
        if collapsed and v.get('dataDate') is not None and collapsed[-1].get('dataDate') == v.get('dataDate'):
            observation_periods[-1]['versionIds'].append(v['versionId'])
            observation_periods[-1]['keptVersionId'] = v['versionId']
            observation_periods[-1]['isSameDayRevision'] = True
            collapsed[-1] = v
        else:
            collapsed.append(v)
            observation_periods.append({
                'observationDataDate': v.get('dataDate'), 'versionIds': [v['versionId']],
                'keptVersionId': v['versionId'], 'isSameDayRevision': False,
            })
    return collapsed, observation_periods


def _score(drivers: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Transparent, named, capped driver scoring — the SAME methodology
    schedule_risk.py already established (sum of named, capped drivers,
    never an averaged or black-box figure), reimplemented here (not
    imported) because schedule_risk.py's own functions score ONE
    version's activities, not a multi-version trend; the METHODOLOGY is
    reused, not a function that solves a different problem. Each driver
    must name a single, non-overlapping signal — callers are responsible
    for never passing two drivers that read the same underlying fact
    (e.g. "float eroded" and "now critical" from the SAME float value
    would double-count; only one may be included for a given warning)."""
    total = 0.0
    applied = []
    for d in drivers:
        points = min(d['points'], d.get('cap', d['points']))
        if points <= 0:
            continue
        total += points
        applied.append({'name': d['name'], 'points': round(points, 1), 'evidence': d.get('evidence', '')})
    total = min(round(total, 1), 100.0)
    if total >= 75:
        severity = SEVERITY_CRITICAL
    elif total >= 50:
        severity = SEVERITY_HIGH
    elif total >= 25:
        severity = SEVERITY_MEDIUM
    else:
        severity = SEVERITY_LOW
    return {'score': total, 'severity': severity, 'drivers': applied}


# ─── Milestone forecast deterioration ───────────────────────────────────────

def detect_milestone_deterioration(
    milestone_history: Dict[str, Any], project_id: str,
    consecutive_threshold: int = MILESTONE_DETERIORATION_CONSECUTIVE_THRESHOLD,
    milestone_source_by_id: Optional[Dict[str, str]] = None,
    contractual_ids: Optional[set] = None,
) -> List[Dict[str, Any]]:
    """Consumes time_machine_history.build_milestone_history()'s OWN
    output verbatim — never recalculates a finish date, movement, or
    baseline variance. Walks each milestone's `rows` (oldest-first, same
    order build_milestone_history already produces) for a streak of
    consecutive present rows whose movementFromPreviousDays is positive
    (the forecast got later, never "improved"), ending at the LATEST row
    (a streak that stopped recovering last is not "persistent now").
    A streak must be at least `consecutive_threshold` long to warrant a
    warning — a single bad update is noise, not a pattern, and this
    threshold is the only tunable parameter, kept explicit and visible
    in the returned warning's own evidence rather than hidden.

    `milestone_source_by_id`/`contractual_ids` (Phase 4B item 2) label
    each warning's milestone identity provenance — imported-from-source
    vs. user-designated — and whether it is the project's explicitly
    designated Contractual Completion milestone. Contractual status is
    NEVER inferred from the milestone's name or finish date; it is only
    ever set when the caller explicitly supplies this entity's id in
    `contractual_ids` (sourced from a real MilestoneDefinition row)."""
    contractual_ids = contractual_ids or set()
    warnings = []
    for m in milestone_history.get('milestones') or []:
        present_rows = [r for r in m['rows'] if r['present']]
        streak = 0
        for r in reversed(present_rows):
            mv = r.get('movementFromPreviousDays')
            if mv is not None and mv > 0:
                streak += 1
            else:
                break
        if streak < consecutive_threshold:
            continue
        latest = present_rows[-1]
        deteriorated_rows = present_rows[-streak:]
        total_slip = sum(r['movementFromPreviousDays'] for r in deteriorated_rows)
        is_contractual = m['activityId'] in contractual_ids
        drivers = [
            {'name': 'Consecutive deteriorating updates', 'points': min(streak, 5) * 12, 'cap': 60,
             'evidence': f'{streak} consecutive updates with a later forecast finish.'},
            {'name': 'Cumulative slip magnitude', 'points': min(total_slip, 40), 'cap': 40,
             'evidence': f'{total_slip} total calendar days of cumulative forecast slip across the streak.'},
        ]
        if is_contractual:
            drivers.append({'name': 'Contractual milestone', 'points': 15, 'cap': 15,
                             'evidence': 'This milestone is explicitly designated as a project Contractual Completion commitment.'})
        scoring = _score(drivers)
        warnings.append({
            'warningId': _warning_id('MILESTONE_FORECAST_DETERIORATION', m['activityId'], latest['versionId']),
            'category': 'MILESTONE_FORECAST_DETERIORATION',
            'entityType': 'MILESTONE', 'entityId': m['activityId'], 'entityName': m['activityName'],
            'milestoneSource': (milestone_source_by_id or {}).get(m['activityId'], MILESTONE_SOURCE_IMPORTED),
            'isContractual': is_contractual,
            'projectId': project_id, 'sourceVersionId': latest['versionId'], 'sourceVersionLabel': latest['versionLabel'],
            'dataDate': latest['dataDate'],
            'severity': scoring['severity'], 'riskScore': scoring['score'], 'confidence': CONFIDENCE_OBSERVED,
            'evidence': [d['evidence'] for d in scoring['drivers']],
            'historicalComparison': {
                'consecutiveDeterioratingUpdates': streak, 'cumulativeSlipDays': total_slip,
                'peakDelayDays': m.get('peakDelayDays'), 'currentDelayDays': m.get('currentDelayDays'),
                'rows': deteriorated_rows,
            },
            'reason': (
                f'This milestone\'s forecast finish has gotten later for {streak} consecutive schedule updates '
                f'(observed fact, not a claim about why).'
            ),
            'suggestedAction': 'Investigate the activities driving this milestone for a recurring, unaddressed delay cause.',
            'isObserved': True,
        })
    return warnings


# ─── Float erosion (activity-level, multi-version) ──────────────────────────

def _movement_rows_by_step(
    ordered_versions: List[Dict[str, Any]], calendars_by_version: Optional[Dict[str, Any]] = None,
) -> List[List[Dict[str, Any]]]:
    """Computes update_intelligence.build_activity_movement() ONCE per
    consecutive pair. Both build_float_erosion_trend and
    compute_schedule_reliability_trend need this SAME per-step movement
    data (never a second, divergent recalculation of it) — Phase 4's own
    explicit performance requirement ("avoid repeatedly processing the
    entire historical schedule dataset for each dashboard component");
    build_early_warnings computes this exactly once and shares it with
    both, rather than each silently recomputing its own copy."""
    calendars_by_version = calendars_by_version or {}
    steps = []
    for i in range(1, len(ordered_versions)):
        prev, curr = ordered_versions[i - 1], ordered_versions[i]
        cal = calendars_by_version.get(curr['versionId'])
        steps.append(build_activity_movement(prev['activities'], curr['activities'], calendars=cal))
    return steps


def build_float_erosion_trend(
    ordered_versions: List[Dict[str, Any]], project_id: str,
    calendars_by_version: Optional[Dict[str, Any]] = None,
    near_critical_threshold_days: float = NEAR_CRITICAL_FLOAT_THRESHOLD_DAYS,
    movement_rows_by_step: Optional[List[List[Dict[str, Any]]]] = None,
) -> Dict[str, Any]:
    """`ordered_versions`: the SAME {versionId, versionLabel, dataDate,
    activities} shape every other Time Machine engine uses, oldest
    first. Aggregates update_intelligence.build_activity_movement()'s
    per-activity floatMovement/flags across the whole series — this
    function adds no float/criticality calculation of its own;
    classify_total_float_criticality is the one and only source of
    "critical" used here, same as everywhere else in this codebase.
    `movement_rows_by_step`, when supplied (by build_early_warnings),
    reuses already-computed movement data instead of recalculating it —
    see _movement_rows_by_step's own docstring."""
    if len(ordered_versions) < 2:
        return {
            'available': False,
            'reason': 'At least 2 historical versions are required to observe float movement.',
            'warnings': [], 'summary': {},
        }

    steps = movement_rows_by_step if movement_rows_by_step is not None else _movement_rows_by_step(ordered_versions, calendars_by_version)
    per_activity: Dict[str, Dict[str, Any]] = {}
    for i in range(1, len(ordered_versions)):
        prev, curr = ordered_versions[i - 1], ordered_versions[i]
        rows = steps[i - 1]
        for row in rows:
            if row['matchStatus'] != 'MATCHED':
                continue
            aid = row['activityId']
            entry = per_activity.setdefault(aid, {
                'activityId': aid, 'activityName': row['activityName'], 'wbs': row['wbs'], 'area': row['area'],
                'steps': [], 'erosionStreak': 0, 'latestVersionId': curr['versionId'], 'latestVersionLabel': curr['versionLabel'],
                'latestDataDate': curr['dataDate'], 'currentStatus': row.get('currentStatus'),
            })
            entry['steps'].append({
                'fromVersionId': prev['versionId'], 'toVersionId': curr['versionId'],
                'previousTotalFloat': row['previousTotalFloat'], 'currentTotalFloat': row['currentTotalFloat'],
                'floatMovement': row['floatMovement'],
            })
            entry['latestVersionId'], entry['latestVersionLabel'], entry['latestDataDate'] = curr['versionId'], curr['versionLabel'], curr['dataDate']
            entry['currentStatus'] = row.get('currentStatus')
            if row['floatMovement'] is not None and row['floatMovement'] < 0:
                entry['erosionStreak'] += 1
            else:
                entry['erosionStreak'] = 0

    warnings = []
    newly_critical_count = erosion_count = newly_negative_count = persistent_negative_count = 0
    for aid, entry in per_activity.items():
        steps = entry['steps']
        if not steps:
            continue
        last = steps[-1]
        prev_tf, curr_tf = last['previousTotalFloat'], last['currentTotalFloat']
        was_critical = classify_total_float_criticality({'totalFloat': prev_tf}) if prev_tf is not None else None
        is_critical = classify_total_float_criticality({'totalFloat': curr_tf}) if curr_tf is not None else None

        drivers = []
        # Phase 4 final checkpoint verification — classify_total_float_
        # criticality's own threshold is "Total Float <= 0", so whenever
        # float crosses from strictly positive to strictly negative in
        # one step (the dominant real case: e.g. 3.0d -> -0.875d), BOTH
        # "newly critical" and "newly negative" used to fire for the
        # SAME single crossing event, double-scoring it (35+30=65 points
        # for one fact). became_newly_critical is tracked so the "newly
        # negative" driver below only adds points for the narrow case it
        # represents genuinely NEW information (prev_tf == 0 — already
        # AT the critical threshold, not "newly" critical, now also
        # escalating into negative float) rather than re-describing the
        # exact same crossing "newly critical" already scored. The
        # observational newlyNegativeFloatCount summary metric below
        # still counts the real fact every time it happens, regardless
        # of whether it contributes separate scoring points.
        became_newly_critical = bool(is_critical and was_critical is False)
        if became_newly_critical:
            newly_critical_count += 1
            drivers.append({'name': 'Newly critical (Total Float <= 0)', 'points': 35, 'cap': 35,
                             'evidence': f'Total Float moved from {prev_tf}d to {curr_tf}d — now critical.'})
        if curr_tf is not None and curr_tf < 0 and prev_tf is not None and prev_tf < 0:
            persistent_negative_count += 1
            drivers.append({'name': 'Persistent negative float', 'points': 25, 'cap': 25,
                             'evidence': f'Total Float has been negative for at least this update ({curr_tf}d).'})
        elif curr_tf is not None and curr_tf < 0 and prev_tf is not None and prev_tf >= 0:
            newly_negative_count += 1
            if not became_newly_critical:
                drivers.append({'name': 'Newly negative float', 'points': 30, 'cap': 30,
                                 'evidence': f'Total Float moved from {prev_tf}d to {curr_tf}d — now negative.'})
        if entry['erosionStreak'] >= 3:
            erosion_count += 1
            drivers.append({'name': 'Repeated float erosion', 'points': min(entry['erosionStreak'], 5) * 8, 'cap': 40,
                             'evidence': f'Total Float has declined for {entry["erosionStreak"]} consecutive updates.'})
        elif curr_tf is not None and 0 <= curr_tf <= near_critical_threshold_days:
            drivers.append({'name': 'Near-critical float', 'points': 15, 'cap': 15,
                             'evidence': f'Total Float is {curr_tf}d, within the {near_critical_threshold_days}d near-critical threshold.'})

        if not drivers:
            continue
        is_completed = entry.get('currentStatus') == 'COMPLETE'
        exposure_type = EXPOSURE_HISTORICAL_FINDING if is_completed else EXPOSURE_ACTIVE_FUTURE_RISK
        if is_completed:
            drivers.append({'name': 'Historical finding (activity complete)', 'points': 0, 'cap': 0,
                             'evidence': 'This activity is COMPLETE as of the latest version — reported as a historical finding, not active future risk.'})
        scoring = _score(drivers)
        warnings.append({
            'warningId': _warning_id('FLOAT_EROSION', aid, entry['latestVersionId']),
            'category': 'FLOAT_EROSION',
            'entityType': 'ACTIVITY', 'entityId': aid, 'entityName': entry['activityName'],
            'exposureType': exposure_type, 'activityStatus': entry.get('currentStatus'),
            'projectId': project_id, 'sourceVersionId': entry['latestVersionId'], 'sourceVersionLabel': entry['latestVersionLabel'],
            'dataDate': entry['latestDataDate'],
            'severity': scoring['severity'], 'riskScore': scoring['score'], 'confidence': CONFIDENCE_OBSERVED,
            'evidence': [d['evidence'] for d in scoring['drivers']],
            'historicalComparison': {'wbs': entry['wbs'], 'area': entry['area'], 'steps': steps, 'erosionStreak': entry['erosionStreak']},
            'reason': 'This activity\'s Total Float has moved in a direction that increases schedule risk (observed fact, not a claim about why).',
            'suggestedAction': (
                'This is a historical finding only — the activity is complete, review for lessons learned rather than active mitigation.'
                if is_completed else
                'Review this activity\'s remaining logic and resourcing for a recoverable cause before it reaches zero float.'
            ),
            'isObserved': True,
        })

    active_warnings = [w for w in warnings if w['exposureType'] == EXPOSURE_ACTIVE_FUTURE_RISK]
    historical_warnings = [w for w in warnings if w['exposureType'] == EXPOSURE_HISTORICAL_FINDING]

    return {
        'available': True, 'warnings': active_warnings, 'historicalFindings': historical_warnings,
        'summary': {
            'activitiesTracked': len(per_activity), 'newlyCriticalCount': newly_critical_count,
            'repeatedErosionCount': erosion_count, 'newlyNegativeFloatCount': newly_negative_count,
            'persistentNegativeFloatCount': persistent_negative_count,
            'activeWarningCount': len(active_warnings), 'historicalFindingCount': len(historical_warnings),
        },
    }


# ─── Schedule reliability (multi-version aggregate) ─────────────────────────

def compute_schedule_reliability_trend(
    ordered_versions: List[Dict[str, Any]],
    movement_rows_by_step: Optional[List[List[Dict[str, Any]]]] = None,
) -> Dict[str, Any]:
    """Aggregates update_intelligence.compute_forecast_commitment()/
    compute_reliability() — called once per consecutive pair, exactly
    the pairwise contract those functions already have — across the
    whole series. Numerator/denominator/observation window are always
    explicit; `INSUFFICIENT_HISTORY` (never a fabricated percentage) when
    fewer than MIN_VERSIONS_FOR_RELIABILITY versions have a usable Data
    Date on both sides of at least one step. `movement_rows_by_step`,
    when supplied, reuses already-computed movement data — see
    _movement_rows_by_step's own docstring."""
    precomputed = movement_rows_by_step if movement_rows_by_step is not None else _movement_rows_by_step(ordered_versions)
    steps = []
    for i in range(1, len(ordered_versions)):
        prev, curr = ordered_versions[i - 1], ordered_versions[i]
        prev_dd = date.fromisoformat(prev['dataDate']) if prev.get('dataDate') else None
        curr_dd = date.fromisoformat(curr['dataDate']) if curr.get('dataDate') else None
        movement_rows = precomputed[i - 1]
        commitment = compute_forecast_commitment(movement_rows, prev['activities'], curr['activities'], prev_dd, curr_dd)
        reliability = compute_reliability(commitment)
        steps.append({
            'fromVersionId': prev['versionId'], 'toVersionId': curr['versionId'],
            'fromDataDate': prev.get('dataDate'), 'toDataDate': curr.get('dataDate'),
            'observationWindowDays': (curr_dd - prev_dd).days if (prev_dd and curr_dd) else None,
            'reliability': reliability,
        })

    usable_steps = [s for s in steps if s['reliability'].get('available')]
    if len(usable_steps) < MIN_VERSIONS_FOR_RELIABILITY - 1:
        return {
            'available': False, 'reason': 'INSUFFICIENT_HISTORY',
            'detail': f'At least {MIN_VERSIONS_FOR_RELIABILITY} versions with usable Data Dates are required.',
            'steps': steps,
        }

    total_planned_starts = sum(s['reliability']['plannedStarts'] or 0 for s in usable_steps)
    total_actual_starts = sum(s['reliability']['actualStarts'] or 0 for s in usable_steps)
    total_planned_finishes = sum(s['reliability']['plannedFinishes'] or 0 for s in usable_steps)
    total_actual_finishes = sum(s['reliability']['actualFinishes'] or 0 for s in usable_steps)

    return {
        'available': True, 'steps': steps, 'observationWindowStepCount': len(usable_steps),
        'startReliabilityPct': round(total_actual_starts / total_planned_starts * 100, 1) if total_planned_starts else None,
        'finishReliabilityPct': round(total_actual_finishes / total_planned_finishes * 100, 1) if total_planned_finishes else None,
        'totalPlannedStarts': total_planned_starts, 'totalActualStarts': total_actual_starts,
        'totalPlannedFinishes': total_planned_finishes, 'totalActualFinishes': total_actual_finishes,
    }


# ─── Procurement classification & risk (inferred, explicitly labeled) ──────

# Confirmed against real Project Barn data: no activity carries a
# verified procurement-phase field (discipline/primaryResourceType/
# activityCodes carry no such distinction) — name-based inference is
# REQUIRED, per the directive's own explicit instruction, and is always
# labeled INFERRED, never presented as verified.
_PROCUREMENT_NAME_KEYWORDS = {
    'submittal': 'SUBMITTAL', 'shop drawing': 'SUBMITTAL', 'approval': 'APPROVAL',
    'fabricat': 'FABRICATION', 'manufactur': 'MANUFACTURING',
    'procure': 'PROCUREMENT', 'order and delivery': 'PROCUREMENT', 'material release': 'MATERIAL_RELEASE',
    'ship': 'SHIPPING', 'deliver': 'DELIVERY',
}


def classify_procurement_activities(activities: List[dict]) -> List[Dict[str, Any]]:
    """Verified-metadata-first (checks a small set of real XER fields
    that COULD carry a procurement classification in a better-coded
    schedule), name-keyword fallback SECOND — and every classification
    this function returns carries its own `classificationSource` so a
    caller/UI can distinguish the two and let a scheduler review the
    inferred ones rather than trusting them blindly."""
    classified = []
    for a in activities:
        name = (a.get('name') or '').lower()
        udfs = a.get('udfs') or {}
        verified_phase = None
        for udf_key, udf_val in (udfs.items() if isinstance(udfs, dict) else []):
            if 'procure' in str(udf_key).lower() and udf_val:
                verified_phase = str(udf_val).upper()
                break
        if verified_phase:
            classified.append({'activityId': _act_id(a), 'activityName': a.get('name') or '', 'procurementPhase': verified_phase, 'classificationSource': 'VERIFIED_METADATA'})
            continue
        for kw, phase in _PROCUREMENT_NAME_KEYWORDS.items():
            if kw in name:
                classified.append({'activityId': _act_id(a), 'activityName': a.get('name') or '', 'procurementPhase': phase, 'classificationSource': 'INFERRED_FROM_NAME'})
                break
    return classified


def build_procurement_risk(
    ordered_versions: List[Dict[str, Any]], project_id: str,
    calendars_by_version: Optional[Dict[str, Any]] = None,
    movement_rows_by_step: Optional[List[List[Dict[str, Any]]]] = None,
) -> Dict[str, Any]:
    """Restricts the SAME float-erosion machinery above to activities
    classify_procurement_activities() identifies — never a separate
    float/criticality calculation, never an invented purchase order,
    vendor commitment, or delivery date. `installationExposure` only
    ever reports a connection where a REAL schedule relationship
    (successor) links a classified procurement activity to a non-
    procurement one — never inferred without that actual relationship
    edge. `movement_rows_by_step`, when supplied, reuses already-
    computed movement data — see _movement_rows_by_step's own
    docstring."""
    if not ordered_versions:
        return {'available': False, 'reason': 'No historical versions supplied.', 'classifications': [], 'warnings': []}

    current = ordered_versions[-1]
    classifications = classify_procurement_activities(current['activities'])
    classified_ids = {c['activityId'] for c in classifications}
    by_id = {_act_id(a): a for a in current['activities']}

    float_trend = build_float_erosion_trend(ordered_versions, project_id, calendars_by_version, movement_rows_by_step=movement_rows_by_step)
    procurement_warnings = [w for w in (float_trend.get('warnings') or []) if w['entityId'] in classified_ids]
    procurement_historical = [w for w in (float_trend.get('historicalFindings') or []) if w['entityId'] in classified_ids]
    for w in procurement_warnings + procurement_historical:
        w['category'] = 'PROCUREMENT_RISK'
        w['confidence'] = CONFIDENCE_INFERRED  # the entity's OWN classification as "procurement" is inferred, even though the float evidence itself is observed

    installation_exposure = []
    for c in classifications:
        a = by_id.get(c['activityId'])
        if not a:
            continue
        for s in (a.get('successors') or []):
            succ_id = str(s.get('actId') or '')
            if succ_id and succ_id not in classified_ids:
                installation_exposure.append({
                    'procurementActivityId': c['activityId'], 'procurementActivityName': c['activityName'],
                    'procurementPhase': c['procurementPhase'], 'classificationSource': c['classificationSource'],
                    'downstreamActivityRawId': succ_id, 'relationshipType': s.get('relType'),
                })

    return {
        'available': True, 'classifications': classifications, 'classifiedCount': len(classifications),
        'inferredCount': sum(1 for c in classifications if c['classificationSource'] == 'INFERRED_FROM_NAME'),
        'verifiedCount': sum(1 for c in classifications if c['classificationSource'] == 'VERIFIED_METADATA'),
        'warnings': procurement_warnings, 'historicalFindings': procurement_historical,
        'installationExposure': installation_exposure,
    }


# ─── Logic, calendar, constraint, and schedule-quality risk ────────────────

QUALITY_SCORE_DETERIORATION_THRESHOLD = 5.0  # points, on quality_engine's own 0-100 scale


def build_logic_and_constraint_risk(
    ordered_versions: List[Dict[str, Any]], project_id: str,
) -> Dict[str, Any]:
    """Phase 4C item 5 — integrates EXISTING engines, never a new logic
    or quality engine:
      - update_intelligence.compute_logic_changes()      (itself a thin
        wrapper over schedule_comparison.compare_relationships) for
        relationship add/remove/type/lag changes.
      - update_intelligence.compute_constraint_changes()  for primary
        AND secondary constraint changes (already distinguishes the
        two slots).
      - schedule_logic_intelligence.compare_calendar_assignments()/
        compare_wbs()                                     for per-
        activity calendar reassignment and OBSERVED WBS path changes
        (never presented as a confirmed individual relocation — the
        same caveat Phase 2D already established for this exact data).
      - quality_engine.assess_quality()                   for a per-
        version overall score and out-of-sequence/relationship-
        integrity signals, trended across the series (never a new
        quality check).

    Each of the four per-activity categories below represents a
    DIFFERENT observable fact — never two categories describing the
    SAME underlying signal — so none double-count."""
    from .quality_engine import assess_quality
    from .schedule_logic_intelligence import compare_calendar_assignments, compare_wbs
    from .update_intelligence import compute_constraint_changes, compute_logic_changes

    if len(ordered_versions) < 2:
        return {
            'available': False,
            'reason': 'At least 2 historical versions are required to observe logic, calendar, and constraint changes.',
            'warnings': [], 'qualityTrend': None,
        }

    logic_by_activity: Dict[str, List[str]] = {}
    constraint_by_activity: Dict[str, List[dict]] = {}
    calendar_by_activity: Dict[str, List[dict]] = {}
    wbs_by_activity: Dict[str, List[dict]] = {}
    latest_by_entity_version: Dict[str, Dict[str, str]] = {}

    for i in range(1, len(ordered_versions)):
        prev, curr = ordered_versions[i - 1], ordered_versions[i]
        logic = compute_logic_changes(prev['activities'], curr['activities'])
        for kind, entries in (('added', logic['added']), ('removed', logic['removed']), ('changed', logic['changed'])):
            for e in entries:
                for aid in (e.get('predecessorId'), e.get('successorId')):
                    if not aid:
                        continue
                    label = f"Relationship {kind}: {e.get('predecessorId')} -> {e.get('successorId')}" + (f" ({e.get('field')} {e.get('previous')} -> {e.get('current')})" if kind == 'changed' else '')
                    logic_by_activity.setdefault(aid, []).append(label)
                    latest_by_entity_version[aid] = {'versionId': curr['versionId'], 'versionLabel': curr['versionLabel'], 'dataDate': curr['dataDate']}

        for c in compute_constraint_changes(prev['activities'], curr['activities']):
            aid = c['activityId']
            constraint_by_activity.setdefault(aid, []).append(c)
            latest_by_entity_version[aid] = {'versionId': curr['versionId'], 'versionLabel': curr['versionLabel'], 'dataDate': curr['dataDate']}

        cal = compare_calendar_assignments(prev['activities'], curr['activities'])
        for c in cal['assignmentChanges']:
            aid = c['activityId']
            calendar_by_activity.setdefault(aid, []).append(c)
            latest_by_entity_version[aid] = {'versionId': curr['versionId'], 'versionLabel': curr['versionLabel'], 'dataDate': curr['dataDate']}

        wbs = compare_wbs(prev['activities'], curr['activities'])
        for m in wbs.get('activitiesMoved') or []:
            aid = m['activityId']
            wbs_by_activity.setdefault(aid, []).append(m)
            latest_by_entity_version[aid] = {'versionId': curr['versionId'], 'versionLabel': curr['versionLabel'], 'dataDate': curr['dataDate']}

    name_by_id: Dict[str, str] = {}
    for v in ordered_versions:
        for a in v['activities']:
            aid = _act_id(a)
            if aid and aid not in name_by_id:
                name_by_id[aid] = a.get('name') or ''

    warnings: List[Dict[str, Any]] = []

    def _entity_version(aid: str) -> Dict[str, str]:
        return latest_by_entity_version.get(aid, {'versionId': ordered_versions[-1]['versionId'], 'versionLabel': ordered_versions[-1]['versionLabel'], 'dataDate': ordered_versions[-1]['dataDate']})

    for aid, labels in logic_by_activity.items():
        ver = _entity_version(aid)
        scoring = _score([{'name': 'Relationship logic changed', 'points': min(len(labels), 5) * 10, 'cap': 50,
                            'evidence': f'{len(labels)} relationship change(s) observed across the analyzed versions.'}])
        warnings.append({
            'warningId': _warning_id('LOGIC_CHANGE', aid, ver['versionId']),
            'category': 'LOGIC_CHANGE', 'entityType': 'ACTIVITY', 'entityId': aid, 'entityName': name_by_id.get(aid, ''),
            'exposureType': EXPOSURE_ACTIVE_FUTURE_RISK, 'activityStatus': None,
            'projectId': project_id, 'sourceVersionId': ver['versionId'], 'sourceVersionLabel': ver['versionLabel'], 'dataDate': ver['dataDate'],
            'severity': scoring['severity'], 'riskScore': scoring['score'], 'confidence': CONFIDENCE_OBSERVED,
            'evidence': labels[:10],
            'historicalComparison': {'changeCount': len(labels), 'changes': labels},
            'reason': 'This activity\'s relationship logic changed between schedule updates (observed fact, never a claim this caused a delay).',
            'suggestedAction': 'Confirm the logic change was intentional and review downstream float impact.',
            'isObserved': True,
        })

    for aid, changes in constraint_by_activity.items():
        ver = _entity_version(aid)
        has_secondary = any(c['constraintSlot'] == 'Secondary' for c in changes)
        drivers = [{'name': 'Constraint changed', 'points': min(len(changes), 4) * 12, 'cap': 48,
                    'evidence': changes[-1]['description']}]
        if has_secondary:
            drivers.append({'name': 'Secondary constraint involved', 'points': 10, 'cap': 10,
                             'evidence': 'A secondary constraint (constraint2Type) was added, removed, or modified.'})
        scoring = _score(drivers)
        warnings.append({
            'warningId': _warning_id('CONSTRAINT_RISK', aid, ver['versionId']),
            'category': 'CONSTRAINT_RISK', 'entityType': 'ACTIVITY', 'entityId': aid, 'entityName': name_by_id.get(aid, ''),
            'exposureType': EXPOSURE_ACTIVE_FUTURE_RISK, 'activityStatus': None,
            'projectId': project_id, 'sourceVersionId': ver['versionId'], 'sourceVersionLabel': ver['versionLabel'], 'dataDate': ver['dataDate'],
            'severity': scoring['severity'], 'riskScore': scoring['score'], 'confidence': CONFIDENCE_OBSERVED,
            'evidence': [d['evidence'] for d in scoring['drivers']],
            'historicalComparison': {'changes': changes},
            'reason': 'This activity\'s scheduling constraint changed between updates (observed fact, never an unsupported approximation of an unsupported constraint type).',
            'suggestedAction': 'Confirm the constraint change is authorized and reflects a real scheduling commitment.',
            'isObserved': True,
        })

    for aid, changes in calendar_by_activity.items():
        ver = _entity_version(aid)
        scoring = _score([{'name': 'Calendar assignment changed', 'points': 20, 'cap': 20,
                            'evidence': f"Calendar changed from '{changes[-1]['previousCalendar']}' to '{changes[-1]['currentCalendar']}'."}])
        warnings.append({
            'warningId': _warning_id('CALENDAR_ASSIGNMENT_CHANGE', aid, ver['versionId']),
            'category': 'CALENDAR_ASSIGNMENT_CHANGE', 'entityType': 'ACTIVITY', 'entityId': aid, 'entityName': name_by_id.get(aid, ''),
            'exposureType': EXPOSURE_ACTIVE_FUTURE_RISK, 'activityStatus': None,
            'projectId': project_id, 'sourceVersionId': ver['versionId'], 'sourceVersionLabel': ver['versionLabel'], 'dataDate': ver['dataDate'],
            'severity': scoring['severity'], 'riskScore': scoring['score'], 'confidence': CONFIDENCE_OBSERVED,
            'evidence': [d['evidence'] for d in scoring['drivers']],
            'historicalComparison': {'changes': changes},
            'reason': 'This activity\'s working calendar assignment changed between updates.',
            'suggestedAction': 'Confirm the calendar reassignment is correct for this activity\'s actual working pattern.',
            'isObserved': True,
        })

    for aid, moves in wbs_by_activity.items():
        ver = _entity_version(aid)
        scoring = _score([{'name': 'Observed WBS path change', 'points': 10, 'cap': 10,
                            'evidence': f"WBS path observed as '{moves[-1]['previousWbsCode']}' then '{moves[-1]['currentWbsCode']}' — not necessarily an individual reassignment."}])
        warnings.append({
            'warningId': _warning_id('WBS_PATH_CHANGE', aid, ver['versionId']),
            'category': 'WBS_PATH_CHANGE', 'entityType': 'ACTIVITY', 'entityId': aid, 'entityName': name_by_id.get(aid, ''),
            'exposureType': EXPOSURE_ACTIVE_FUTURE_RISK, 'activityStatus': None,
            'projectId': project_id, 'sourceVersionId': ver['versionId'], 'sourceVersionLabel': ver['versionLabel'], 'dataDate': ver['dataDate'],
            'severity': scoring['severity'], 'riskScore': scoring['score'], 'confidence': CONFIDENCE_OBSERVED,
            'evidence': [d['evidence'] for d in scoring['drivers']],
            'historicalComparison': {'moves': moves},
            'reason': 'This activity\'s observed WBS path changed between updates — this is an OBSERVED path change, never a confirmed individual relocation (may reflect parent WBS restructuring).',
            'suggestedAction': 'Confirm whether this reflects a genuine activity reassignment or an inherited parent-WBS restructuring.',
            'isObserved': True,
        })

    # Schedule quality deterioration — a PROJECT-level trend, reusing
    # quality_engine.assess_quality() per version, never a new score.
    quality_points = []
    for v in ordered_versions:
        dd = date.fromisoformat(v['dataDate']) if v.get('dataDate') else None
        if not dd:
            continue
        try:
            q = assess_quality(v['activities'], dd)
        except Exception:
            continue
        quality_points.append({'versionId': v['versionId'], 'versionLabel': v['versionLabel'], 'dataDate': v['dataDate'], 'overallScore': q['overall_score']})

    quality_trend = None
    if len(quality_points) >= 2:
        first_score, last_score = quality_points[0]['overallScore'], quality_points[-1]['overallScore']
        deterioration = first_score - last_score
        quality_trend = {
            'points': quality_points, 'firstScore': first_score, 'lastScore': last_score,
            'deteriorated': deterioration >= QUALITY_SCORE_DETERIORATION_THRESHOLD,
            'deteriorationThreshold': QUALITY_SCORE_DETERIORATION_THRESHOLD,
        }
        if quality_trend['deteriorated']:
            scoring = _score([{'name': 'Schedule quality score declined', 'points': min(deterioration, 50), 'cap': 50,
                                'evidence': f'Overall schedule quality score declined from {first_score} to {last_score} across the analyzed versions.'}])
            warnings.append({
                'warningId': _warning_id('SCHEDULE_QUALITY_DETERIORATION', project_id, ordered_versions[-1]['versionId']),
                'category': 'SCHEDULE_QUALITY_DETERIORATION', 'entityType': 'PROJECT', 'entityId': project_id, 'entityName': 'Overall Schedule Quality',
                'exposureType': EXPOSURE_ACTIVE_FUTURE_RISK, 'activityStatus': None,
                'projectId': project_id, 'sourceVersionId': ordered_versions[-1]['versionId'], 'sourceVersionLabel': ordered_versions[-1]['versionLabel'],
                'dataDate': ordered_versions[-1]['dataDate'],
                'severity': scoring['severity'], 'riskScore': scoring['score'], 'confidence': CONFIDENCE_OBSERVED,
                'evidence': [d['evidence'] for d in scoring['drivers']],
                'historicalComparison': quality_trend,
                'reason': 'The schedule\'s overall DCMA-style quality score has declined across the analyzed version range (observed fact, never a claim about cause).',
                'suggestedAction': 'Review the Schedule Quality Gate\'s own detailed findings for the specific checks driving this decline.',
                'isObserved': True,
            })

    return {'available': True, 'warnings': warnings, 'qualityTrend': quality_trend}


# ─── Top-level orchestration ────────────────────────────────────────────────

def build_early_warnings(
    project_id: str, ordered_versions: List[Dict[str, Any]],
    milestone_ids: Optional[List[str]] = None, baseline_activities: Optional[List[dict]] = None,
    calendars_by_version: Optional[Dict[str, Any]] = None,
    contractual_milestone_ids: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """The single entry point the view layer calls. Combines milestone
    deterioration, float erosion, and procurement risk warnings into one
    register, plus the schedule reliability trend (a project-level
    metric, not a per-entity warning) and methodology disclosure.

    Milestone identity (Phase 4B item 2): `milestone_ids` is now
    OPTIONAL and means "additional user-designated milestones" (e.g.
    MilestoneDefinition rows of any category) — this function ALWAYS
    also analyzes every activity the current version's own source data
    flags `isMilestone` (derive_imported_milestone_ids), so a project
    never needs a manually configured MilestoneDefinition before
    ScheduleIQ can detect deterioration in its imported P6 milestones.
    `contractual_milestone_ids` is kept strictly separate — the ONLY
    way any warning is ever labeled `isContractual: True`.

    Duplicate Data Dates (Phase 4B item 3): same-day schedule revisions
    are collapsed (see _collapse_same_day_versions) for streak/
    commitment calculations ONLY — `versionsAnalyzed` below still lists
    every raw version; `observationPeriods` documents the collapse."""
    from .time_machine_history import build_milestone_history

    warnings: List[Dict[str, Any]] = []

    current_activities = ordered_versions[-1]['activities'] if ordered_versions else []
    imported_milestone_ids = set(derive_imported_milestone_ids(current_activities))
    user_designated_ids = set(milestone_ids or [])
    all_milestone_ids = sorted(imported_milestone_ids | user_designated_ids)
    contractual_ids = set(contractual_milestone_ids or [])
    milestone_source_by_id = {
        mid: (MILESTONE_SOURCE_USER_DESIGNATED if mid in user_designated_ids else MILESTONE_SOURCE_IMPORTED)
        for mid in all_milestone_ids
    }

    collapsed_versions, observation_periods = _collapse_same_day_versions(ordered_versions) if ordered_versions else ([], [])

    milestone_history = None
    if all_milestone_ids and len(collapsed_versions) >= 1:
        milestone_history = build_milestone_history(collapsed_versions, all_milestone_ids, baseline_activities)
        warnings.extend(detect_milestone_deterioration(
            milestone_history, project_id, milestone_source_by_id=milestone_source_by_id, contractual_ids=contractual_ids,
        ))

    # Computed exactly ONCE and shared across float erosion, procurement
    # risk, and schedule reliability — Phase 4's own explicit performance
    # requirement, see _movement_rows_by_step's own docstring. Uses the
    # COLLAPSED version list so a same-day revision never contributes a
    # second, redundant step.
    movement_rows_by_step = _movement_rows_by_step(collapsed_versions, calendars_by_version) if len(collapsed_versions) >= 2 else []

    historical_findings: List[Dict[str, Any]] = []

    float_trend = build_float_erosion_trend(collapsed_versions, project_id, calendars_by_version, movement_rows_by_step=movement_rows_by_step)
    if float_trend.get('available'):
        warnings.extend(float_trend['warnings'])
        historical_findings.extend(float_trend.get('historicalFindings') or [])

    procurement = build_procurement_risk(collapsed_versions, project_id, calendars_by_version, movement_rows_by_step=movement_rows_by_step)

    reliability = compute_schedule_reliability_trend(collapsed_versions, movement_rows_by_step=movement_rows_by_step)

    # Avoid double-counting a procurement-classified activity's float-
    # erosion warning under BOTH FLOAT_EROSION and PROCUREMENT_RISK —
    # the procurement-specific copy (with its own INFERRED confidence
    # and category) replaces the generic one in the combined register.
    # The same dedup applies to historical findings (Phase 4C item 3).
    procurement_entity_ids = {w['entityId'] for w in procurement.get('warnings') or []}
    procurement_historical_ids = {w['entityId'] for w in procurement.get('historicalFindings') or []}
    warnings = [w for w in warnings if not (w['category'] == 'FLOAT_EROSION' and w['entityId'] in procurement_entity_ids)]
    warnings.extend(procurement.get('warnings') or [])
    historical_findings = [w for w in historical_findings if not (w['category'] == 'FLOAT_EROSION' and w['entityId'] in procurement_historical_ids)]
    historical_findings.extend(procurement.get('historicalFindings') or [])

    logic_and_constraint_risk = build_logic_and_constraint_risk(collapsed_versions, project_id)
    if logic_and_constraint_risk.get('available'):
        warnings.extend(logic_and_constraint_risk['warnings'])

    by_severity = {SEVERITY_LOW: 0, SEVERITY_MEDIUM: 0, SEVERITY_HIGH: 0, SEVERITY_CRITICAL: 0}
    by_category: Dict[str, int] = {}
    for w in warnings:
        by_severity[w['severity']] = by_severity.get(w['severity'], 0) + 1
        by_category[w['category']] = by_category.get(w['category'], 0) + 1

    # Phase 4B item 2/4 — a warning COUNT is not a count of unique
    # affected entities (one activity can legitimately carry more than
    # one warning across categories, though never twice in the SAME
    # category for the SAME entity — _warning_id already guarantees
    # that). Surfaced explicitly so "737 warnings" is never misread as
    # "737 unique delayed activities". These counts/totals reflect
    # ACTIVE FUTURE RISK ONLY (Phase 4C item 3) — `historicalFindings`
    # below carries completed-activity findings separately, never
    # silently dropped, never counted into these totals.
    unique_entity_ids = {w['entityId'] for w in warnings}

    return {
        'engineVersion': ENGINE_VERSION,
        'projectId': project_id,
        'versionsAnalyzed': [{'versionId': v['versionId'], 'versionLabel': v['versionLabel'], 'dataDate': v['dataDate']} for v in ordered_versions],
        'observationPeriods': observation_periods,
        'warnings': sorted(warnings, key=lambda w: -w['riskScore']),
        'warningCount': len(warnings),
        'uniqueEntityCount': len(unique_entity_ids),
        'historicalFindings': sorted(historical_findings, key=lambda w: -w['riskScore']),
        'historicalFindingCount': len(historical_findings),
        'countsBySeverity': by_severity, 'countsByCategory': by_category,
        'floatErosionSummary': float_trend.get('summary') if float_trend.get('available') else None,
        'floatErosionAvailable': float_trend.get('available', False),
        'floatErosionUnavailableReason': float_trend.get('reason') if not float_trend.get('available') else None,
        'scheduleReliability': reliability,
        'procurementRisk': procurement,
        'logicAndConstraintRisk': logic_and_constraint_risk,
        'milestoneHistory': milestone_history,
        'milestoneIdsAnalyzed': all_milestone_ids,
        'importedMilestoneCount': len(imported_milestone_ids),
        'userDesignatedMilestoneCount': len(user_designated_ids),
        'contractualMilestoneCount': len(contractual_ids),
        'methodology': {
            'riskScoring': (
                'Ordinal prioritization indicators built from named, capped, non-overlapping drivers — '
                'never a statistically calibrated probability of delay, never a fabricated expected-delay-'
                'days figure or confidence interval.'
            ),
            'warningCountCaveat': (
                'warningCount counts individual observations, not unique affected activities/milestones — '
                'see uniqueEntityCount for that. One entity can carry warnings in more than one category.'
            ),
            'sameDayRevisionHandling': (
                'Versions sharing an identical Data Date are collapsed to one observation point (the latest '
                'upload for that date) for deterioration-streak and commitment-reliability purposes only — '
                'every raw version is still listed in versionsAnalyzed; see observationPeriods for the mapping.'
            ),
            'milestoneDeteriorationThreshold': MILESTONE_DETERIORATION_CONSECUTIVE_THRESHOLD,
            'nearCriticalFloatThresholdDays': NEAR_CRITICAL_FLOAT_THRESHOLD_DAYS,
            'minimumVersionsForReliability': MIN_VERSIONS_FOR_RELIABILITY,
            'confidenceVocabulary': {
                CONFIDENCE_VERIFIED: 'Read from explicit, verified source metadata.',
                CONFIDENCE_OBSERVED: 'A directly observed fact from the schedule data itself (dates, float, relationships).',
                CONFIDENCE_INFERRED: 'Derived from a heuristic (e.g. activity-name keyword matching) — never verified source metadata; review before relying on it.',
                CONFIDENCE_UNAVAILABLE: 'Insufficient data to classify or score — never defaulted to zero risk.',
            },
        },
    }


# ─── Historical risk trend (newly detected / persistent / no-longer-seen) ──

def _stable_warning_identity(w: Dict[str, Any]) -> Tuple[str, str]:
    """(category, entityId) — stable across time, unlike `warningId`
    itself (which embeds the SOURCE VERSION id, so it legitimately
    changes every time a newer version becomes the latest analyzed).
    This is the SAME identity _delay_radar_risk_key (views.py) and
    riskKey (the frontend) already use for risk-register acknowledgement,
    reused here rather than inventing a third identity convention."""
    return (w['category'], w['entityId'])


def build_historical_risk_trend(
    project_id: str, ordered_versions: List[Dict[str, Any]],
    milestone_ids: Optional[List[str]] = None, baseline_activities: Optional[List[dict]] = None,
    calendars_by_version: Optional[Dict[str, Any]] = None,
    contractual_milestone_ids: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Phase 4C item 6 — compares the CURRENT early-warning register
    against the SAME register computed one version earlier (never a
    fabricated score, never invented history): a warning is "newly
    detected" if its stable (category, entityId) identity wasn't in the
    earlier register, "persistent" if it was, and "no longer detected"
    if the earlier register had it but the current one doesn't. A
    warning that is "no longer detected" is NEVER automatically labeled
    resolved — that determination requires a user action against the
    existing risk register (see views.py's acknowledgement workflow),
    never inferred here from mere absence.

    Requires at least 3 raw versions (2 for the "previous" register's
    own minimum, plus the current one) — `available: False` with an
    explicit reason otherwise, never a fabricated trend from
    insufficient history."""
    if len(ordered_versions) < 3:
        return {
            'available': False,
            'reason': 'At least 3 historical versions are required to compare a warning register against its own immediately preceding state.',
        }

    current = build_early_warnings(project_id, ordered_versions, milestone_ids, baseline_activities, calendars_by_version, contractual_milestone_ids)
    previous = build_early_warnings(project_id, ordered_versions[:-1], milestone_ids, baseline_activities, calendars_by_version, contractual_milestone_ids)

    current_by_identity = {_stable_warning_identity(w): w for w in current['warnings']}
    previous_by_identity = {_stable_warning_identity(w): w for w in previous['warnings']}

    newly_detected = [w for key, w in current_by_identity.items() if key not in previous_by_identity]
    persistent = [w for key, w in current_by_identity.items() if key in previous_by_identity]
    no_longer_detected = [w for key, w in previous_by_identity.items() if key not in current_by_identity]

    return {
        'available': True,
        'currentVersionId': ordered_versions[-1]['versionId'], 'previousComparisonVersionId': ordered_versions[-2]['versionId'],
        'newlyDetected': newly_detected, 'newlyDetectedCount': len(newly_detected),
        'persistent': persistent, 'persistentCount': len(persistent),
        'noLongerDetected': no_longer_detected, 'noLongerDetectedCount': len(no_longer_detected),
        'currentWarningCount': current['warningCount'], 'previousWarningCount': previous['warningCount'],
        'severityTrendBySeverity': {
            'current': current['countsBySeverity'], 'previous': previous['countsBySeverity'],
        },
        'scheduleReliabilityTrend': {
            'current': current['scheduleReliability'], 'previous': previous['scheduleReliability'],
        },
        'caveat': (
            'A warning "no longer detected" was NOT automatically resolved — it may have been fixed, the '
            'underlying activity may have been removed from the schedule, or it may simply fall outside this '
            'comparison\'s own thresholds. Confirm via the risk register before treating it as resolved.'
        ),
    }
