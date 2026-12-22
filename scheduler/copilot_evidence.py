"""
AI Project Controls Copilot — standardized evidence contract and bounded
evidence builders (ScheduleIQ 2.0 Phase 5A).

Every evidence item this module produces has the SAME shape (see
make_evidence_item below), regardless of which analytical engine it came
from, so the Copilot's response-validation layer (ai_response_validation.py)
and the frontend's evidence cards never need module-specific handling.

Design rules (same family as every other engine in this codebase):
  - Never fabricate a number. Missing data is CONFIDENCE_UNAVAILABLE with
    an explicit `limitations` note, never a guessed value.
  - Every item carries its own evidenceId so a response can always be
    traced back to a real record; a response that cites an evidenceId
    not in the list it was given is rejected (ai_response_validation.py).
  - These builders are the ONLY place that calls the underlying engines
    for Copilot purposes — they never recalculate a score, date, float,
    or classification; they only select and bound an existing result.
  - Every builder is capped at `limit` items — nothing here ever sends an
    entire register/schedule to an external provider.
"""
from __future__ import annotations

import hashlib
from datetime import date
from typing import Any, Dict, List, Optional

# ─── Confidence vocabulary (Phase 5A's own — distinct from, but mapped
# from, each source engine's own confidence/classification labels where
# applicable) ────────────────────────────────────────────────────────
CONFIDENCE_VERIFIED = 'VERIFIED_SOURCE_METADATA'
CONFIDENCE_OBSERVED = 'DIRECTLY_OBSERVED_FACT'
CONFIDENCE_CALCULATED = 'DETERMINISTIC_CALCULATED_RESULT'
CONFIDENCE_INFERRED = 'INFERRED_RISK_INDICATOR'
CONFIDENCE_HYPOTHETICAL = 'HYPOTHETICAL_SCENARIO_RESULT'
CONFIDENCE_UNAVAILABLE = 'UNAVAILABLE'

# Direction of movement — Phase 5B item 5/6: only ever set from a REAL
# before/after pair the source engine already computed (e.g. a float-
# erosion step's previousTotalFloat -> currentTotalFloat), never guessed
# from a bare snapshot value. None means "not a movement metric" or "no
# prior value available" — never defaulted to UNCHANGED.
DIRECTION_INCREASED = 'INCREASED'
DIRECTION_DECREASED = 'DECREASED'
DIRECTION_UNCHANGED = 'UNCHANGED'

DEFAULT_EVIDENCE_LIMIT = 8

# Phase 5C item 2 — explicit value-type tags, set by the BUILDER (never
# inferred from a unit string), so ai_response_validation.py can apply
# metric-appropriate numerical tolerance rather than one flat constant
# for every kind of number. 'date' claims are compared as exact strings,
# never numerically.
VALUE_TYPE_COUNT = 'count'
VALUE_TYPE_PERCENTAGE = 'percentage'
VALUE_TYPE_CURRENCY = 'currency'
VALUE_TYPE_FLOAT = 'float'
VALUE_TYPE_DURATION = 'duration'
VALUE_TYPE_ORDINAL_SCORE = 'ordinal_score'
VALUE_TYPE_DATE = 'date'


def _stable_evidence_id(
    source_module: str, project_id: str, entity_id: Optional[str], metric_name: str,
    schedule_version_id: Optional[str], comparison_version_id: Optional[str], baseline_version_id: Optional[str],
    observation_period: Optional[str],
) -> str:
    """Phase 5B/5C item 2 — DETERMINISTIC and content-derived, never a
    per-request sequence number: the SAME full tuple of material
    dimensions (project, entity, metric, source/comparison/baseline
    version, observation period) always produces the SAME evidenceId.
    Uses the FULL SHA-256 digest (64 hex chars, 256 bits) — Phase 5B's
    original 10-hex-char SHA-1 truncation was flagged as unable to
    guarantee collision-freedom; a full-length cryptographic hash over
    every material dimension is the actual guarantee, not merely a
    longer-feeling truncation."""
    key = '|'.join(str(x) for x in (
        project_id, entity_id or 'PROJECT', metric_name,
        schedule_version_id or 'NA', comparison_version_id or 'NA', baseline_version_id or 'NA',
        observation_period or 'NA',
    ))
    digest = hashlib.sha256(key.encode('utf-8')).hexdigest()
    return f'{source_module}:{digest}'


def make_evidence_item(
    source_module: str, project_id: str, metric_name: str, metric_value: Any,
    confidence: str, *, schedule_version_id: Optional[str] = None, comparison_version_id: Optional[str] = None,
    baseline_version_id: Optional[str] = None,
    data_date: Optional[str] = None, entity_id: Optional[str] = None, unit: Optional[str] = None,
    observation_period: Optional[str] = None, methodology: Optional[str] = None,
    limitations: Optional[str] = None, navigation_context: Optional[Dict[str, Any]] = None,
    previous_value: Any = None, direction: Optional[str] = None, value_type: str = VALUE_TYPE_FLOAT,
) -> Dict[str, Any]:
    """The ONE standardized evidence shape every builder below returns."""
    return {
        'evidenceId': _stable_evidence_id(
            source_module, project_id, entity_id, metric_name,
            schedule_version_id, comparison_version_id, baseline_version_id, observation_period,
        ),
        'sourceModule': source_module,
        'projectId': project_id,
        'scheduleVersionId': schedule_version_id,
        'comparisonVersionId': comparison_version_id,
        'baselineVersionId': baseline_version_id,
        'dataDate': data_date,
        'entityId': entity_id,
        'metricName': metric_name,
        'metricValue': metric_value if metric_value is not None else 'Unavailable',
        'valueType': value_type,
        'previousValue': previous_value if previous_value is not None else None,
        'direction': direction,
        'unit': unit,
        'observationPeriod': observation_period,
        'methodology': methodology,
        'confidence': confidence,
        'limitations': limitations,
        'navigationContext': navigation_context,
    }


def detect_evidence_id_conflicts(items: List[Dict[str, Any]]) -> List[str]:
    """Phase 5C item 2 — defensive check: with a full SHA-256 over every
    material dimension, two DIFFERENT evidence facts should never
    collide on the same evidenceId; this makes that guarantee checkable
    rather than merely asserted. Returns the list of evidenceIds where
    two items with DIFFERENT metricValue/entityId/sourceModule shared
    one id (a genuine conflict — a real bug, never expected in
    practice) — empty when everything is consistent."""
    seen: Dict[str, Dict[str, Any]] = {}
    conflicts = []
    for item in items:
        eid = item['evidenceId']
        if eid in seen:
            prior = seen[eid]
            if (prior['metricValue'], prior['entityId'], prior['sourceModule']) != (item['metricValue'], item['entityId'], item['sourceModule']):
                conflicts.append(eid)
        else:
            seen[eid] = item
    return conflicts


# ─── Schedule Quality Gate ──────────────────────────────────────────────

def build_quality_gate_evidence(
    project_id: str, version_id: str, data_date: Optional[date], quality_result: Dict[str, Any],
    limit: int = DEFAULT_EVIDENCE_LIMIT,
) -> List[Dict[str, Any]]:
    """`quality_result` is EXACTLY quality_engine.assess_quality()'s own
    return value — never recalculated here."""
    items = []
    dd = data_date.isoformat() if data_date else quality_result.get('data_date')
    items.append(make_evidence_item(
        'quality_gate', project_id, 'overallQualityScore', quality_result.get('overall_score'),
        CONFIDENCE_CALCULATED, schedule_version_id=version_id, data_date=dd,
        unit='score (0-100)', value_type=VALUE_TYPE_ORDINAL_SCORE,
        methodology='quality_engine.assess_quality — a weighted DCMA-style composite of schedule-health checks.',
        limitations='This is ScheduleIQ\'s own quality composite, NOT a formal DCMA 14-point compliance certification.',
    ))
    for f in (quality_result.get('findings') or [])[:limit]:
        items.append(make_evidence_item(
            'quality_gate', project_id, f.get('check') or f.get('checkKey'), f.get('detail'),
            CONFIDENCE_OBSERVED, schedule_version_id=version_id, data_date=dd,
            unit=None, methodology=f'quality_engine check: {f.get("checkKey")}',
            limitations=f.get('recommendation'),
        ))
    return items


# ─── Predictive Delay Radar ─────────────────────────────────────────────

def build_delay_radar_evidence(
    project_id: str, early_warning_result: Dict[str, Any], limit: int = DEFAULT_EVIDENCE_LIMIT,
) -> List[Dict[str, Any]]:
    """`early_warning_result` is EXACTLY delay_radar_engine.build_early_
    warnings()'s own return value — never recalculated here. Only the
    TOP `limit` active warnings (by riskScore, already sorted by the
    engine) are included — never the full register."""
    items = []
    items.append(make_evidence_item(
        'delay_radar', project_id, 'totalActiveWarnings', early_warning_result.get('warningCount'),
        CONFIDENCE_CALCULATED, data_date=None, value_type=VALUE_TYPE_COUNT,
        methodology='delay_radar_engine.build_early_warnings — ordinal prioritization indicators, never a statistically calibrated probability of delay.',
        limitations='A warning COUNT is not a count of unique affected entities — one entity can carry warnings in more than one category. See uniqueAffectedEntities below.',
    ))
    items.append(make_evidence_item(
        'delay_radar', project_id, 'uniqueAffectedEntities', early_warning_result.get('uniqueEntityCount'),
        CONFIDENCE_CALCULATED, value_type=VALUE_TYPE_COUNT,
        limitations='Distinct from totalActiveWarnings — never assume one warning equals one at-risk activity.',
    ))
    items.append(make_evidence_item(
        'delay_radar', project_id, 'historicalFindingsExcludedFromActiveRisk', early_warning_result.get('historicalFindingCount'),
        CONFIDENCE_CALCULATED, value_type=VALUE_TYPE_COUNT,
        limitations='Completed-activity findings — reported for lessons-learned review only, NEVER active future risk exposure.',
    ))
    all_warnings = early_warning_result.get('warnings') or []
    truncated = len(all_warnings) > limit
    # Phase 5B item 6 — explicit truncation/coverage disclosure: the
    # totalActiveWarnings item above already carries the REAL total
    # regardless of this bound, but this item makes explicit exactly
    # how many of them are detailed below vs omitted for payload size.
    items.append(make_evidence_item(
        'delay_radar', project_id, 'detailedWarningsCoverage', f'{min(limit, len(all_warnings))} of {len(all_warnings)}',
        CONFIDENCE_CALCULATED,
        limitations=(
            f'Only the top {limit} highest-scored active warnings are individually detailed below — '
            f'{len(all_warnings) - limit} lower-scored warnings exist but are not itemized here (their '
            'contribution is still reflected in totalActiveWarnings above).'
        ) if truncated else 'Every active warning is individually detailed below — nothing was omitted.',
    ))
    for w in sorted(all_warnings, key=lambda x: -x['riskScore'])[:limit]:
        limitations = w.get('reason') or ''
        if w['category'] == 'WBS_PATH_CHANGE':
            limitations = (limitations + ' This is an OBSERVED path change, never a confirmed individual relocation.').strip()
        if w['category'] in ('LOGIC_CHANGE', 'CONSTRAINT_RISK', 'CALENDAR_ASSIGNMENT_CHANGE'):
            limitations = (limitations + ' An observed schedule change requiring investigation, never a proven delay cause.').strip()
        confidence = CONFIDENCE_INFERRED if w.get('confidence') == 'INFERRED' else CONFIDENCE_OBSERVED
        items.append(make_evidence_item(
            'delay_radar', project_id, f"{w['category']}_riskScore", w.get('riskScore'),
            confidence, schedule_version_id=w.get('sourceVersionId'), data_date=w.get('dataDate'),
            entity_id=w.get('entityId'), unit='ordinal score (0-100)', value_type=VALUE_TYPE_ORDINAL_SCORE,
            methodology='delay_radar_engine named, capped, non-overlapping risk drivers.',
            limitations=limitations or None,
            navigation_context={'category': w['category'], 'entityId': w.get('entityId'), 'riskKey': w.get('riskKey')},
        ))
        # Phase 5B item 5/6 — a SEPARATE, mechanically-checkable
        # movement evidence item for float-based categories, carrying a
        # real previousValue/direction pair read straight from the
        # engine's own historicalComparison steps — never inferred from
        # the riskScore item above, which is a SCORE, not a float value.
        steps = (w.get('historicalComparison') or {}).get('steps')
        if w['category'] in ('FLOAT_EROSION', 'PROCUREMENT_RISK') and steps:
            last_step = steps[-1]
            prev_tf, curr_tf = last_step.get('previousTotalFloat'), last_step.get('currentTotalFloat')
            direction = None
            if prev_tf is not None and curr_tf is not None:
                direction = DIRECTION_DECREASED if curr_tf < prev_tf else (DIRECTION_INCREASED if curr_tf > prev_tf else DIRECTION_UNCHANGED)
            items.append(make_evidence_item(
                'delay_radar', project_id, f"{w['category']}_totalFloat", curr_tf,
                CONFIDENCE_OBSERVED, schedule_version_id=w.get('sourceVersionId'), data_date=w.get('dataDate'),
                entity_id=w.get('entityId'), unit='days', previous_value=prev_tf, direction=direction, value_type=VALUE_TYPE_DURATION,
                methodology='update_intelligence.build_activity_movement — directly observed Total Float before/after this step.',
                navigation_context={'category': w['category'], 'entityId': w.get('entityId'), 'riskKey': w.get('riskKey')},
            ))
    return items


# ─── Project Time Machine ───────────────────────────────────────────────

def build_time_machine_evidence(
    project_id: str, reliability_result: Optional[Dict[str, Any]], milestone_history: Optional[Dict[str, Any]],
    limit: int = DEFAULT_EVIDENCE_LIMIT,
) -> List[Dict[str, Any]]:
    """`reliability_result` is update_intelligence.compute_reliability()-
    style output (or delay_radar_engine.compute_schedule_reliability_
    trend()'s own return value); `milestone_history` is EXACTLY time_
    machine_history.build_milestone_history()'s own return value. Never
    recalculated here."""
    items = []
    if reliability_result and reliability_result.get('available'):
        items.append(make_evidence_item(
            'time_machine', project_id, 'startReliabilityPct', reliability_result.get('startReliabilityPct'),
            CONFIDENCE_CALCULATED, unit='%', value_type=VALUE_TYPE_PERCENTAGE,
            methodology='update_intelligence.compute_forecast_commitment/compute_reliability, aggregated pairwise across the analyzed version series.',
        ))
        items.append(make_evidence_item(
            'time_machine', project_id, 'finishReliabilityPct', reliability_result.get('finishReliabilityPct'),
            CONFIDENCE_CALCULATED, unit='%', value_type=VALUE_TYPE_PERCENTAGE,
        ))
    elif reliability_result:
        items.append(make_evidence_item(
            'time_machine', project_id, 'scheduleReliability', None, CONFIDENCE_UNAVAILABLE,
            limitations=reliability_result.get('reason') or reliability_result.get('detail') or 'Insufficient version history.',
        ))

    for m in (milestone_history or {}).get('milestones', [])[:limit]:
        present_rows = [r for r in (m.get('rows') or []) if r.get('present')]
        latest = present_rows[-1] if present_rows else None
        items.append(make_evidence_item(
            'time_machine', project_id, 'milestoneForecastFinish', latest.get('finish') if latest else None,
            CONFIDENCE_OBSERVED if latest else CONFIDENCE_UNAVAILABLE,
            schedule_version_id=latest.get('versionId') if latest else None,
            data_date=latest.get('dataDate') if latest else None,
            entity_id=m.get('activityId'), value_type=VALUE_TYPE_DATE,
            methodology='time_machine_history.build_milestone_history — multi-version milestone finish/float/baseline-variance trend.',
            limitations=f"Peak delay {m.get('peakDelayDays')}d, current delay {m.get('currentDelayDays')}d." if m.get('peakDelayDays') is not None else None,
            navigation_context={'entityId': m.get('activityId'), 'destination': 'milestoneEvolution'},
        ))
    return items


# ─── Deterministic fallback (no AI provider required) ──────────────────

def build_deterministic_summary(
    intent: str, evidence_items: List[Dict[str, Any]], project_meta: Dict[str, Any], version_meta: Dict[str, Any],
) -> Dict[str, Any]:
    """Assembled DIRECTLY from the same bounded evidence the AI provider
    would have received — never a second, divergent calculation, and
    always available regardless of provider configuration/authorization/
    availability. This is what the Copilot shows when AI is off, not
    configured, unauthorized, unavailable, or its own response failed
    validation."""
    from .ai_intents import INTENT_LABELS

    unavailable = [e for e in evidence_items if e['confidence'] == CONFIDENCE_UNAVAILABLE]
    available = [e for e in evidence_items if e['confidence'] != CONFIDENCE_UNAVAILABLE]

    key_findings = [
        f"{e['metricName']}: {e['metricValue']}" + (f" {e['unit']}" if e.get('unit') else '')
        for e in available[:10]
    ]
    limitations = sorted({e['limitations'] for e in evidence_items if e.get('limitations')})

    return {
        'intent': intent, 'intentLabel': INTENT_LABELS.get(intent, intent),
        'project': project_meta, 'version': version_meta,
        'keyFindings': key_findings,
        'evidenceReferences': [{'evidenceId': e['evidenceId'], 'sourceModule': e['sourceModule'], 'metricName': e['metricName']} for e in available],
        'evidenceAvailability': {
            'totalEvidenceItems': len(evidence_items), 'availableCount': len(available), 'unavailableCount': len(unavailable),
        },
        'limitations': limitations,
        'generatedBy': 'DETERMINISTIC_SUMMARY',
    }


# ─── Critical Path and Longest Path (Phase 5B item 7) ───────────────────

def build_critical_path_evidence(
    project_id: str, version_id: str, data_date: Optional[str], activities: List[dict], limit: int = DEFAULT_EVIDENCE_LIMIT,
) -> List[Dict[str, Any]]:
    """Reuses activity_analysis.classify_total_float_criticality()/
    classify_longest_path_status() — the SAME two functions every other
    engine in this codebase uses for these two DIFFERENT concepts, never
    conflated here either. Longest Path membership is reported exactly
    as the four-state classification already distinguishes it
    (YES/NO/UNAVAILABLE/UNKNOWN_LEGACY) — never inferred from Total
    Float, never collapsed to a boolean."""
    from .activity_analysis import classify_longest_path_status, classify_total_float_criticality

    items = []
    critical_rows, longest_path_verified_count, longest_path_yes_count = [], 0, 0
    for a in activities:
        tf = a.get('totalFloat')
        is_critical = classify_total_float_criticality(a)
        lp_status = classify_longest_path_status(a)
        if lp_status in ('YES', 'NO'):
            longest_path_verified_count += 1
            if lp_status == 'YES':
                longest_path_yes_count += 1
        if is_critical:
            critical_rows.append((a, tf, lp_status))

    items.append(make_evidence_item(
        'critical_path', project_id, 'totalFloatCriticalActivityCount', len(critical_rows),
        CONFIDENCE_CALCULATED, schedule_version_id=version_id, data_date=data_date, value_type=VALUE_TYPE_COUNT,
        methodology='activity_analysis.classify_total_float_criticality — Total Float <= 0.',
        limitations='Total-Float-based criticality — NEVER the same concept as verified Longest Path membership below.',
    ))
    items.append(make_evidence_item(
        'critical_path', project_id, 'verifiedLongestPathActivityCount', longest_path_yes_count,
        CONFIDENCE_VERIFIED if longest_path_verified_count else CONFIDENCE_UNAVAILABLE,
        schedule_version_id=version_id, data_date=data_date, value_type=VALUE_TYPE_COUNT,
        methodology='activity_analysis.classify_longest_path_status — read from the imported source file\'s own driving_path_flag, never inferred.',
        limitations=(
            f'{longest_path_verified_count} of {len(activities)} activities have a verified Longest Path flag; '
            'the rest are UNAVAILABLE or UNKNOWN_LEGACY (source file predates/omits this field) — never assumed NO.'
        ),
    ))
    critical_rows.sort(key=lambda row: (row[1] if row[1] is not None else 0))
    for a, tf, lp_status in critical_rows[:limit]:
        items.append(make_evidence_item(
            'critical_path', project_id, 'totalFloat', tf,
            CONFIDENCE_OBSERVED, schedule_version_id=version_id, data_date=data_date,
            entity_id=str(a.get('code') or a.get('id') or ''), unit='days', value_type=VALUE_TYPE_DURATION,
            limitations=f'Longest Path membership: {lp_status} (verified source flag, never inferred from this Total Float value).',
            navigation_context={'category': 'CRITICAL_PATH', 'entityId': str(a.get('code') or a.get('id') or '')},
        ))
    return items


# ─── Recovery Simulator (Phase 5C item 3 — mandatory) ───────────────────

def build_recovery_simulator_evidence(
    project_id: str, scenarios: List[Dict[str, Any]], control_run_confidence: Optional[Dict[str, Any]] = None,
    limit: int = DEFAULT_EVIDENCE_LIMIT,
) -> List[Dict[str, Any]]:
    """`scenarios` is a list of {'id','name','status','scheduleUploadId',
    'result'} — `result` EXACTLY recovery_engine.run_scenario()'s own
    persisted RecoveryScenario.result (never recalculated here).
    `control_run_confidence`, when supplied, is EXACTLY views.py's own
    _shared_control_run_confidence_for()'s return (compute_control_run's
    output) — the SAME confidence classification compare_recovery_
    scenarios already uses, never a second, divergent calculation.
    Every item here is HYPOTHETICAL_SCENARIO_RESULT confidence — a
    modeled what-if, NEVER a committed schedule outcome, and this is
    disclosed on every item, never only once and then forgotten."""
    items: List[Dict[str, Any]] = []
    disclaimer = (
        'ScheduleIQ Scenario Calculation — a relationship-network-driven what-if, NEVER presented as '
        'Primavera P6 CPM equivalence. A positive modeled recovery figure alone never establishes a '
        'recommended scenario.'
    )

    overall_confidence_level = control_run_confidence.get('overallConfidence') if control_run_confidence else None
    if overall_confidence_level:
        items.append(make_evidence_item(
            'recovery_simulator', project_id, 'controlRunConfidence', overall_confidence_level,
            CONFIDENCE_CALCULATED,
            limitations=(
                'LIMITED_CONFIDENCE_SIMULATION or worse means every scenario below must be treated as '
                'exploratory only — never a definitive recommendation, even when its modeled recovery is positive.'
                if overall_confidence_level != 'VALIDATED_WITHIN_SUPPORTED_BEHAVIOR' else disclaimer
            ),
        ))

    for s in scenarios[:limit]:
        result = s.get('result') or {}
        if not result.get('available', True):
            items.append(make_evidence_item(
                'recovery_simulator', project_id, 'scenarioUnavailable', s.get('name'),
                CONFIDENCE_UNAVAILABLE, schedule_version_id=s.get('scheduleUploadId'),
                limitations=result.get('reason') or 'This scenario could not be calculated.',
                navigation_context={'category': 'RECOVERY_SIMULATOR', 'scenarioId': s.get('id')},
            ))
            continue
        items.append(make_evidence_item(
            'recovery_simulator', project_id, f"{s.get('name')}_recoveryDaysModeled", result.get('recoveryDays'),
            CONFIDENCE_HYPOTHETICAL, schedule_version_id=s.get('scheduleUploadId'), unit='days', value_type=VALUE_TYPE_DURATION,
            methodology='recovery_engine.run_scenario — a ScheduleIQ Scenario Calculation, never a Primavera P6 CPM run.',
            limitations=disclaimer,
            navigation_context={'category': 'RECOVERY_SIMULATOR', 'scenarioId': s.get('id')},
        ))
        side_effects = result.get('sideEffects') or {}
        if side_effects:
            items.append(make_evidence_item(
                'recovery_simulator', project_id, f"{s.get('name')}_newlyCriticalCount", side_effects.get('newlyCriticalCount'),
                CONFIDENCE_HYPOTHETICAL, schedule_version_id=s.get('scheduleUploadId'), value_type=VALUE_TYPE_COUNT,
                limitations=f'Adverse side effect of this modeled scenario, not the current real schedule. {disclaimer}',
                navigation_context={'category': 'RECOVERY_SIMULATOR', 'scenarioId': s.get('id')},
            ))
        for m in (result.get('milestoneImpact') or [])[:limit]:
            items.append(make_evidence_item(
                'recovery_simulator', project_id, f"{s.get('name')}_milestoneMovement", m.get('movementDays'),
                CONFIDENCE_HYPOTHETICAL, schedule_version_id=s.get('scheduleUploadId'),
                entity_id=m.get('activityId'), unit='days', value_type=VALUE_TYPE_DURATION,
                limitations=disclaimer,
                navigation_context={'category': 'RECOVERY_SIMULATOR', 'scenarioId': s.get('id'), 'entityId': m.get('activityId')},
            ))
    return items


# ─── Risk Register (Phase 5C item 4 — mandatory) ────────────────────────

def build_risk_register_evidence(
    project_id: str, register: Dict[str, Any], schedule_version_id: Optional[str] = None,
    workflow_by_risk_key: Optional[Dict[str, Dict[str, Any]]] = None, limit: int = DEFAULT_EVIDENCE_LIMIT,
) -> List[Dict[str, Any]]:
    """`register` is EXACTLY risk_register.build_risk_register()'s own
    return value — never recalculated here. `workflow_by_risk_key`, when
    supplied, is a dict of riskKey -> the SAME ScheduleRisk workflow
    serialization project_risk_register's own view already attaches
    (status/owner/mitigationNotes) — distinguishing an auto-generated
    risk from one a scheduler has actually reviewed. This is a
    DIFFERENT, independently-computed register from Predictive Delay
    Radar's own warnings (different signals, different thresholds) —
    never assumed to contain the same entities or categories."""
    workflow_by_risk_key = workflow_by_risk_key or {}
    risks = register.get('risks') or []
    items = []
    items.append(make_evidence_item(
        'risk_register', project_id, 'totalRisksIdentified', len(risks),
        CONFIDENCE_CALCULATED, schedule_version_id=schedule_version_id, value_type=VALUE_TYPE_COUNT,
        methodology='risk_register.build_risk_register — an INDEPENDENT register from Predictive Delay Radar\'s own warnings.',
        limitations='This register and Delay Radar\'s warning list are computed by different engines over different signal sets — never assume one contains every entity or category the other does.',
    ))
    for r in risks[:limit]:
        workflow = workflow_by_risk_key.get(r.get('riskKey'))
        status = workflow.get('status') if workflow else None
        limitations_parts = []
        if r.get('riskSignals'):
            limitations_parts.append('Signals: ' + ', '.join(str(s) for s in r['riskSignals'][:5]))
        limitations_parts.append(
            f'Workflow status: {status}' if status else 'Not yet reviewed/acknowledged by a scheduler (auto-generated signal only).'
        )
        items.append(make_evidence_item(
            'risk_register', project_id, 'riskSeverity', r.get('severity'),
            CONFIDENCE_CALCULATED, schedule_version_id=schedule_version_id,
            entity_id=r.get('activityId'), limitations=' '.join(limitations_parts),
            navigation_context={'category': 'RISK_REGISTER', 'entityId': r.get('activityId'), 'riskKey': r.get('riskKey')},
        ))
    return items


# ─── Lookahead (Phase 5C item 5 — mandatory) ────────────────────────────

def build_lookahead_evidence(
    project_id: str, version_id: str, data_date: Optional[str], lookahead_result: Dict[str, Any],
    has_baseline: bool, limit: int = DEFAULT_EVIDENCE_LIMIT,
) -> List[Dict[str, Any]]:
    """`lookahead_result` is EXACTLY baseline_progress.build_lookahead()'s
    own return value — never recalculated here. Status classification
    (should-have-started/should-have-finished/on-track) requires a
    DESIGNATED baseline — `has_baseline` gates this the SAME way
    ai_context.py's own build_ai_context() already does, so the Copilot
    never shows a status breakdown the UI itself wouldn't show either.
    Window is always anchored to the version's own effective Data Date
    (never today's date) — see views.py's _copilot_evidence_for, which
    passes it in rather than this module computing one itself."""
    window = lookahead_result.get('window') or {}
    items = [make_evidence_item(
        'lookahead', project_id, 'lookaheadWindow', f"{window.get('fromDate')} to {window.get('toDate')}",
        CONFIDENCE_CALCULATED, schedule_version_id=version_id, data_date=data_date,
        methodology='baseline_progress.build_lookahead — window anchored to this version\'s own effective Data Date, never today\'s date.',
    )]
    if not has_baseline:
        items.append(make_evidence_item(
            'lookahead', project_id, 'lookaheadStatusBreakdown', None, CONFIDENCE_UNAVAILABLE,
            schedule_version_id=version_id, data_date=data_date,
            limitations='No baseline version is designated for this project, so should-have-started/should-have-finished status classification is unavailable — never guessed.',
        ))
    else:
        status_counts = lookahead_result.get('statusCounts') or {}
        for status, count in status_counts.items():
            items.append(make_evidence_item(
                'lookahead', project_id, f'lookahead_{status}Count', count,
                CONFIDENCE_CALCULATED, schedule_version_id=version_id, data_date=data_date, value_type=VALUE_TYPE_COUNT,
            ))
    for r in (lookahead_result.get('rows') or [])[:limit]:
        items.append(make_evidence_item(
            'lookahead', project_id, 'lookaheadActivity', r.get('status') if has_baseline else r.get('currentFinish'),
            CONFIDENCE_OBSERVED, schedule_version_id=version_id, data_date=data_date,
            entity_id=r.get('activityId'),
            limitations=None if has_baseline else 'Status classification unavailable (no designated baseline) — only the raw current schedule dates are shown.',
            navigation_context={'category': 'LOOKAHEAD', 'entityId': r.get('activityId')},
        ))
    return items


# ─── Cost and EVM (Phase 5C item 7 — mandatory) ─────────────────────────

def build_cost_evm_evidence(
    project_id: str, version_id: str, data_date: Optional[str], cost_summary: Dict[str, Any],
    limit: int = DEFAULT_EVIDENCE_LIMIT,
) -> List[Dict[str, Any]]:
    """`cost_summary` is EXACTLY cost_engine.compute_cost_summary()'s own
    return value — never recalculated here. Cost figures are gated on
    isCostLoaded by that engine itself (BAC/EV/AC/CPI/SPI are None, not
    0, when no activity in scope is cost-loaded) — this builder NEVER
    substitutes a default value for None; it reports CONFIDENCE_
    UNAVAILABLE instead. EAC is ALWAYS multiple labeled scenarios, never
    "the" forecast — every scenario is its own evidence item, never one
    silently picked as default."""
    cost = cost_summary.get('cost') or {}
    coverage = cost_summary.get('coverage') or {}
    items = []

    if not coverage.get('costActivitiesUsed'):
        items.append(make_evidence_item(
            'cost_evm', project_id, 'costCoverage', None, CONFIDENCE_UNAVAILABLE,
            schedule_version_id=version_id, data_date=data_date,
            limitations='No cost-loaded activities exist in this schedule — BAC/EV/AC/CPI/SPI are all unavailable, never defaulted to 0 or 1.0.',
        ))
        return items

    items.append(make_evidence_item(
        'cost_evm', project_id, 'costCoverage', coverage.get('costActivitiesUsed'),
        CONFIDENCE_CALCULATED, schedule_version_id=version_id, data_date=data_date, value_type=VALUE_TYPE_COUNT,
        limitations=f"{coverage.get('costActivitiesExcluded')} activities excluded (not cost-loaded or progress method unsupported)." if coverage.get('costActivitiesExcluded') else None,
    ))
    for metric_name, value_type, unit in (
        ('bac', VALUE_TYPE_CURRENCY, 'currency'), ('ev', VALUE_TYPE_CURRENCY, 'currency'),
        ('ac', VALUE_TYPE_CURRENCY, 'currency'), ('cv', VALUE_TYPE_CURRENCY, 'currency'), ('sv', VALUE_TYPE_CURRENCY, 'currency'),
        ('cpi', VALUE_TYPE_FLOAT, 'ratio'), ('spi', VALUE_TYPE_FLOAT, 'ratio'), ('tcpi', VALUE_TYPE_FLOAT, 'ratio'),
    ):
        value = cost.get(metric_name)
        items.append(make_evidence_item(
            'cost_evm', project_id, metric_name.upper(), value,
            CONFIDENCE_CALCULATED if value is not None else CONFIDENCE_UNAVAILABLE,
            schedule_version_id=version_id, data_date=data_date, unit=unit, value_type=value_type,
            methodology='cost_engine.compute_cost_summary — never uses activity duration as a substitute for cost.',
        ))

    for scenario in (cost_summary.get('forecast') or {}).get('scenarios', [])[:limit]:
        items.append(make_evidence_item(
            'cost_evm', project_id, f"EAC_{scenario.get('methodology')}", scenario.get('eac'),
            CONFIDENCE_CALCULATED, schedule_version_id=version_id, data_date=data_date, unit='currency', value_type=VALUE_TYPE_CURRENCY,
            methodology=scenario.get('formula'),
            limitations=f"{scenario.get('label')} — one of several labeled EAC scenarios, never presented as THE forecast.",
        ))
    return items


# ─── Field and Manpower (Phase 5C item 6 — mandatory) ───────────────────

def build_field_manpower_evidence(
    project_id: str, version_id: str, data_date: Optional[str], productivity_result: Dict[str, Any],
    latest_weekly_report: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """`productivity_result` is EXACTLY cost_engine.compute_productivity()'s
    own return value (PLANNED/forecast labor HOURS, from the imported
    schedule's own resource loading — never recalculated here).
    `latest_weekly_report`, when supplied, is a plain dict of the most
    recent WeeklyFieldReport row's own fields (actual_headcount,
    next_week_forecast_headcount, pm_projected_headcount,
    monthly_target_headcount) — a deliberate MANUAL entry, never
    inferred from the schedule's planned hours. These two concepts are
    NEVER converted into each other anywhere in this codebase (see
    WeeklyFieldReport's own model docstring) — this builder preserves
    that same separation."""
    items = []
    if not productivity_result.get('available'):
        items.append(make_evidence_item(
            'field_manpower', project_id, 'plannedLaborHours', None, CONFIDENCE_UNAVAILABLE,
            schedule_version_id=version_id, data_date=data_date,
            limitations='No resource-loaded activities exist in this schedule — planned/actual labor hours are unavailable, never fabricated.',
        ))
    else:
        for metric_name, key in (
            ('budgetedLaborHours', 'budgetedHours'), ('actualLaborHours', 'actualHours'),
            ('remainingLaborHours', 'remainingHours'),
        ):
            items.append(make_evidence_item(
                'field_manpower', project_id, metric_name, productivity_result.get(key),
                CONFIDENCE_CALCULATED, schedule_version_id=version_id, data_date=data_date, unit='hours', value_type=VALUE_TYPE_FLOAT,
                methodology='cost_engine.compute_productivity — from the imported schedule\'s own resource loading, NEVER converted to/from a headcount figure.',
            ))
        items.append(make_evidence_item(
            'field_manpower', project_id, 'productivityFactor', productivity_result.get('productivityFactor'),
            CONFIDENCE_CALCULATED, schedule_version_id=version_id, data_date=data_date, value_type=VALUE_TYPE_FLOAT,
            limitations='Earned Hours / Actual Hours — a schedule-derived ratio, NOT a count of workers on site.',
        ))

    if not latest_weekly_report:
        items.append(make_evidence_item(
            'field_manpower', project_id, 'actualHeadcount', None, CONFIDENCE_UNAVAILABLE,
            limitations='No Weekly Field Report has been filed for this project — actual headcount is NEVER inferred from planned labor hours above.',
        ))
    else:
        for metric_name, key in (
            ('actualHeadcount', 'actual_headcount'), ('nextWeekForecastHeadcount', 'next_week_forecast_headcount'),
            ('pmProjectedHeadcount', 'pm_projected_headcount'), ('monthlyTargetHeadcount', 'monthly_target_headcount'),
        ):
            value = latest_weekly_report.get(key)
            items.append(make_evidence_item(
                'field_manpower', project_id, metric_name, value,
                CONFIDENCE_VERIFIED if value is not None else CONFIDENCE_UNAVAILABLE, value_type=VALUE_TYPE_COUNT,
                data_date=latest_weekly_report.get('week_start_date'),
                methodology='WeeklyFieldReport — a deliberate manual field entry, never derived from P6 resource/budgeted hours.',
            ))
    return items
