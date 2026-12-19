"""
Project Time Machine — multi-version historical analysis (ScheduleIQ 2.0
Phase 2C, first increment). Pure, DB-free engine (same pattern as
update_intelligence.py) — walks an ORDERED (oldest-first) list of
schedule versions and builds version-trend, milestone-history, and
activity-history results.

Reuses activity_analysis.classify_total_float_criticality /
classify_longest_path_status for EVERY per-activity classification below
— never a third, separate definition of criticality or Longest Path, and
never one derived from the other (ScheduleIQ 2.0 Phase 2 Analytical
Integrity Correction, commit 14210a9, applies here too).

Matches activities by _act_id (Activity Code, falling back to raw id) —
the same convention update_intelligence.py / schedule_comparison.py
already use — never a schedule version's own internal database row id,
which is never stable across two separate imports.

Deliberately scoped to what this increment delivers: multi-version
criticality/Longest-Path/float trends, milestone evolution across many
versions, and activity history. Relationship/calendar/WBS deep
comparisons are NOT implemented here — see the delivery report for why.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, List, Optional

from .activity_analysis import classify_total_float_criticality, classify_longest_path_status

ENGINE_VERSION = '1.0.0'

# A single trend/history request is bounded to this many versions —
# "avoid sending complete schedule datasets to the browser unnecessarily"
# / bounded API responses. Enforced by the view layer, documented here
# since it shapes this module's own performance characteristics.
MAX_VERSIONS = 30


def _act_id(a: dict) -> str:
    return str(a.get('code') or a.get('id') or '')


def _parse_date(v) -> Optional[date]:
    if v is None or v == '':
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    if isinstance(v, str):
        try:
            return date.fromisoformat(v[:10])
        except ValueError:
            return None
    return None


def _current_finish(a: dict) -> Optional[date]:
    for k in ('finish', 'earlyFinish', 'remainFinish', 'lateFinish', 'bFinish'):
        d = _parse_date(a.get(k))
        if d:
            return d
    return None


def _current_start(a: dict) -> Optional[date]:
    for k in ('start', 'earlyStart', 'remainStart', 'lateStart', 'bStart'):
        d = _parse_date(a.get(k))
        if d:
            return d
    return None


def _actual_finish(a: dict) -> Optional[date]:
    """The genuinely ACTUAL finish — only when the activity's own status
    says it actually completed (P6's 'finish'/act_end_date field is only
    ever populated once an activity has truly finished; confirmed
    empirically that every TK_NotStart/TK_Active row carries a blank
    value there). Never a forecast value standing in for an actual one."""
    if a.get('status') != 'TK_Complete':
        return None
    return _parse_date(a.get('finish'))


def _forecast_finish(a: dict) -> Optional[date]:
    """The CURRENT forecast finish — early/remain/late dates only, never
    the actual-finish field and never the schedule's own target/baseline
    field (bFinish), which this module never presents as a forecast or as
    an approved contract baseline (see build_milestone_history's
    docstring on baseline_activities being the only verified baseline
    source). None once the activity has actually finished — forecasting
    a date that already happened would be misleading, not informative."""
    if _actual_finish(a) is not None:
        return None
    for k in ('earlyFinish', 'remainFinish', 'lateFinish'):
        d = _parse_date(a.get(k))
        if d:
            return d
    return None


def _actual_start(a: dict) -> Optional[date]:
    """The genuinely ACTUAL start — only once the activity has actually
    begun (status TK_Active or TK_Complete; P6's 'start'/act_start_date
    field is blank for TK_NotStart). Mirrors _actual_finish's convention."""
    if a.get('status') not in ('TK_Active', 'TK_Complete'):
        return None
    return _parse_date(a.get('start'))


def _forecast_start(a: dict) -> Optional[date]:
    """The CURRENT forecast start — mirrors _forecast_finish's convention,
    never the actual-start field and never bStart."""
    if _actual_start(a) is not None:
        return None
    for k in ('earlyStart', 'remainStart', 'lateStart'):
        d = _parse_date(a.get(k))
        if d:
            return d
    return None


def _num(v) -> Optional[float]:
    if v is None or v == '':
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _apply_filters(activities: List[dict], wbs: Optional[str], area: Optional[str]) -> List[dict]:
    out = activities
    if wbs:
        out = [a for a in out if (a.get('wbsId') or a.get('wbs')) == wbs]
    if area:
        out = [a for a in out if (a.get('area') or '') == area]
    return out


def longest_path_coverage(activities: List[dict]) -> Dict[str, Any]:
    counts = {'YES': 0, 'NO': 0, 'UNAVAILABLE': 0, 'UNKNOWN_LEGACY': 0}
    for a in activities:
        counts[classify_longest_path_status(a)] += 1
    total = len(activities)
    verified = counts['YES'] + counts['NO']
    return {
        'yes': counts['YES'], 'no': counts['NO'], 'unavailable': counts['UNAVAILABLE'], 'unknownLegacy': counts['UNKNOWN_LEGACY'],
        'total': total, 'verifiedCount': verified,
        'coveragePct': round(verified / total * 100, 1) if total else None,
    }


# ── Version trend — criticality & float, per version + per step ───────────

def build_version_trend(versions: List[Dict[str, Any]], wbs: Optional[str] = None, area: Optional[str] = None) -> Dict[str, Any]:
    """`versions`: [{versionId, versionLabel, dataDate, activities}],
    OLDEST FIRST (the view layer's responsibility — see views.py's
    _resolve_version_range, which always re-derives this order from
    version_chronology rather than trusting caller-supplied order).

    Per-version snapshot counts are always available (Total Float is
    always present when imported). Per-STEP transition counts only ever
    compare two ADJACENT versions in this exact list — never a comparison
    across a gap, which would conflate several periods' worth of change
    into one number and misattribute when it happened."""
    points = []
    for v in versions:
        acts = _apply_filters(v['activities'], wbs, area)
        by_id = {_act_id(a): a for a in acts}
        critical_ids = {aid for aid, a in by_id.items() if classify_total_float_criticality(a)}
        negative_ids = {aid for aid, a in by_id.items() if (_num(a.get('totalFloat')) or 0) < 0 and _num(a.get('totalFloat')) is not None}
        lp = longest_path_coverage(acts)
        points.append({
            'versionId': v['versionId'], 'versionLabel': v['versionLabel'], 'dataDate': v['dataDate'],
            'totalActivityCount': len(acts),
            'criticalCount': len(critical_ids), 'negativeFloatCount': len(negative_ids),
            'longestPathCoverage': lp,
            '_criticalIds': critical_ids, '_byId': by_id,
        })

    steps = []
    for i in range(1, len(points)):
        prev, curr = points[i - 1], points[i]
        prev_ids, curr_ids = set(prev['_byId']), set(curr['_byId'])
        matched = prev_ids & curr_ids

        newly_critical = sum(1 for aid in matched if aid not in prev['_criticalIds'] and aid in curr['_criticalIds'])
        no_longer_critical = sum(1 for aid in matched if aid in prev['_criticalIds'] and aid not in curr['_criticalIds'])

        prev_status = {aid: classify_longest_path_status(prev['_byId'][aid]) for aid in matched}
        curr_status = {aid: classify_longest_path_status(curr['_byId'][aid]) for aid in matched}
        both_verified = {aid for aid in matched if prev_status[aid] in ('YES', 'NO') and curr_status[aid] in ('YES', 'NO')}
        became_lp = sum(1 for aid in both_verified if prev_status[aid] == 'NO' and curr_status[aid] == 'YES')
        left_lp = sum(1 for aid in both_verified if prev_status[aid] == 'YES' and curr_status[aid] == 'NO')

        steps.append({
            'fromVersionId': prev['versionId'], 'toVersionId': curr['versionId'],
            'activitiesAdded': len(curr_ids - prev_ids), 'activitiesRemoved': len(prev_ids - curr_ids),
            'newlyCritical': newly_critical, 'noLongerCritical': no_longer_critical,
            'becameOnLongestPath': became_lp, 'leftLongestPath': left_lp,
            'bothSidesVerifiedLongestPathCount': len(both_verified),
        })

    for p in points:
        del p['_criticalIds']
        del p['_byId']

    return {
        'engineVersion': ENGINE_VERSION,
        'criticalityBasis': 'TOTAL_FLOAT_LTE_ZERO',
        'points': points, 'steps': steps,
    }


# ── Milestone history — one or more milestones, across many versions ──────

def build_milestone_history(
    versions: List[Dict[str, Any]], milestone_ids: List[str],
    baseline_activities: Optional[List[dict]] = None,
) -> Dict[str, Any]:
    """For each requested milestone Activity ID, one row per version in
    the given (oldest-first) list — present/absent, finish, Total Float,
    variance against the supplied baseline (never fabricated when no
    baseline is given: baselineVarianceDays stays None), and movement
    from the immediately preceding version THIS milestone was actually
    present in (never a gap-spanning comparison). Never infers that an
    absent milestone was completed — `present: False` is the only
    statement made about it.

    `actualFinish`/`forecastFinish` are purely additive, explicitly-
    separated views of the same underlying date `finish`/movement/
    variance already use (never a second, independent calculation) — so
    a multi-milestone chart can distinguish "this already happened" from
    "this is still a forecast" without the UI guessing from `finish`
    alone. `baseline_activities`, when supplied, is an explicit,
    user-designated BASELINE SCHEDULE VERSION — the only thing this
    function ever calls a baseline; it never treats an activity's own
    bStart/bFinish (that version's own internal target dates) as an
    approved contract baseline."""
    baseline_by_id = {_act_id(a): a for a in (baseline_activities or [])}
    version_by_ids = [{_act_id(a): a for a in v['activities']} for v in versions]

    results = []
    for mid in milestone_ids:
        rows = []
        prev_finish: Optional[date] = None
        activity_name = ''
        for v, by_id in zip(versions, version_by_ids):
            a = by_id.get(mid)
            if a is None:
                rows.append({
                    'versionId': v['versionId'], 'versionLabel': v['versionLabel'], 'dataDate': v['dataDate'],
                    'present': False, 'finish': None, 'actualFinish': None, 'forecastFinish': None, 'totalFloat': None,
                    'baselineVarianceDays': None, 'movementFromPreviousDays': None,
                })
                continue
            if not activity_name:
                activity_name = a.get('name') or ''
            finish = _current_finish(a)
            bl = baseline_by_id.get(mid)
            bl_finish = _current_finish(bl) if bl else None
            baseline_variance = (finish - bl_finish).days if (finish and bl_finish) else None
            movement = (finish - prev_finish).days if (finish and prev_finish) else None
            actual_finish = _actual_finish(a)
            forecast_finish = _forecast_finish(a)
            rows.append({
                'versionId': v['versionId'], 'versionLabel': v['versionLabel'], 'dataDate': v['dataDate'],
                'present': True, 'finish': finish.isoformat() if finish else None,
                'actualFinish': actual_finish.isoformat() if actual_finish else None,
                'forecastFinish': forecast_finish.isoformat() if forecast_finish else None,
                'totalFloat': _num(a.get('totalFloat')),
                'baselineVarianceDays': baseline_variance, 'movementFromPreviousDays': movement,
            })
            if finish:
                prev_finish = finish

        variances = [r['baselineVarianceDays'] for r in rows if r['baselineVarianceDays'] is not None]
        peak_delay = max(variances) if variances else None
        current_delay = next((r['baselineVarianceDays'] for r in reversed(rows) if r['baselineVarianceDays'] is not None), None)
        # "Latest recovery" — the most recent (chronologically LAST) step
        # where this milestone's finish moved earlier than the version
        # before it — a time-ordered concept, not "biggest ever".
        latest_recovery = None
        for r in reversed(rows):
            if r['movementFromPreviousDays'] is not None and r['movementFromPreviousDays'] < 0:
                latest_recovery = -r['movementFromPreviousDays']
                break

        results.append({
            'activityId': mid, 'activityName': activity_name, 'rows': rows,
            'peakDelayDays': peak_delay, 'currentDelayDays': current_delay, 'latestRecoveryDays': latest_recovery,
            'hasBaseline': bool(baseline_activities),
        })

    return {'engineVersion': ENGINE_VERSION, 'milestones': results}


# ── Activity history — one activity, across many versions ─────────────────

def build_activity_history(versions: List[Dict[str, Any]], activity_id: str) -> Dict[str, Any]:
    """One row per version for a single Activity ID — full field snapshot
    when present, an explicit `present: False` when not (never inferring
    completion from absence). Tracks whether the activity ever
    disappeared-then-reappeared, a signal worth surfacing rather than
    silently treating the two spans as unrelated."""
    rows = []
    was_present = False
    ever_disappeared = False
    reappeared = False
    first_appeared_index: Optional[int] = None

    for i, v in enumerate(versions):
        by_id = {_act_id(a): a for a in v['activities']}
        a = by_id.get(activity_id)
        if a is None:
            if was_present:
                ever_disappeared = True
            was_present = False
            rows.append({
                'versionId': v['versionId'], 'versionLabel': v['versionLabel'], 'dataDate': v['dataDate'],
                'present': False,
            })
            continue

        if first_appeared_index is None:
            first_appeared_index = i
        elif ever_disappeared and not was_present:
            reappeared = True
        was_present = True

        finish, start = _current_finish(a), _current_start(a)
        forecast_start, forecast_finish = _forecast_start(a), _forecast_finish(a)
        rows.append({
            'versionId': v['versionId'], 'versionLabel': v['versionLabel'], 'dataDate': v['dataDate'],
            'present': True,
            'activityName': a.get('name') or '', 'wbs': a.get('wbs') or '', 'area': a.get('area') or '',
            'originalDuration': _num(a.get('dur')), 'remainingDuration': _num(a.get('remainDur')),
            'start': start.isoformat() if start else None, 'finish': finish.isoformat() if finish else None,
            'actualStart': a.get('start'), 'actualFinish': a.get('finish'),
            'forecastStart': forecast_start.isoformat() if forecast_start else None,
            'forecastFinish': forecast_finish.isoformat() if forecast_finish else None,
            'status': a.get('status') or '', 'pctComplete': _num(a.get('pctComplete')), 'pctCompleteType': a.get('pctCompleteType'),
            'totalFloat': _num(a.get('totalFloat')),
            'totalFloatCriticality': classify_total_float_criticality(a),
            'longestPathStatus': classify_longest_path_status(a),
            'calendarId': a.get('calendarId') or '', 'calendarName': a.get('calendarName') or '',
            'constraintType': a.get('constraintType') or '', 'constraintDate': a.get('constraintDate'),
            'predecessorCount': len(a.get('predecessors') or []), 'successorCount': len(a.get('successors') or []),
            'predecessors': a.get('predecessors') or [], 'successors': a.get('successors') or [],
        })

    return {
        'engineVersion': ENGINE_VERSION, 'activityId': activity_id,
        'firstAppearedIndex': first_appeared_index, 'everDisappeared': ever_disappeared, 'reappeared': reappeared,
        'rows': rows,
    }


def search_activities(
    versions: List[Dict[str, Any]], query: str, limit: int = 20,
    milestones_only: bool = False, wbs: Optional[str] = None, area: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Searches only the LATEST version in the given (oldest-first) list
    for activities whose Activity ID or Name contains `query` (case-
    insensitive) — a lightweight picker for the Activity History and
    Milestone Evolution search boxes. Not a full-history search; picking
    an id from this list is what build_activity_history/build_milestone_
    history then walk across every version. `milestones_only` narrows the
    picker to isMilestone activities (for the Milestone Evolution tab's
    multi-select); `wbs`/`area` apply the same filters _apply_filters
    already uses elsewhere, so a picker scoped to one area of the
    schedule only ever surfaces candidates from that area."""
    if not versions:
        return []
    latest = versions[-1]
    q = (query or '').strip().lower()
    if not q:
        return []
    candidates = _apply_filters(latest['activities'], wbs, area)
    out = []
    for a in candidates:
        if milestones_only and not a.get('isMilestone'):
            continue
        aid = _act_id(a)
        name = a.get('name') or ''
        if q in aid.lower() or q in name.lower():
            out.append({'activityId': aid, 'activityName': name, 'isMilestone': bool(a.get('isMilestone'))})
            if len(out) >= limit:
                break
    return out
