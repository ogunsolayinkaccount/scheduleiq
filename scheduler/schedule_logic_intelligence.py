"""
Schedule Logic Intelligence — relationship, calendar, and WBS deep
comparison across two schedule versions (ScheduleIQ 2.0 Phase 2D).

Pure, DB-free engine (same pattern as update_intelligence.py /
schedule_comparison.py / time_machine_history.py). The view layer passes
in plain dicts already resolved from the ORM (activities_json plus the
per-version Calendar rows) — nothing here queries the database.

── Relationship identity (the central problem this module solves) ────────
Each activity's `predecessors`/`successors` entries (parsers.py's TASKPRED
extraction) reference the OTHER activity by its raw XER `task_id` — the
exact "internal row id, never stable across two separate imports" this
codebase has always treated activity `id` as being (see _act_id's own
docstring convention throughout update_intelligence.py /
schedule_comparison.py / time_machine_history.py). A relationship's
`actId` is therefore only ever meaningful WITHIN the version it came
from. To compare relationships across two versions we must first resolve
every relationship endpoint to that SAME version's own Activity Code
(never compare raw actId values across versions — the Phase 2D spec's own
explicit warning), using that version's own id->code map built from its
own activities list. An endpoint that doesn't resolve within its own
version (points at a task_id absent from that version's own activities)
is a genuinely dangling/unmatched reference, not a parsing bug — reported
as such, never silently dropped or guessed at.

── Duplicate Activity Codes (confirmed against real data) ─────────────────
At least one real Project Barn version genuinely contains two different
activities sharing one Activity Code (see ScheduleUpload.
duplicate_activity_ids). `compare_relationships` is unaffected — it
resolves every relationship through its own raw task_id first, so
relationships belonging to either duplicate-coded activity still surface
correctly, merged under their shared code identity (the only sensible
outcome when the SOURCE data itself assigns one code to two rows — this
module does not invent a disambiguation scheme). The dict-keyed per-
activity lookups in `compare_calendar_assignments` and `compare_wbs`
(`{_act_id(a): a for a in activities}`), however, deterministically keep
whichever duplicate is LAST in iteration order and silently shadow the
other for that one lookup — confirmed via test to be a fixed, repeatable
outcome (never random) and confirmed to never misattribute a shadowed
activity's data to a DIFFERENT, unrelated activity. This is a disclosed
limitation of ambiguous source data, not a crash or a data-corrupting
defect, and is not worked around with a new, speculative matching rule.

── Calendar identity ───────────────────────────────────────────────────
Calendar rows (scheduler.models.Calendar) are scoped one-per-ScheduleUpload
and their `calendar_id` is likewise a raw XER id, NOT stable across
imports (confirmed empirically against the real Project Barn record: the
same-named "Standard 5 Day Workweek" calendar carries a different
calendar_id in different versions). Calendars are therefore matched by
NAME (the closest available stable, human-meaningful identifier) — never
by raw calendar_id, and a name match is a best-available heuristic, NOT
represented anywhere as a verified, confirmed-identical calendar object;
two differently-defined calendars that happen to share a name would
still be reported as "the same calendar", a limitation of the evidence
available, not a confirmed fact this module can independently verify.
Calendar ASSIGNMENT changes (which calendar an
activity points at) are read directly off each activity's own
`calendarName` field already embedded in activities_json, so this works
even for versions with no persisted Calendar rows (older imports / non-
XER sources). Calendar DEFINITION detail (standard_workweek/exceptions)
is only ever reported when `has_detailed_definition` is True for BOTH
compared calendars — otherwise explicitly "Unavailable", never guessed
from the mere existence of an hours-per-day figure.

── WBS identity ────────────────────────────────────────────────────────
Each activity already carries its own full WBS path, both as a human
code path (`wbsCode`, e.g. "AREA-A.FOUNDATIONS" — dot-joined short names,
root to leaf) and a raw id path (`wbsIdPath`). `wbsCode`'s ROOT segment
is this module's PRIMARY identity for a WBS node, with that root segment
EXCLUDED — confirmed empirically against the real Project Barn record
that a P6 export's single top-level WBS node is named after THAT
export's own filename/version label (e.g. "Barn 26-Aug-26- BLDG 2 COMP
1"), so including it would make every activity's full code differ
between any two versions regardless of any real WBS change, which is
exactly what a first implementation here did before this was caught in
live validation. Distinct sibling nodes with the same leaf name under
different parents still produce distinct comparable paths, so a plain
name never causes a false match (the Phase 2D spec's own explicit
warning: "do not assume similarly named WBS elements are the same").

`wbsId` (raw, per-import) is used only as a SECONDARY, explicitly-labeled
"candidate rename" signal — never a confirmed one — when the same
wbs_id shows up under a different code. Also confirmed empirically: on
the real Project Barn record, wbs_id values never coincided across two
separate imports at all (unlike calendar_id, which at least matched
within a SINGLE import's internal consistency) — this signal is
therefore a best-effort heuristic that may simply never fire for some
projects' export behavior, not a sign it is broken; callers should treat
an empty candidateRenames/parentHierarchyChanged result as "no renames
detected", never as "confirmed no renames occurred". There is no
persisted WBS node list independent of the activities that reference it
(xer_to_activities only returns the flat activity list), so a WBS node
with zero activities assigned in BOTH compared versions is invisible to
history by construction — a limitation, not a bug, and reported as such.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

ENGINE_VERSION = '1.0.0'

_REL_TYPES = ('FS', 'SS', 'FF', 'SF')


def _act_id(a: dict) -> str:
    return str(a.get('code') or a.get('id') or '')


def _num(v) -> Optional[float]:
    if v is None or v == '':
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


# ─── Relationship deep comparison ──────────────────────────────────────────

def _id_to_code_map(activities: List[dict]) -> Dict[str, str]:
    return {str(a.get('id')): _act_id(a) for a in activities if a.get('id') is not None}


def _canonical_relationships(activities: List[dict]) -> Tuple[set, Dict[str, list]]:
    """Returns (relationship_set, dangling_by_activity). `relationship_set`
    holds (predCode, succCode, relType, lagDays) tuples, built from each
    activity's OWN `successors` list (so every relationship is counted
    exactly once, not once from each side) and resolved through THIS
    version's own id->code map. `dangling_by_activity` collects, per
    activity code, the raw actId values its predecessor/successor list
    referenced that could not be resolved within this same version —
    pointers to a task_id this version's own activities list has no
    record of."""
    id_to_code = _id_to_code_map(activities)
    rels: set = set()
    dangling: Dict[str, list] = {}

    for a in activities:
        code = _act_id(a)
        for succ in (a.get('successors') or []):
            raw_id = str(succ.get('actId') or '')
            succ_code = id_to_code.get(raw_id)
            if succ_code is None:
                dangling.setdefault(code, []).append({'direction': 'successor', 'unresolvedActId': raw_id})
                continue
            rel_type = succ.get('relType') or 'FS'
            lag = _num(succ.get('lagDays')) or 0.0
            rels.add((code, succ_code, rel_type, lag))
        for pred in (a.get('predecessors') or []):
            raw_id = str(pred.get('actId') or '')
            pred_code = id_to_code.get(raw_id)
            if pred_code is None:
                dangling.setdefault(code, []).append({'direction': 'predecessor', 'unresolvedActId': raw_id})

    return rels, dangling


def compare_relationships(previous_activities: List[dict], current_activities: List[dict]) -> Dict[str, Any]:
    """Pair-level (pred, succ) relationship diff between two versions.
    Only ever classifies a pair as added/removed/changed when BOTH
    endpoint activities exist (by Activity Code) in BOTH versions — if
    either endpoint was itself added or removed between versions, the
    relationship's presence/absence is a consequence of that activity
    change, not an independent logic change, and is reported separately
    as `unmatchedReferences` rather than misleadingly as a relationship
    addition/removal."""
    prev_codes = {_act_id(a) for a in previous_activities}
    curr_codes = {_act_id(a) for a in current_activities}
    common_codes = prev_codes & curr_codes

    prev_rels, prev_dangling = _canonical_relationships(previous_activities)
    curr_rels, curr_dangling = _canonical_relationships(current_activities)

    def _both_endpoints_common(pred: str, succ: str) -> bool:
        return pred in common_codes and succ in common_codes

    prev_by_pair: Dict[Tuple[str, str], Tuple[str, float]] = {}
    for pred, succ, rel_type, lag in prev_rels:
        prev_by_pair[(pred, succ)] = (rel_type, lag)
    curr_by_pair: Dict[Tuple[str, str], Tuple[str, float]] = {}
    for pred, succ, rel_type, lag in curr_rels:
        curr_by_pair[(pred, succ)] = (rel_type, lag)

    added, removed, type_changed, lag_changed, unmatched = [], [], [], [], []

    for (pred, succ), (rel_type, lag) in curr_by_pair.items():
        if (pred, succ) in prev_by_pair:
            continue
        if _both_endpoints_common(pred, succ):
            added.append({'predecessorId': pred, 'successorId': succ, 'relationshipType': rel_type, 'lagDays': lag})
        else:
            unmatched.append({'predecessorId': pred, 'successorId': succ, 'relationshipType': rel_type, 'lagDays': lag, 'reason': 'ENDPOINT_NOT_PRESENT_IN_BOTH_VERSIONS', 'side': 'CURRENT_ONLY'})

    for (pred, succ), (rel_type, lag) in prev_by_pair.items():
        if (pred, succ) in curr_by_pair:
            continue
        if _both_endpoints_common(pred, succ):
            removed.append({'predecessorId': pred, 'successorId': succ, 'relationshipType': rel_type, 'lagDays': lag})
        else:
            unmatched.append({'predecessorId': pred, 'successorId': succ, 'relationshipType': rel_type, 'lagDays': lag, 'reason': 'ENDPOINT_NOT_PRESENT_IN_BOTH_VERSIONS', 'side': 'PREVIOUS_ONLY'})

    for pair in (set(prev_by_pair) & set(curr_by_pair)):
        pred, succ = pair
        prev_type, prev_lag = prev_by_pair[pair]
        curr_type, curr_lag = curr_by_pair[pair]
        if prev_type != curr_type:
            type_changed.append({'predecessorId': pred, 'successorId': succ, 'previousType': prev_type, 'currentType': curr_type, 'lagDays': curr_lag})
        elif prev_lag != curr_lag:
            lag_changed.append({'predecessorId': pred, 'successorId': succ, 'relationshipType': curr_type, 'previousLagDays': prev_lag, 'currentLagDays': curr_lag})

    dangling_report = []
    for code, entries in curr_dangling.items():
        for e in entries:
            dangling_report.append({'activityId': code, 'direction': e['direction'], 'unresolvedActId': e['unresolvedActId'], 'version': 'CURRENT'})
    for code, entries in prev_dangling.items():
        for e in entries:
            dangling_report.append({'activityId': code, 'direction': e['direction'], 'unresolvedActId': e['unresolvedActId'], 'version': 'PREVIOUS'})

    return {
        'engineVersion': ENGINE_VERSION,
        'added': added, 'removed': removed,
        'typeChanged': type_changed, 'lagChanged': lag_changed,
        'unmatchedReferences': unmatched,
        'danglingRelationships': dangling_report,
        'supportedRelationshipTypes': list(_REL_TYPES),
    }


# ─── Calendar intelligence ─────────────────────────────────────────────────

def compare_calendar_assignments(previous_activities: List[dict], current_activities: List[dict]) -> Dict[str, Any]:
    """Per-activity calendar ASSIGNMENT changes (which calendar an
    activity points at) — read directly from each activity's own
    `calendarName`, so this works even when no Calendar rows were
    persisted for one of the two versions. Only ever reported for
    activities present (by Activity Code) in BOTH versions."""
    prev_by_id = {_act_id(a): a for a in previous_activities}
    curr_by_id = {_act_id(a): a for a in current_activities}
    common = set(prev_by_id) & set(curr_by_id)

    changes = []
    for aid in common:
        prev_cal = prev_by_id[aid].get('calendarName') or ''
        curr_cal = curr_by_id[aid].get('calendarName') or ''
        if prev_cal != curr_cal:
            changes.append({'activityId': aid, 'previousCalendar': prev_cal or 'Unavailable', 'currentCalendar': curr_cal or 'Unavailable'})

    return {'engineVersion': ENGINE_VERSION, 'assignmentChanges': changes, 'changedCount': len(changes)}


def _calendar_key(c: Dict[str, Any]) -> str:
    return (c.get('name') or '').strip()


def compare_calendar_definitions(previous_calendars: List[Dict[str, Any]], current_calendars: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Added/removed/changed CALENDAR DEFINITIONS, matched by name (never
    by raw calendar_id, which is only valid within one import — see
    module docstring). `previous_calendars`/`current_calendars` are plain
    dicts shaped like scheduler.models.Calendar rows (one dict per
    calendar). Workweek/exception-level comparison is only ever attempted
    when BOTH matched calendars have has_detailed_definition=True;
    otherwise that calendar's definition-detail comparison is explicitly
    'UNAVAILABLE', never guessed from hours_per_day alone."""
    prev_by_name = {_calendar_key(c): c for c in previous_calendars if _calendar_key(c)}
    curr_by_name = {_calendar_key(c): c for c in current_calendars if _calendar_key(c)}
    common = set(prev_by_name) & set(curr_by_name)

    added = [{'name': n, 'calendarType': curr_by_name[n].get('calendar_type') or ''} for n in (set(curr_by_name) - set(prev_by_name))]
    removed = [{'name': n, 'calendarType': prev_by_name[n].get('calendar_type') or ''} for n in (set(prev_by_name) - set(curr_by_name))]

    changed = []
    for name in common:
        p, c = prev_by_name[name], curr_by_name[name]
        field_changes = {}
        for field in ('hours_per_day', 'hours_per_week', 'hours_per_month', 'hours_per_year'):
            pv, cv = p.get(field), c.get(field)
            if pv != cv:
                field_changes[field] = {'previous': pv, 'current': cv}
        if p.get('is_default') != c.get('is_default'):
            field_changes['is_default'] = {'previous': p.get('is_default'), 'current': c.get('is_default')}
        if p.get('calendar_type') != c.get('calendar_type'):
            field_changes['calendar_type'] = {'previous': p.get('calendar_type'), 'current': c.get('calendar_type')}

        both_detailed = bool(p.get('has_detailed_definition')) and bool(c.get('has_detailed_definition'))
        workweek_status = 'UNAVAILABLE'
        workweek_changed = None
        exceptions_status = 'UNAVAILABLE'
        exceptions_delta = None
        if both_detailed:
            workweek_status = 'COMPARED'
            workweek_changed = (p.get('standard_workweek') or {}) != (c.get('standard_workweek') or {})
            exceptions_status = 'COMPARED'
            prev_exc = {tuple(sorted(e.items())) for e in (p.get('exceptions') or [])}
            curr_exc = {tuple(sorted(e.items())) for e in (c.get('exceptions') or [])}
            exceptions_delta = {'added': len(curr_exc - prev_exc), 'removed': len(prev_exc - curr_exc)}

        if field_changes or workweek_changed or exceptions_delta:
            changed.append({
                'name': name, 'fieldChanges': field_changes,
                'workweekComparisonStatus': workweek_status, 'workweekChanged': workweek_changed,
                'exceptionsComparisonStatus': exceptions_status, 'exceptionsDelta': exceptions_delta,
            })

    return {
        'engineVersion': ENGINE_VERSION,
        'added': added, 'removed': removed, 'changed': changed,
    }


# ─── WBS intelligence ───────────────────────────────────────────────────────

def _comparable_wbs_key(wbs_path: str) -> str:
    """A ROOT-STRIPPED comparable WBS identity, built from `wbsPath`
    (parsers.py's " > "-joined FULL NAME ancestor path), NOT from the
    dot-joined `wbsCode` short-name path. Two reasons, both found during
    live validation against the real Project Barn record:

    1. A P6 export's root WBS node is named after THAT export's own
       filename/version label (e.g. "Barn 26-Aug-26- BLDG 2 COMP 1"), so
       the root segment is never a real identity signal and would
       otherwise make every activity's full path differ between any two
       versions regardless of any actual WBS change.
    2. `wbsCode` is dot-joined from short names that can themselves
       contain a literal period (the same root name above ends in "1."
       on at least one real import) — naively splitting that string on
       '.' then silently miscounts segments. `wbsPath`'s " > " separator
       is effectively collision-free for real-world WBS names, so it is
       used as the comparison key instead; `wbsCode` is still returned
       for DISPLAY only, never for matching.

    Falls back to the full path for a root-level activity itself
    (nothing to drop)."""
    parts = wbs_path.split(' > ')
    return ' > '.join(parts[1:]) if len(parts) > 1 else wbs_path


def _wbs_comparable_key_for_activity(a: dict) -> str:
    """The single source of truth for "this activity's comparable WBS
    identity" — used by both node reconstruction and the activities-
    moved check, so the two can never disagree. Falls back to the raw
    `wbsCode` when `wbsPath` isn't available (e.g. a non-XER import that
    never populated it) — unstripped in that case, since there is no
    delimiter to safely strip a root segment from, but still usable as
    an identity for THAT source's own (likely already-stable) codes."""
    path = a.get('wbsPath') or ''
    code = a.get('wbsCode') or ''
    if path:
        return _comparable_wbs_key(path)
    return code


def _wbs_nodes_from_activities(activities: List[dict]) -> Dict[str, Dict[str, Any]]:
    """Reconstructs the distinct WBS nodes actually REFERENCED by at least
    one activity in this version — there is no persisted WBS node list
    independent of the activities, so a node with zero assigned
    activities is invisible here by construction (see module docstring).
    Keyed by the ROOT-STRIPPED comparable path (_comparable_wbs_key) —
    never by the raw, full `wbsCode`/`wbsPath` (whose root segment is
    per-import) and never by raw `wbsId` alone."""
    nodes: Dict[str, Dict[str, Any]] = {}
    for a in activities:
        key = _wbs_comparable_key_for_activity(a)
        if not key:
            continue
        if key not in nodes:
            nodes[key] = {
                'wbsCode': a.get('wbsCode') or '', 'wbsId': a.get('wbsId') or '', 'name': a.get('wbs') or '',
                'path': a.get('wbsPath') or '', 'level': a.get('wbsLevel') or 0,
                'idPath': list(a.get('wbsIdPath') or []),
            }
    return nodes


def compare_wbs(previous_activities: List[dict], current_activities: List[dict]) -> Dict[str, Any]:
    """Added/removed WBS nodes, parent-hierarchy changes, activities moved
    between WBS elements, and candidate (never confirmed) renames. See
    the module docstring for why `wbsCode` is the primary identity and
    `wbsId` only a secondary, explicitly-labeled heuristic.

    Renames and parent-hierarchy changes are both detected the same way —
    by matching a node's own raw leaf wbsId (idPath[-1]) across versions,
    since `wbsCode` itself is a pure function of the node's full ancestor
    chain and can never usefully be compared against itself for either
    question. A rename changes the leaf's own code text while its raw id
    (and its immediate parent's raw id) stays the same; a reparent changes
    the immediate parent's raw id (idPath[-2]) while the leaf's own raw id
    stays the same — independent of whether any name in the chain changed,
    so an ancestor being renamed alone never falsely looks like a reparent."""
    prev_nodes = _wbs_nodes_from_activities(previous_activities)
    curr_nodes = _wbs_nodes_from_activities(current_activities)
    prev_codes, curr_codes = set(prev_nodes), set(curr_nodes)

    removed_codes = prev_codes - curr_codes
    added_codes = curr_codes - prev_codes

    prev_by_leaf = {n['idPath'][-1]: (code, n) for code, n in prev_nodes.items() if n['idPath']}
    curr_by_leaf = {n['idPath'][-1]: (code, n) for code, n in curr_nodes.items() if n['idPath']}

    # Candidate renames — same raw leaf wbsId appears under a different
    # wbsCode on each side. Reported separately from a plain add/remove,
    # and explicitly labeled "candidate": wbsId is per-import scoped and
    # never independently verified (module docstring).
    candidate_renames = []
    parent_changed = []
    for leaf_id, (prev_code, prev_node) in prev_by_leaf.items():
        match = curr_by_leaf.get(leaf_id)
        if not match:
            continue
        curr_code, curr_node = match
        prev_parent_id = prev_node['idPath'][-2] if len(prev_node['idPath']) >= 2 else None
        curr_parent_id = curr_node['idPath'][-2] if len(curr_node['idPath']) >= 2 else None
        if prev_code != curr_code:
            candidate_renames.append({'previousCode': prev_code, 'currentCode': curr_code, 'sharedWbsId': leaf_id})
        if prev_parent_id != curr_parent_id:
            parent_changed.append({'wbsId': leaf_id, 'wbsCode': curr_code, 'previousParentWbsId': prev_parent_id, 'currentParentWbsId': curr_parent_id})

    renamed_prev_codes = {r['previousCode'] for r in candidate_renames}
    renamed_curr_codes = {r['currentCode'] for r in candidate_renames}

    added = [{'wbsCode': curr_nodes[key]['wbsCode'], 'name': curr_nodes[key]['name'], 'path': curr_nodes[key]['path']} for key in (added_codes - renamed_curr_codes)]
    removed = [{'wbsCode': prev_nodes[key]['wbsCode'], 'name': prev_nodes[key]['name'], 'path': prev_nodes[key]['path']} for key in (removed_codes - renamed_prev_codes)]

    # Activities moved between WBS elements — same Activity Code present
    # in both versions, different (root-stripped) comparable WBS path.
    # Matched on the SAME robust key _wbs_nodes_from_activities uses;
    # displayed using wbsCode (the short-code path) purely for
    # readability, never for matching.
    prev_wbs_by_act = {_act_id(a): (_wbs_comparable_key_for_activity(a), a.get('wbsCode') or '') for a in previous_activities}
    curr_wbs_by_act = {_act_id(a): (_wbs_comparable_key_for_activity(a), a.get('wbsCode') or '') for a in current_activities}
    moved = []
    for aid in (set(prev_wbs_by_act) & set(curr_wbs_by_act)):
        (prev_key, prev_display), (curr_key, curr_display) = prev_wbs_by_act[aid], curr_wbs_by_act[aid]
        if prev_key != curr_key and prev_key and curr_key:
            moved.append({'activityId': aid, 'previousWbsCode': prev_display, 'currentWbsCode': curr_display})

    return {
        'engineVersion': ENGINE_VERSION,
        'added': added, 'removed': removed,
        'candidateRenames': candidate_renames,
        'parentHierarchyChanged': parent_changed,
        'activitiesMoved': moved,
        'coverageNote': (
            'WBS nodes with no activities assigned in either compared version are not visible to this comparison — '
            'only nodes referenced by at least one activity can be detected. If the internal WBS id does not persist '
            'between the two selected imports (confirmed to happen on some real exports), a single structural reparent '
            'affecting many descendant activities is reported as that many individual "activities moved" entries, '
            'not as one consolidated WBS-node move — read a large activitiesMoved count together with the "moved to" '
            'paths below before assuming many separate decisions were made.'
        ),
    }
