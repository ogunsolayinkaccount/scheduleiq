"""
Recovery Scenario Engine — ScheduleIQ

Scenario planning, not schedule editing: every function here works on a
deep copy of the activity list and NEVER touches the stored ScheduleUpload.

Two classes of assumption:
  - CALCULABLE — reduce_duration, remove_lag/reduce_lag, change_relationship_type,
    add_relationship, remove_relationship, inject_delay, change_constraint.
    These are applied to the relationship network, then a real forward/
    backward-pass CPM (the same algorithm as frontend/cpm.ts, ported here
    since the Recovery Planner is a backend service) recomputes early/late
    dates, float, and the scenario's critical path. This IS a genuine CPM
    recalculation — unlike the Critical Path tab's relationship trace,
    which explicitly is not one. It is always labeled "ScheduleIQ Scenario
    Calculation", never presented as imported P6 CPM.
  - ADVISORY — increase_crew, overtime, additional_shifts, parallel_work,
    accelerate_engineering, accelerate_procurement, accelerate_prefab,
    split_activity, productivity_improvement, other. These cannot be
    objectively turned into a day count from schedule logic alone (Phase
    3's own instruction: never automatically convert added manpower into
    duration reduction without explicit, validated quantity/productivity/
    crew-size/working-hours/remaining-work assumptions), so they're
    recorded with a note and excluded from the calculated recovery-days
    figure — never silently assigned a fabricated number of days.

Calendar awareness (Schedule Risk/Recovery phase): when a `calendars` map
({calendarId: CalendarDefinition}) is supplied, each activity's own
duration-forward/backward shift (ES->EF, LF->LS) uses that activity's real
working-day calendar (calendar_engine.add_working_days) instead of raw
calendar-day arithmetic. Relationship LAG values are still applied as
calendar days regardless — P6's own lag-calendar semantics are genuinely
ambiguous across implementations, and this engine does not claim a fidelity
it can't support. Every scenario result discloses `calendarConfidence` so
this is never a silent guess. A calendar's own precision is whole-day only
(working or non-working) — this engine does not model partial/fractional
working hours within a day, so two calendars with the same working-day
pattern but different hours-per-day (e.g. a 6x10 vs. a plain 6-day
calendar) produce identical duration shifts; only each DAY's working/
non-working status, never its hour count, affects the result.

Relationship lag-calendar CONVENTION (Phase 3B item 2): P6 lets a project
specify which calendar governs a relationship's lag — the predecessor's,
the successor's, the project default, or a 24-hour calendar. This system
never determines that setting: the XER importer (parsers.py) does not
parse the SCHEDOPTIONS table, and no raw source file is retained after
import to inspect it later. Lag is therefore ALWAYS applied as plain
calendar-day arithmetic, uniformly, regardless of either activity's
calendar — this is a deliberate, disclosed choice to avoid guessing a
convention with no source evidence behind it, never a silent default to
one specific convention. `relationshipLagCalendarConvention` in
compute_control_run's confidence indicators makes this checkable: it is
never VALIDATED once any relationship actually carries non-zero lag.

Data Date discipline (corrected, Phase 3B item 1 — the first increment's
version of this paragraph described the OPPOSITE of what is now
implemented, after the Phase 3 first-increment report's claim that
predecessor logic could override an actual start was reviewed and
rejected as unacceptable): an activity's actual start/finish (`start`/
`finish`) is an immutable historical fact and is NEVER overridden by
predecessor logic, a constraint, or anything else in this pass — `es`
is pinned to `started` unconditionally whenever it exists, full stop. A
completed activity (pctComplete >= 100) also contributes zero remaining
duration, so `ef == es`. This is NOT this engine's choice of P6's
Retained-Logic or Progress-Override convention — it implements neither
of those in full (both concern how an out-of-sequence actual start
affects the SCHEDULING of remaining/downstream work, which this engine
does not model); it is simply the one rule both conventions agree on
(an actual date is never rewritten), plus an explicit `outOfSequence`
flag per activity (true when predecessor logic alone would have
computed a LATER start than the real one) so a genuinely out-of-
sequence activity is disclosed rather than silently resolved either
way. `actualStart`/`actualFinish` are additionally reported verbatim in
every per-activity result, independent of `earlyStart`/`earlyFinish`,
so a caller never has to infer one from the other.

Constraint handling (Phase 3, CPM Validation — confirmed against real
Project Barn data, which uses CS_MSOA/CS_ALAP/CS_MEOB/CS_MEOA): only
CS_MSOA (Start On or After — an early-start floor) and CS_MEOB (Finish
On or Before — a late-finish ceiling) are genuinely applied in the
forward/backward pass, and never on an activity that already has an
actual start (a constraint must never override real progress). Every
other constraint type encountered — As-Late-As-Possible, Mandatory
Start/Finish, Finish-On-or-After, and any other code — is a genuinely
different CPM mechanism this engine does not reproduce; it is counted
in `constraintCoverage.unsupported`, never silently ignored or
approximated as one of the two supported types. This constraint support
exists only in this backend engine, not in frontend/cpm.ts (the
Critical Path Explorer's own, separate, display-only relationship
trace, which this phase does not touch).

Primavera P6 equivalence disclaimer (Phase 3 CPM Validation): this is a
genuine forward/backward-pass CPM, but it has NOT been independently
validated against actual P6 recalculation results on a shared schedule,
does not model out-of-sequence progress (P6's Retained Logic vs.
Progress Override distinction), always applies relationship lag as
calendar days regardless of calendar availability, and supports only
the two constraint types above. See
scheduler/tests/test_recovery_cpm_validation.py for the exact,
deterministic behaviors this has been proven to reproduce.
"""

from __future__ import annotations

import copy
import statistics
import time
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from . import calendar_engine
from .calendar_engine import CalendarDefinition
from .schedule_comparison import _id_to_code_name

CALCULABLE_TYPES = {
    'reduce_duration', 'remove_lag', 'reduce_lag',
    'change_relationship_type', 'add_relationship', 'remove_relationship',
    'inject_delay', 'change_constraint',
}
ADVISORY_TYPES = {
    'increase_crew', 'overtime', 'additional_shifts', 'parallel_work',
    'accelerate_engineering', 'accelerate_procurement',
    'accelerate_prefab', 'split_activity', 'productivity_improvement', 'other',
}

# P6 constraint type codes this engine can actually APPLY in the forward/
# backward pass (CPM Validation, Phase 3 item 2) — confirmed against real
# Project Barn data, which uses exactly these codes plus CS_ALAP and
# CS_MEOA. Only a floor-on-early-start and a ceiling-on-late-finish are
# implemented; anything else (As-Late-As-Possible, Mandatory Start/
# Finish, Finish-On-or-After) is a genuinely different CPM mechanism this
# engine does not claim to reproduce — it is counted in
# `unsupportedConstraintTypes` and never silently ignored or approximated.
SUPPORTED_CONSTRAINT_TYPES = {'CS_MSOA', 'CS_MEOB'}

# Every P6 constraint code this engine recognizes well enough to RECORD
# via change_constraint — a superset of SUPPORTED_CONSTRAINT_TYPES, since
# a user may legitimately want to model a constraint type the CPM pass
# can't apply yet (e.g. CS_ALAP) and see that disclosed as a warning,
# rather than being told the type itself is invalid.
_KNOWN_P6_CONSTRAINT_TYPES = {
    'CS_MSOA', 'CS_MSOB', 'CS_MSO', 'CS_MEOA', 'CS_MEOB', 'CS_MEO', 'CS_ALAP',
}
_DATE_REQUIRING_CONSTRAINT_TYPES = {'CS_MSOA', 'CS_MSOB', 'CS_MSO', 'CS_MEOA', 'CS_MEOB', 'CS_MEO'}


def _constraint_date(a: dict) -> Optional[date]:
    return _parse_date(a.get('constraintDate'))


def _act_id(a: dict) -> str:
    return str(a.get('code') or a.get('id') or '')


def _parse_date(v) -> Optional[date]:
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    if isinstance(v, str) and v:
        try:
            return date.fromisoformat(v[:10])
        except ValueError:
            return None
    return None


def _add_days(d: Optional[date], n: float) -> Optional[date]:
    return d + timedelta(days=round(n)) if d else None


def _shift_by_duration(d: Optional[date], dur: float, calendar: Optional[CalendarDefinition], forward: bool) -> Tuple[Optional[date], bool]:
    """Shifts `d` by `dur` days in the given direction, using the activity's
    real working-day calendar when available. Returns (new_date, used_calendar)
    so callers can track calendar confidence per activity — never silently
    guesses a Mon-Fri workweek when the calendar is unavailable/low-confidence;
    it falls back to calendar-day arithmetic (the pre-existing behavior) and
    reports that fallback happened."""
    if d is None:
        return None, False
    n = round(dur) if forward else -round(dur)
    if calendar is not None:
        shifted = calendar_engine.add_working_days(d, n, calendar)
        if shifted is not None:
            return shifted, True
    return _add_days(d, n), False


def _duration_of(a: dict) -> float:
    if (a.get('pctComplete') or 0) >= 100:
        return 0.0
    return float(a.get('remainDur') if a.get('remainDur') is not None else (a.get('dur') or 0.0))


def _resolve_actid(raw_id: Optional[str], id_map: Dict[str, Tuple[str, str]]) -> str:
    """Resolves a predecessor/successor `actId` (which XER stores as the
    raw internal task_id, not the human-readable code) through id_map —
    the exact same convention schedule_comparison._relationship_keys uses.
    Falls back to the raw id unchanged when it isn't in the map (e.g. a
    non-XER source where id already equals code)."""
    if not raw_id:
        return ''
    return id_map.get(raw_id, (raw_id, ''))[0] or raw_id


def apply_scenario_actions(
    activities: List[dict], actions: List[dict],
) -> Tuple[List[dict], List[dict], List[dict], List[str]]:
    """
    Returns (modified_activities, applied_calculable_actions, advisory_actions, warnings).
    `activities` is deep-copied — the caller's list (and the DB row it came
    from) is never mutated. Activity/relationship ids in `actions` are
    Activity Codes (as shown to the scheduler); resolved against the same
    raw-task_id -> code map used everywhere else so this works correctly on
    real XER imports, not just fixtures where id happens to equal code.
    """
    acts = copy.deepcopy(activities)
    id_map = _id_to_code_name(acts)
    by_id = {_act_id(a): a for a in acts}
    applied: List[dict] = []
    advisory: List[dict] = []
    warnings: List[str] = []
    open_end_warnings: List[str] = []

    def _pred_actid(p):
        return _resolve_actid(str(p.get('actId') or ''), id_map)

    for action in actions:
        t = action.get('type')

        if t == 'reduce_duration':
            aid = action.get('activityId')
            a = by_id.get(aid)
            if not a:
                warnings.append(f'Activity {aid} not found — action skipped.')
                continue
            try:
                new_dur = float(action['newDuration'])
            except (KeyError, TypeError, ValueError):
                warnings.append(f'{aid}: invalid newDuration — action skipped.')
                continue
            orig = a.get('dur') or 0.0
            if new_dur >= orig:
                warnings.append(f'{aid}: new duration {new_dur}d is not less than current {orig}d — no effect.')
                continue
            a['dur'] = new_dur
            pct = a.get('pctComplete') or 0.0
            a['remainDur'] = max(0.0, new_dur * (1 - pct / 100.0))
            applied.append(action)

        elif t in ('remove_lag', 'reduce_lag'):
            pred_id, succ_id = action.get('predecessorId'), action.get('successorId')
            succ = by_id.get(succ_id)
            pred = by_id.get(pred_id)
            if not succ or not pred:
                warnings.append(f'Relationship {pred_id} -> {succ_id}: activity not found — action skipped.')
                continue
            new_lag = 0.0 if t == 'remove_lag' else float(action.get('newLagDays', 0) or 0)
            found = False
            for p in (succ.get('predecessors') or []):
                if _pred_actid(p) == pred_id:
                    p['lagDays'] = new_lag
                    found = True
            for s in (pred.get('successors') or []):
                if _pred_actid(s) == succ_id:
                    s['lagDays'] = new_lag
            if not found:
                warnings.append(f'Relationship {pred_id} -> {succ_id} not found — action skipped.')
                continue
            applied.append(action)

        elif t == 'change_relationship_type':
            pred_id, succ_id, new_type = action.get('predecessorId'), action.get('successorId'), action.get('newRelType')
            succ = by_id.get(succ_id)
            pred = by_id.get(pred_id)
            if not succ or not pred or new_type not in ('FS', 'SS', 'FF', 'SF'):
                warnings.append(f'Relationship {pred_id} -> {succ_id}: invalid change — action skipped.')
                continue
            for p in (succ.get('predecessors') or []):
                if _pred_actid(p) == pred_id:
                    p['relType'] = new_type
            for s in (pred.get('successors') or []):
                if _pred_actid(s) == succ_id:
                    s['relType'] = new_type
            applied.append(action)

        elif t == 'remove_relationship':
            pred_id, succ_id = action.get('predecessorId'), action.get('successorId')
            succ = by_id.get(succ_id)
            pred = by_id.get(pred_id)
            if not succ or not pred:
                warnings.append(f'Relationship {pred_id} -> {succ_id}: activity not found — action skipped.')
                continue
            succ['predecessors'] = [p for p in (succ.get('predecessors') or []) if _pred_actid(p) != pred_id]
            pred['successors'] = [s for s in (pred.get('successors') or []) if _pred_actid(s) != succ_id]
            applied.append(action)
            # Open-end check (item 31): does removing this relationship leave
            # the predecessor with no successors, or the successor with no
            # predecessors, other than a legitimate start/finish milestone?
            if not pred.get('successors') and not pred.get('isMilestone'):
                open_end_warnings.append(
                    f"Scenario creates an activity with no successor: {pred_id} ({pred.get('name') or ''})."
                )
            if not succ.get('predecessors') and not succ.get('isMilestone'):
                open_end_warnings.append(
                    f"Scenario creates an activity with no predecessor: {succ_id} ({succ.get('name') or ''})."
                )

        elif t == 'add_relationship':
            pred_id, succ_id = action.get('predecessorId'), action.get('successorId')
            succ = by_id.get(succ_id)
            pred = by_id.get(pred_id)
            if not succ or not pred:
                warnings.append(f'Relationship {pred_id} -> {succ_id}: activity not found — action skipped.')
                continue
            if _would_create_cycle(by_id, pred_id, succ_id, id_map):
                warnings.append(f'Adding {pred_id} -> {succ_id} would create a circular relationship — action skipped (rejected, not applied).')
                continue
            rel_type = action.get('relType', 'FS')
            lag = float(action.get('lagDays', 0) or 0)
            succ.setdefault('predecessors', []).append({'actId': pred_id, 'relType': rel_type, 'lagDays': lag})
            pred.setdefault('successors', []).append({'actId': succ_id, 'relType': rel_type, 'lagDays': lag})
            applied.append(action)

        elif t == 'inject_delay':
            # Material delivery delay / additional remaining duration —
            # ONE unambiguous mechanism: adds to the activity's own
            # duration, which the existing forward pass then propagates
            # exactly like any other duration change. "Activity start
            # delay" is a genuinely different mechanism (an early-start
            # floor, not a duration change) and is modeled via
            # change_constraint (CS_MSOA) instead of a second code path
            # here — see this action's own validation below and the
            # module docstring.
            aid = action.get('activityId')
            a = by_id.get(aid)
            if not a:
                warnings.append(f'Activity {aid} not found — action skipped.')
                continue
            unit = action.get('unit')
            if unit not in ('CALENDAR_DAYS', 'WORKING_DAYS', 'WORKING_HOURS'):
                warnings.append(f"{aid}: inject_delay requires an explicit unit (CALENDAR_DAYS/WORKING_DAYS/WORKING_HOURS) — action skipped.")
                continue
            try:
                amount = float(action['delayAmount'])
            except (KeyError, TypeError, ValueError):
                warnings.append(f'{aid}: invalid delayAmount — action skipped.')
                continue
            if amount <= 0:
                warnings.append(f'{aid}: delayAmount must be positive — action skipped.')
                continue
            if (a.get('pctComplete') or 0) >= 100:
                warnings.append(f'{aid}: activity is already complete — a delay cannot be injected into completed work.')
                continue
            # WORKING_HOURS is a genuinely different unit (hours, not
            # days) and is converted explicitly, never silently treated
            # as a day count — the 8-hour-per-day assumption already
            # used elsewhere in this codebase (e.g. parsers.py's
            # budgetedHours/8). CALENDAR_DAYS and WORKING_DAYS are both
            # added directly to `dur`/`remainDur` as day counts — whether
            # that shift is later interpreted as calendar or working
            # days depends on whether compute_scenario_cpm is given this
            # activity's calendar (see _shift_by_duration); this engine
            # does not retroactively reinterpret CALENDAR_DAYS input
            # against a calendar at injection time.
            delay_days = amount / 8.0 if unit == 'WORKING_HOURS' else amount
            a['dur'] = (a.get('dur') or 0.0) + delay_days
            a['remainDur'] = (a.get('remainDur') if a.get('remainDur') is not None else a.get('dur') or 0.0) + delay_days
            applied.append(action)

        elif t == 'change_constraint':
            aid = action.get('activityId')
            a = by_id.get(aid)
            if not a:
                warnings.append(f'Activity {aid} not found — action skipped.')
                continue
            if (a.get('pctComplete') or 0) >= 100 or a.get('start'):
                warnings.append(f'{aid}: activity has an actual start or is complete — constraints cannot be changed on real progress.')
                continue
            new_type = action.get('newConstraintType', '')
            new_date = action.get('newConstraintDate')
            if new_type == '':
                a['constraintType'] = ''
                a['constraintDate'] = None
                applied.append(action)
                continue
            if new_type not in _KNOWN_P6_CONSTRAINT_TYPES:
                warnings.append(f"{aid}: unknown constraint type '{new_type}' — action skipped.")
                continue
            if new_type in _DATE_REQUIRING_CONSTRAINT_TYPES and not _parse_date(new_date):
                warnings.append(f'{aid}: constraint type {new_type} requires a valid newConstraintDate — action skipped.')
                continue
            a['constraintType'] = new_type
            a['constraintDate'] = new_date
            if new_type not in SUPPORTED_CONSTRAINT_TYPES:
                warnings.append(
                    f"{aid}: constraint type {new_type} was recorded but is not one of this engine's "
                    f"supported types ({sorted(SUPPORTED_CONSTRAINT_TYPES)}) — it will NOT affect the recalculated CPM."
                )
            applied.append(action)

        elif t in ADVISORY_TYPES:
            advisory.append(action)

        else:
            warnings.append(f"Unknown action type '{t}' — treated as advisory (not applied to schedule logic).")
            advisory.append(action)

    return acts, applied, advisory, warnings + open_end_warnings


def _would_create_cycle(by_id: Dict[str, dict], pred_id: str, succ_id: str, id_map: Optional[Dict[str, Tuple[str, str]]] = None) -> bool:
    """Iterative (never recursive) — safe on large relationship graphs; a
    `seen` set bounds the walk to at most one visit per node regardless of
    network size."""
    if pred_id == succ_id:
        return True
    id_map = id_map or {}
    seen = {succ_id}
    stack = [succ_id]
    while stack:
        cur = stack.pop()
        if cur == pred_id:
            return True
        a = by_id.get(cur)
        if not a:
            continue
        for s in (a.get('successors') or []):
            sid = _resolve_actid(str(s.get('actId') or ''), id_map)
            if sid not in seen:
                seen.add(sid)
                stack.append(sid)
    return False


def _forward_backward_pass(
    group: List[dict], data_date: date,
    calendars: Optional[Dict[str, CalendarDefinition]] = None,
    id_map: Optional[Dict[str, Tuple[str, str]]] = None,
) -> Optional[Dict[str, Any]]:
    """Ported from frontend/cpm.ts's computeProjectCPM — same algorithm, one
    project group. Returns None (rather than a guessed answer) when the
    network contains circular logic, exactly like the frontend does."""
    id_map = id_map or {}
    calendars = calendars or {}
    by_id = {_act_id(a): a for a in group}

    def _cal_for(a):
        return calendars.get(a.get('calendarId'))

    succ_of: Dict[str, list] = {}
    pred_of: Dict[str, list] = {}
    for a in group:
        aid = _act_id(a)
        pred_of[aid] = [
            {**p, 'actId': _resolve_actid(str(p.get('actId') or ''), id_map)}
            for p in (a.get('predecessors') or [])
            if _resolve_actid(str(p.get('actId') or ''), id_map) in by_id
        ]
        succ_of[aid] = [
            {**s, 'actId': _resolve_actid(str(s.get('actId') or ''), id_map)}
            for s in (a.get('successors') or [])
            if _resolve_actid(str(s.get('actId') or ''), id_map) in by_id
        ]

    indeg = {aid: len(pred_of[aid]) for aid in by_id}
    queue = [aid for aid, d in indeg.items() if d == 0]
    order = []
    indeg_copy = dict(indeg)
    while queue:
        nid = queue.pop(0)
        order.append(nid)
        for s in succ_of.get(nid, []):
            sid = s['actId']
            indeg_copy[sid] -= 1
            if indeg_copy[sid] == 0:
                queue.append(sid)

    if len(order) != len(group):
        return None  # circular logic — CPM can't be computed reliably

    constraint_applied: Dict[str, int] = {}
    constraint_unsupported: Dict[str, int] = {}
    secondary_constraints_present = 0

    def _note_constraint(ctype: str, applied: bool) -> None:
        bucket = constraint_applied if applied else constraint_unsupported
        bucket[ctype] = bucket.get(ctype, 0) + 1

    ES: Dict[str, date] = {}
    EF: Dict[str, date] = {}
    calendar_used: Dict[str, bool] = {}
    out_of_sequence: Dict[str, bool] = {}
    for aid in order:
        a = by_id[aid]
        dur = _duration_of(a)
        cal = _cal_for(a)
        started = _parse_date(a.get('start'))

        # P6's secondary constraint (constraint2Type/constraint2Date,
        # parsed by parsers.py but never read anywhere in this engine) is
        # a genuinely different scheduling input from the primary
        # constraint this pass applies — confirmed present on real
        # Project Barn data (one activity carries a secondary CS_MEOB).
        # This engine never evaluates it; counted here so that is
        # disclosed rather than silently invisible, never folded into
        # the primary-constraint applied/unsupported counts above (which
        # are keyed by TYPE and would misleadingly suggest this type WAS
        # handled for this activity).
        if a.get('constraint2Type'):
            secondary_constraints_present += 1

        # What predecessor logic ALONE would compute — used both as the
        # unstarted-activity's real ES and, for an already-started
        # activity, purely as an OUT-OF-SEQUENCE signal (Phase 3B item 1:
        # actual dates are immutable historical facts and must never be
        # shifted by predecessor logic, so this value is NEVER assigned
        # to `es` once `started` is set).
        predecessor_driven_es = data_date
        for p in pred_of[aid]:
            pid = p['actId']
            p_es, p_ef = ES.get(pid), EF.get(pid)
            if p_es is None or p_ef is None:
                continue
            lag = p.get('lagDays') or 0
            rel = p.get('relType', 'FS')
            # Lag is applied as calendar days regardless of calendar
            # availability — see module docstring: P6 lag-calendar
            # semantics are not modeled with claimed fidelity here.
            if rel == 'SS':
                constraint = _add_days(p_es, lag)
            elif rel == 'FF':
                constraint = _add_days(p_ef, lag - dur)
            elif rel == 'SF':
                constraint = _add_days(p_es, lag - dur)
            else:
                constraint = _add_days(p_ef, lag)
            if constraint and constraint > predecessor_driven_es:
                predecessor_driven_es = constraint

        if started:
            # Immutable historical fact — never overridden by predecessor
            # logic, a constraint, or anything else in this pass. This is
            # NOT this engine's choice of P6's Retained-Logic or
            # Progress-Override convention (it implements neither in
            # full); it is the one behavior both conventions agree on:
            # neither ever rewrites a real actual date.
            es = started
            out_of_sequence[aid] = predecessor_driven_es > started
        else:
            es = predecessor_driven_es if predecessor_driven_es >= data_date else data_date
            out_of_sequence[aid] = False
            # Activity constraints (CPM Validation, Phase 3 item 2) — only
            # ever applied to an activity that hasn't actually started
            # yet; an actual start already pins `es` to history, which a
            # constraint must never override. Only the two types this
            # engine can genuinely compute (see SUPPORTED_CONSTRAINT_TYPES)
            # are applied; everything else is counted, never silently
            # ignored.
            ctype = a.get('constraintType') or ''
            if ctype == 'CS_MSOA':
                cdate = _constraint_date(a)
                if cdate and cdate > es:
                    es = cdate
                _note_constraint(ctype, applied=True)
            elif ctype in SUPPORTED_CONSTRAINT_TYPES:
                pass  # CS_MEOB is a backward-pass (late-finish) constraint — applied below
            elif ctype:
                _note_constraint(ctype, applied=False)

        ef, used_cal = _shift_by_duration(es, dur, cal, forward=True)
        ES[aid] = es
        EF[aid] = ef
        calendar_used[aid] = used_cal if cal is not None else False

    project_finish = max(EF.values()) if EF else data_date

    LS: Dict[str, date] = {}
    LF: Dict[str, date] = {}
    for aid in reversed(order):
        a = by_id[aid]
        dur = _duration_of(a)
        cal = _cal_for(a)
        lf = project_finish if not succ_of[aid] else None
        for s in succ_of[aid]:
            sid = s['actId']
            s_ls, s_lf = LS.get(sid), LF.get(sid)
            if s_ls is None or s_lf is None:
                continue
            lag = s.get('lagDays') or 0
            rel = s.get('relType', 'FS')
            if rel == 'SS':
                constraint = _add_days(s_ls, -lag)
            elif rel == 'FF':
                constraint = _add_days(s_lf, -lag)
            elif rel == 'SF':
                constraint = _add_days(s_lf, -lag)
            else:
                constraint = _add_days(s_ls, -lag)
            if constraint and (lf is None or constraint < lf):
                lf = constraint
        if lf is None:
            lf = project_finish
        ctype = a.get('constraintType') or ''
        if ctype == 'CS_MEOB':
            cdate = _constraint_date(a)
            if cdate and cdate < lf:
                lf = cdate
            _note_constraint(ctype, applied=True)
        LF[aid] = lf
        ls, _ = _shift_by_duration(lf, dur, cal, forward=False)
        LS[aid] = ls

    results = {}
    for aid in order:
        a = by_id[aid]
        es, ef, ls, lf = ES[aid], EF[aid], LS[aid], LF[aid]
        total_float = (ls - es).days if (ls and es) else None
        results[aid] = {
            'earlyStart': es.isoformat() if es else None, 'earlyFinish': ef.isoformat() if ef else None,
            'lateStart': ls.isoformat() if ls else None, 'lateFinish': lf.isoformat() if lf else None,
            'totalFloat': total_float, 'isCritical': bool(total_float is not None and total_float <= 0),
            'calendarAvailable': calendar_used.get(aid, False),
            # Phase 3B item 1 — an immutable historical fact, verbatim
            # from the source activity, NEVER derived from es/ef above.
            # `remainingEarlyStart`/`remainingEarlyFinish` are the same
            # P6 terminology for the forward-pass values once an
            # activity has actually started (es/ef ARE already those
            # values; these are an explicit alias so a caller never has
            # to infer "early" vs "remaining early" from context alone).
            'actualStart': a.get('start'), 'actualFinish': a.get('finish'),
            'remainingEarlyStart': es.isoformat() if es else None, 'remainingEarlyFinish': ef.isoformat() if ef else None,
            'outOfSequence': out_of_sequence.get(aid, False),
        }

    incomplete_finishes = [EF[aid] for aid in order if (by_id[aid].get('pctComplete') or 0) < 100]
    forecast_finish = max(incomplete_finishes) if incomplete_finishes else project_finish

    return {
        'perActivity': results, 'forecastFinish': forecast_finish,
        'constraintCoverage': {
            'applied': constraint_applied, 'unsupported': constraint_unsupported,
            'secondaryConstraintsPresent': secondary_constraints_present,
        },
    }


def compute_scenario_cpm(
    activities: List[dict], data_date: date,
    calendars: Optional[Dict[str, CalendarDefinition]] = None,
) -> Dict[str, Any]:
    """Runs the forward/backward pass per project group, returns the overall
    forecast finish plus each activity's recalculated float/critical status.

    Fixed, Phase 3B item 2 — a real, previously-undiscovered defect:
    `_forward_backward_pass` keys its working set by Activity Code
    (`by_id = {_act_id(a): a for a in group}`), so TWO activities sharing
    one duplicated code silently collapse into ONE dict entry. That
    shrinks the topological-sort's own node count below the group's real
    activity count, and the pass's own cycle check (`len(order) !=
    len(group)`) then wrongly concludes the WHOLE group is circular —
    even when the two duplicate-coded activities have no relationships
    at all. Confirmed this way against a real Project Barn version that
    genuinely contains duplicate Activity Codes. Duplicate codes are
    therefore deduplicated (last-wins, the SAME convention every other
    dict-keyed lookup in this codebase already uses for this ambiguity)
    before the pass ever runs, so an identity collision is never
    misreported as a scheduling cycle. The caller is still told exactly
    how many activities were dropped this way via
    `duplicateActivityCodesRemoved` — never silently lost without a
    trace — and `detect_duplicate_activity_codes`/
    `validate_activity_identity_for_scenario` (run separately, against
    the ORIGINAL un-deduplicated list) remain the authoritative source
    for deciding whether a SCENARIO ACTION may safely target an
    ambiguous code at all.

    This dedup only reliably fixes ISOLATED duplicates (no
    relationships, confirmed by test). For NETWORK-AFFECTING duplicates
    — where a relationship was only declared on the half of the pair
    that gets discarded — last-wins dedup can orphan that edge, leaving
    an asymmetric graph whose indegree-based cycle check can STILL
    spuriously report the whole group as "circular" (also confirmed by
    test). This is exactly why callers must still run
    validate_activity_identity_for_scenario and hard-block BEFORE ever
    reaching this function when `blocksCalculation` is true — see
    run_scenario's own gate — rather than relying on this dedup to
    resolve a network-affecting ambiguity."""
    deduped_by_code: Dict[str, dict] = {}
    for a in activities:
        deduped_by_code[_act_id(a)] = a  # last-wins, matching every other module's convention
    duplicate_activity_codes_removed = len(activities) - len(deduped_by_code)
    activities = list(deduped_by_code.values())

    id_map = _id_to_code_name(activities)
    by_project: Dict[str, List[dict]] = {}
    for a in activities:
        by_project.setdefault(a.get('projectId') or '__none__', []).append(a)

    per_activity: Dict[str, dict] = {}
    forecast_finish: Optional[date] = None
    unresolved_groups = 0
    constraint_applied: Dict[str, int] = {}
    constraint_unsupported: Dict[str, int] = {}
    secondary_constraints_present = 0

    for group in by_project.values():
        pass_result = _forward_backward_pass(group, data_date, calendars, id_map)
        if pass_result is None:
            unresolved_groups += 1
            continue
        per_activity.update(pass_result['perActivity'])
        gf = pass_result['forecastFinish']
        if gf and (forecast_finish is None or gf > forecast_finish):
            forecast_finish = gf
        for ctype, n in pass_result['constraintCoverage']['applied'].items():
            constraint_applied[ctype] = constraint_applied.get(ctype, 0) + n
        for ctype, n in pass_result['constraintCoverage']['unsupported'].items():
            constraint_unsupported[ctype] = constraint_unsupported.get(ctype, 0) + n
        secondary_constraints_present += pass_result['constraintCoverage']['secondaryConstraintsPresent']

    activities_with_calendar = sum(1 for r in per_activity.values() if r.get('calendarAvailable'))
    out_of_sequence_count = sum(1 for r in per_activity.values() if r.get('outOfSequence'))

    # Phase 3B revalidation (item 1) — "calendar coverage" collapses three
    # genuinely different things into one number if they aren't kept
    # separate: an activity can be ASSIGNED a calendarId by the source
    # schedule with no decodable definition behind it at all (the exact
    # Project Barn situation before the tokenizer/structural fix); a
    # calendarId can have a successfully decoded DEFINITION (`calendars`
    # dict has an entry) without every assigned activity actually using it;
    # and `activitiesWithCalendar` above is the narrowest of the three —
    # the calendar was actually consulted during this activity's own
    # duration shift. Reporting only the narrowest one, as the Phase 3
    # first increment did, made a decoding bug indistinguishable from
    # activities genuinely having no calendar assigned at all.
    referenced_calendar_ids = {a.get('calendarId') for a in activities if a.get('calendarId')}
    decoded_calendar_ids = {cid for cid in referenced_calendar_ids if cid in (calendars or {})}
    activities_with_calendar_assigned = sum(1 for a in activities if a.get('calendarId'))

    return {
        'perActivity': per_activity,
        'forecastFinish': forecast_finish.isoformat() if forecast_finish else None,
        'unresolvedGroups': unresolved_groups,
        'duplicateActivityCodesRemoved': duplicate_activity_codes_removed,
        'calendarConfidence': {
            # Unchanged keys — actual usage during this CPM calculation.
            'activitiesWithCalendar': activities_with_calendar,
            'totalActivities': len(per_activity),
            'available': activities_with_calendar > 0,
            # New keys — definition vs. assignment vs. usage, kept distinct.
            'activitiesWithCalendarAssigned': activities_with_calendar_assigned,
            'distinctCalendarIdsReferenced': len(referenced_calendar_ids),
            'distinctCalendarIdsWithDecodedDefinition': len(decoded_calendar_ids),
        },
        'constraintCoverage': {
            'applied': constraint_applied, 'unsupported': constraint_unsupported,
            'supportedTypes': sorted(SUPPORTED_CONSTRAINT_TYPES),
            'secondaryConstraintsPresent': secondary_constraints_present,
        },
        'progressHandling': {
            'outOfSequenceCount': out_of_sequence_count,
            'totalActivities': len(per_activity),
            'note': (
                'This engine never overrides an actual start/finish — those are always reported verbatim. '
                'An activity flagged outOfSequence actually started before predecessor logic alone would have '
                'allowed; this engine does NOT implement either of P6\'s Retained-Logic or Progress-Override '
                'conventions for how that affects DOWNSTREAM scheduling — it is disclosed, never silently resolved.'
            ),
        },
    }


def _num(v) -> Optional[float]:
    if v is None or v == '':
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _relationship_integrity(activities: List[dict]) -> Dict[str, Any]:
    """How much of this version's OWN relationship network resolves
    within itself — a predecessor/successor reference to a task_id this
    version has no activity for is a dangling reference, silently
    excluded from the CPM network by _forward_backward_pass (see its own
    docstring) without a warning at that layer; this is where that signal
    is actually surfaced, for the control run's reliability assessment."""
    id_map = _id_to_code_name(activities)
    by_id = {_act_id(a): a for a in activities}
    total = 0
    dangling = 0
    for a in activities:
        for p in (a.get('predecessors') or []):
            total += 1
            if _resolve_actid(str(p.get('actId') or ''), id_map) not in by_id:
                dangling += 1
    return {'totalPredecessorReferences': total, 'danglingCount': dangling}


# Materiality threshold (Phase 3 item 6) for flagging the control run
# itself as unreliable — a project-level completion difference beyond
# this many days between the imported P6 forecast and this engine's own
# recalculation is treated as a sign the two calculation methods
# disagree enough that quantitative scenario recovery claims built on
# top of this control run should be read with explicit caution, not
# blocked outright (an operator may still need to see the number to
# investigate why) — never silently hidden either way.
CONTROL_RUN_MATERIALITY_DAYS = 30


# The three confidence levels every dimension below is classified into
# (Phase 3B item 2's own vocabulary) — never a bare boolean, since
# "reliable/not reliable" collapses real distinctions (e.g. "0% calendar
# coverage" and "3 dangling relationships" are both real limitations but
# not equally severe).
CONFIDENCE_VALIDATED = 'VALIDATED_WITHIN_SUPPORTED_BEHAVIOR'
CONFIDENCE_LIMITED = 'LIMITED_CONFIDENCE_SIMULATION'
CONFIDENCE_UNSUPPORTED = 'UNSUPPORTED_OR_BLOCKED_CALCULATION'
_CONFIDENCE_RANK = {CONFIDENCE_VALIDATED: 0, CONFIDENCE_LIMITED: 1, CONFIDENCE_UNSUPPORTED: 2}


def _reproduction_confidence(exact_matches: int, total: int) -> str:
    """Fraction of activities/milestones whose recalculated date exactly
    matches the imported one. Never a tolerance band that could hide a
    real disagreement — an exact match is the only thing this counts as
    "reproduced". `total == 0` means there was nothing of this kind to
    compare (e.g. a schedule with zero milestones) — vacuously fine,
    never confused with "every comparison failed"; it must never drag
    the overall confidence down just because a category was empty."""
    if total == 0:
        return CONFIDENCE_VALIDATED
    pct = exact_matches / total
    if pct >= 0.95:
        return CONFIDENCE_VALIDATED
    if pct > 0:
        return CONFIDENCE_LIMITED
    return CONFIDENCE_UNSUPPORTED


def _date_difference_statistics(deltas: List[int], total_compared: int, exact_matches: int) -> Dict[str, Any]:
    """Summarizes a list of signed day-count differences (control minus
    imported). `withinOneDay` is a plain calendar-day tolerance band
    (abs(delta) <= 1) — it is NOT a working-day-aware figure; this engine
    has no general working-day "distance" primitive, so this never claims
    more precision than a calendar-day count actually supports."""
    abs_deltas = [abs(d) for d in deltas]
    return {
        'totalCompared': total_compared,
        'exactMatches': exact_matches,
        'withinOneCalendarDay': sum(1 for d in abs_deltas if d <= 1),
        'meanAbsoluteDifferenceDays': statistics.mean(abs_deltas) if abs_deltas else None,
        'medianAbsoluteDifferenceDays': statistics.median(abs_deltas) if abs_deltas else None,
        'maxAbsoluteDifferenceDays': max(abs_deltas) if abs_deltas else None,
    }


def compute_control_run(activities: List[dict], data_date: date, calendars: Optional[Dict[str, CalendarDefinition]] = None) -> Dict[str, Any]:
    """Phase 3B item 2 — the unmodified CPM recalculation ("control
    run"), compared against the imported schedule's OWN stored forward/
    backward-pass dates (earlyStart/earlyFinish/totalFloat — P6's own
    CPM result at import time, NEVER this engine's). This is the
    control baseline every scenario in this version must be compared
    against: run_scenario already compares a scenario's CPM result to
    THIS SAME recalculated control run, not to the imported dates
    directly — so a scenario's own "recovery" figure can never be
    contaminated by a pre-existing disagreement between this engine's
    CPM and the imported one. This function makes that pre-existing
    disagreement visible in its own right, never attributing it to any
    scenario action.

    Reports TEN separate confidence indicators (never one collapsed
    "reliable" flag) — Phase 3B's own explicit requirement, prompted by
    the first increment's control run matching Project Barn's terminal
    milestone exactly (a CS_MSOA-constrained date) while almost every
    OTHER activity disagreed. `completionMatchExplainedByConstraint`
    makes that specific risk checkable rather than relying on prose: a
    matching completion date is never, by itself, presented as evidence
    the whole network reproduces P6 — see its own caveat text below."""
    calc_start_time = time.perf_counter()
    control_cpm = compute_scenario_cpm(activities, data_date, calendars)
    calculation_execution_time_ms = (time.perf_counter() - calc_start_time) * 1000.0
    by_id = {_act_id(a): a for a in activities}

    activity_diffs: List[Dict[str, Any]] = []
    float_diffs: List[float] = []
    start_deltas: List[int] = []
    finish_deltas: List[int] = []
    start_total = start_exact = 0
    finish_total = finish_exact = 0
    float_total = float_exact = 0
    for aid, control in control_cpm['perActivity'].items():
        a = by_id.get(aid)
        if not a:
            continue
        imported_es, imported_ef = _parse_date(a.get('earlyStart')), _parse_date(a.get('earlyFinish'))
        control_es, control_ef = _parse_date(control['earlyStart']), _parse_date(control['earlyFinish'])
        start_delta = (control_es - imported_es).days if (control_es and imported_es) else None
        finish_delta = (control_ef - imported_ef).days if (control_ef and imported_ef) else None
        imported_tf, control_tf = _num(a.get('totalFloat')), control.get('totalFloat')
        float_delta = (control_tf - imported_tf) if (control_tf is not None and imported_tf is not None) else None
        if start_delta is not None:
            start_total += 1
            start_exact += (start_delta == 0)
            start_deltas.append(start_delta)
        if finish_delta is not None:
            finish_total += 1
            finish_exact += (finish_delta == 0)
            finish_deltas.append(finish_delta)
        if float_delta is not None:
            float_total += 1
            float_exact += (float_delta == 0)
            float_diffs.append(float_delta)
        if start_delta or finish_delta or float_delta:
            activity_diffs.append({
                'activityId': aid, 'activityName': a.get('name') or '',
                'importedEarlyStart': a.get('earlyStart'), 'controlEarlyStart': control['earlyStart'], 'startDifferenceDays': start_delta,
                'importedEarlyFinish': a.get('earlyFinish'), 'controlEarlyFinish': control['earlyFinish'], 'finishDifferenceDays': finish_delta,
                'importedTotalFloat': imported_tf, 'controlTotalFloat': control_tf, 'totalFloatDifference': float_delta,
            })

    milestone_diffs = []
    milestone_total = milestone_exact = 0
    for a in activities:
        if not a.get('isMilestone'):
            continue
        aid = _act_id(a)
        control = control_cpm['perActivity'].get(aid)
        if not control:
            continue
        imported_ef, control_ef = _parse_date(a.get('earlyFinish')), _parse_date(control['earlyFinish'])
        diff = (control_ef - imported_ef).days if (control_ef and imported_ef) else None
        if diff is not None:
            milestone_total += 1
            milestone_exact += (diff == 0)
        milestone_diffs.append({
            'activityId': aid, 'activityName': a.get('name') or '',
            'importedFinish': a.get('earlyFinish'), 'controlFinish': control['earlyFinish'], 'differenceDays': diff,
        })

    imported_finishes = [d for d in (_parse_date(a.get('earlyFinish')) for a in activities) if d]
    imported_project_finish = max(imported_finishes) if imported_finishes else None
    control_project_finish = _parse_date(control_cpm['forecastFinish'])
    project_completion_difference_days = (
        (control_project_finish - imported_project_finish).days
        if (control_project_finish and imported_project_finish) else None
    )
    project_completion_matches = project_completion_difference_days == 0

    # Does a SUPPORTED constraint explain the match? Find the imported
    # activity whose earlyFinish equals the project finish (the one
    # driving it) and check whether it carries a constraint this engine
    # actually applies — exactly the real Project Barn scenario that
    # prompted this check.
    driving_activity = next(
        (a for a in activities if _parse_date(a.get('earlyFinish')) == imported_project_finish), None,
    ) if imported_project_finish else None
    completion_match_explained_by_constraint = bool(
        project_completion_matches and driving_activity
        and (driving_activity.get('constraintType') or '') in SUPPORTED_CONSTRAINT_TYPES
    )

    relationship_integrity = _relationship_integrity(activities)
    identity_check = validate_activity_identity_for_scenario(activities, [])

    constraint_applied_count = sum(control_cpm['constraintCoverage']['applied'].values())
    constraint_unsupported_count = sum(control_cpm['constraintCoverage']['unsupported'].values())
    secondary_constraints_present = control_cpm['constraintCoverage']['secondaryConstraintsPresent']
    constraint_total = constraint_applied_count + constraint_unsupported_count

    # Phase 3B item 2 — which calendar (predecessor's, successor's, the
    # project default, or a 24-hour calendar) is supposed to govern a
    # relationship's LAG is a genuine P6 scheduling option this codebase
    # has never captured: the XER importer (parsers.py) never reads the
    # SCHEDOPTIONS table, and no raw source file is retained post-import
    # to inspect later. This engine therefore always applies lag as plain
    # calendar-day arithmetic, uniformly, regardless of either activity's
    # calendar — never guessing a governing convention it has no source
    # evidence for. Counted here (not just documented in prose) so a
    # schedule with zero lagged relationships is never penalized for an
    # ambiguity that, for it, is moot.
    lagged_relationship_count = sum(
        1 for a in activities for p in (a.get('predecessors') or []) if (p.get('lagDays') or 0) != 0
    )

    calendar_conf = control_cpm['calendarConfidence']
    out_of_sequence_count = control_cpm['progressHandling']['outOfSequenceCount']

    confidence_indicators = {
        'activityStartReproduction': {
            'level': _reproduction_confidence(start_exact, start_total),
            'exactMatches': start_exact, 'totalCompared': start_total,
        },
        'activityFinishReproduction': {
            'level': _reproduction_confidence(finish_exact, finish_total),
            'exactMatches': finish_exact, 'totalCompared': finish_total,
        },
        'milestoneReproduction': {
            'level': _reproduction_confidence(milestone_exact, milestone_total),
            'exactMatches': milestone_exact, 'totalCompared': milestone_total,
        },
        'projectCompletionReproduction': {
            'level': (
                CONFIDENCE_VALIDATED if project_completion_matches and not completion_match_explained_by_constraint
                else CONFIDENCE_LIMITED if project_completion_difference_days is not None and abs(project_completion_difference_days) <= CONTROL_RUN_MATERIALITY_DAYS
                else CONFIDENCE_UNSUPPORTED
            ),
            'differenceDays': project_completion_difference_days,
            'explainedByConstraint': completion_match_explained_by_constraint,
            'caveat': (
                'The project completion date matches the imported forecast, but only because the driving activity '
                'carries a constraint this engine applies directly — this is NOT evidence that the rest of the CPM '
                'network reproduces Primavera P6; see activityStartReproduction/activityFinishReproduction below.'
            ) if completion_match_explained_by_constraint else None,
        },
        'totalFloatReproduction': {
            'level': _reproduction_confidence(float_exact, float_total),
            'exactMatches': float_exact, 'totalCompared': float_total,
        },
        'calendarCoverage': {
            'level': (
                CONFIDENCE_VALIDATED if calendar_conf['totalActivities'] and calendar_conf['activitiesWithCalendar'] == calendar_conf['totalActivities']
                else CONFIDENCE_LIMITED if calendar_conf['activitiesWithCalendar'] > 0
                else CONFIDENCE_UNSUPPORTED
            ),
            **calendar_conf,
        },
        'constraintCoverage': {
            'level': (
                CONFIDENCE_UNSUPPORTED if constraint_total > 0 and constraint_applied_count == 0
                else CONFIDENCE_LIMITED if constraint_unsupported_count > 0 or secondary_constraints_present > 0
                else CONFIDENCE_VALIDATED
            ),
            'appliedCount': constraint_applied_count, 'unsupportedCount': constraint_unsupported_count,
            # Phase 3B item 3 — a secondary constraint (P6's
            # constraint2Type/constraint2Date) is a real scheduling input
            # this engine never evaluates at all, not even by counting it
            # in unsupportedCount above (that bucket is keyed by the
            # PRIMARY constraint's own type). Confirmed present on real
            # Project Barn data (1 activity). Disclosed separately so it
            # is never invisible.
            'secondaryConstraintsPresent': secondary_constraints_present,
        },
        'relationshipIntegrity': {
            'level': (
                CONFIDENCE_VALIDATED if relationship_integrity['danglingCount'] == 0
                else CONFIDENCE_LIMITED if relationship_integrity['danglingCount'] < relationship_integrity['totalPredecessorReferences'] * 0.05
                else CONFIDENCE_UNSUPPORTED
            ),
            **relationship_integrity,
        },
        'progressHandling': {
            'level': CONFIDENCE_VALIDATED if out_of_sequence_count == 0 else CONFIDENCE_LIMITED,
            'outOfSequenceCount': out_of_sequence_count,
        },
        'activityIdentityIntegrity': {
            'level': (
                CONFIDENCE_UNSUPPORTED if identity_check['blocksCalculation']
                else CONFIDENCE_LIMITED if identity_check['duplicateActivityCodes']
                else CONFIDENCE_VALIDATED
            ),
            'duplicateCodeCount': len(identity_check['duplicateActivityCodes']),
            'networkAffectedCodes': identity_check['networkAffectedCodes'],
        },
        'relationshipLagCalendarConvention': {
            # Never VALIDATED when lag is actually in play — the governing
            # calendar convention is unknown for every import this system
            # has ever produced (see comment above). A schedule with zero
            # lagged relationships has nothing to be wrong about, so it is
            # vacuously fine rather than penalized for an ambiguity that
            # never actually applies to it.
            'level': CONFIDENCE_VALIDATED if lagged_relationship_count == 0 else CONFIDENCE_LIMITED,
            'laggedRelationshipCount': lagged_relationship_count,
            'note': (
                'Relationship lag is always applied as plain calendar-day arithmetic. This engine does not '
                'determine whether Primavera P6 would have governed this lag using the predecessor calendar, '
                'the successor calendar, the project default calendar, or a 24-hour calendar — that scheduling '
                'option is not captured by this system\'s XER import pipeline and no source file is retained '
                'to inspect it after import. This is disclosed, never silently assumed to match any one convention.'
            ),
        },
    }
    if control_cpm['unresolvedGroups'] > 0:
        confidence_indicators['activityIdentityIntegrity']['level'] = CONFIDENCE_UNSUPPORTED  # circular logic also blocks identity-dependent results

    # Overall confidence is NOT a naive max across every dimension — an
    # absent CAPABILITY (no calendar data, a constraint type this engine
    # doesn't apply) genuinely degrades confidence to "limited", but it
    # does not make the calculation itself unusable the way circular
    # logic or network-affecting identity ambiguity does. Only those two
    # HARD-BLOCKING conditions can push the overall rollup to
    # UNSUPPORTED_OR_BLOCKED_CALCULATION; everything else caps at
    # "limited confidence simulation" even when its OWN narrow label
    # says "unsupported" for that one capability.
    hard_blocked = control_cpm['unresolvedGroups'] > 0 or identity_check['blocksCalculation']
    any_degraded = any(v['level'] != CONFIDENCE_VALIDATED for v in confidence_indicators.values())
    overall_level = CONFIDENCE_UNSUPPORTED if hard_blocked else (CONFIDENCE_LIMITED if any_degraded else CONFIDENCE_VALIDATED)

    reliability_issues = []
    if control_cpm['unresolvedGroups'] > 0:
        reliability_issues.append(f"{control_cpm['unresolvedGroups']} project group(s) contain circular logic and could not be recalculated at all.")
    if relationship_integrity['danglingCount'] > 0:
        reliability_issues.append(f"{relationship_integrity['danglingCount']} relationship reference(s) point to an activity not present in this version.")
    if identity_check['duplicateActivityCodes']:
        reliability_issues.append(f"{len(identity_check['duplicateActivityCodes'])} Activity Code(s) are ambiguous (shared by multiple activities) in this version.")
    if calendar_conf['activitiesWithCalendar'] == 0:
        reliability_issues.append('No activity in this version has a confidently-decoded calendar — every duration shift used plain calendar-day arithmetic, not P6\'s real working-day calendars.')
    if out_of_sequence_count > 0:
        reliability_issues.append(f'{out_of_sequence_count} activity(ies) started out of sequence relative to their predecessors — this engine discloses but does not model either P6 convention for how that affects downstream scheduling.')
    if lagged_relationship_count > 0:
        reliability_issues.append(
            f'{lagged_relationship_count} relationship(s) carry non-zero lag. The lag-governing calendar convention '
            f'(predecessor, successor, project default, or 24-hour) is unknown for this import — lag is applied as '
            f'plain calendar-day arithmetic, never a guessed convention.'
        )
    if secondary_constraints_present > 0:
        reliability_issues.append(
            f'{secondary_constraints_present} activity(ies) carry a secondary P6 constraint (constraint2Type) this '
            f'engine does not evaluate at all — only the primary constraint is considered.'
        )
    if completion_match_explained_by_constraint:
        reliability_issues.append(confidence_indicators['projectCompletionReproduction']['caveat'])
    elif project_completion_difference_days is not None and abs(project_completion_difference_days) > CONTROL_RUN_MATERIALITY_DAYS:
        reliability_issues.append(
            f'The recalculated project finish differs from the imported forecast by {project_completion_difference_days} days — '
            f'beyond this report\'s own {CONTROL_RUN_MATERIALITY_DAYS}-day materiality threshold.'
        )

    return {
        'dataDate': data_date.isoformat(),
        'importedProjectFinish': imported_project_finish.isoformat() if imported_project_finish else None,
        'controlProjectFinish': control_cpm['forecastFinish'],
        'projectCompletionDifferenceDays': project_completion_difference_days,
        'activityDifferences': activity_diffs[:500],
        'activityDifferenceCount': len(activity_diffs),
        'milestoneDifferences': milestone_diffs,
        'totalFloatDifferenceSummary': {
            'count': len(float_diffs),
            'maxAbsoluteDifference': max((abs(d) for d in float_diffs), default=None),
        },
        # Phase 3B revalidation (item 1) — distribution of date differences,
        # not just an exact-match count, so a reviewer can see whether
        # disagreements cluster near zero (e.g. off-by-one calendar
        # boundary effects) or are spread across months.
        'dateDifferenceStatistics': {
            'start': _date_difference_statistics(start_deltas, start_total, start_exact),
            'finish': _date_difference_statistics(finish_deltas, finish_total, finish_exact),
        },
        'calculationExecutionTimeMs': calculation_execution_time_ms,
        'unresolvedGroups': control_cpm['unresolvedGroups'],
        'calendarConfidence': control_cpm['calendarConfidence'],
        'constraintCoverage': control_cpm['constraintCoverage'],
        'relationshipIntegrity': relationship_integrity,
        'progressHandling': control_cpm['progressHandling'],
        'identityAmbiguity': identity_check,
        'confidenceIndicators': confidence_indicators,
        'overallConfidence': overall_level,
        # Kept for backward compatibility with the Phase 3 first-increment
        # UI/tests — now derived from overallConfidence rather than a
        # separately-maintained check, so the two can never disagree.
        'reliable': overall_level != CONFIDENCE_UNSUPPORTED,
        'reliabilityIssues': reliability_issues,
        'suppressDefinitiveRecoveryClaims': overall_level == CONFIDENCE_UNSUPPORTED,
    }


def _milestone_impact(
    baseline_by_id: Dict[str, dict],
    current_activities: List[dict],
    current_cpm: Dict[str, dict],
    scenario_cpm: Dict[str, dict],
) -> List[Dict[str, Any]]:
    """Per-milestone before/after: current forecast vs scenario forecast vs
    Approved Baseline (when supplied). Baseline Variance = vs Approved
    Baseline; This-Scenario Movement = scenario vs current — kept as
    separate fields, never combined, matching the same convention
    update_intelligence.py already uses for update-vs-baseline."""
    out = []
    for a in current_activities:
        if not a.get('isMilestone'):
            continue
        aid = _act_id(a)
        cur = current_cpm.get(aid)
        scn = scenario_cpm.get(aid)
        if not cur or not scn:
            continue
        cur_finish = _parse_date(cur.get('earlyFinish'))
        scn_finish = _parse_date(scn.get('earlyFinish'))
        movement_days = (cur_finish - scn_finish).days if (cur_finish and scn_finish) else None

        baseline_finish = None
        bl = baseline_by_id.get(aid)
        if bl:
            baseline_finish = _parse_date(bl.get('bFinish'))

        current_variance = (cur_finish - baseline_finish).days if (cur_finish and baseline_finish) else None
        scenario_variance = (scn_finish - baseline_finish).days if (scn_finish and baseline_finish) else None
        recovered = None
        recovery_pct = None
        if current_variance is not None and scenario_variance is not None:
            recovered = current_variance - scenario_variance
            if current_variance > 0:
                recovery_pct = round(100.0 * recovered / current_variance, 1)
            # current_variance <= 0 (already at/ahead of baseline): a
            # percentage-late-recovered is not mathematically meaningful —
            # left as None rather than a misleading number.

        out.append({
            'activityId': aid, 'activityName': a.get('name') or '',
            'currentForecastFinish': cur_finish.isoformat() if cur_finish else None,
            'scenarioForecastFinish': scn_finish.isoformat() if scn_finish else None,
            'movementDays': movement_days,
            'baselineFinish': baseline_finish.isoformat() if baseline_finish else None,
            'currentBaselineVarianceDays': current_variance,
            'scenarioBaselineVarianceDays': scenario_variance,
            'varianceRecoveredDays': recovered,
            'recoveryPct': recovery_pct,
        })
    return out


def _side_effects(current_cpm: Dict[str, dict], scenario_cpm: Dict[str, dict], activities_by_id: Dict[str, dict]) -> Dict[str, Any]:
    """Compares scenario per-activity results against the SAME activities'
    current (unmodified) CPM — the only way to know whether a scenario
    change helped, hurt, or had no effect on each individual activity, and
    whether it changed critical/driving membership. Never assumes every
    improvement is uniformly positive — negative side effects are reported
    with equal visibility (item 28)."""
    improved, worsened, unchanged = [], [], []
    newly_critical, left_critical = [], []
    newly_negative_float, recovered_from_negative_float = [], []

    for aid, cur in current_cpm.items():
        scn = scenario_cpm.get(aid)
        if not scn:
            continue
        a = activities_by_id.get(aid, {})
        cur_ef, scn_ef = _parse_date(cur.get('earlyFinish')), _parse_date(scn.get('earlyFinish'))
        movement = (cur_ef - scn_ef).days if (cur_ef and scn_ef) else None
        entry = {
            'activityId': aid, 'activityName': a.get('name') or '',
            'currentFinish': cur_ef.isoformat() if cur_ef else None,
            'scenarioFinish': scn_ef.isoformat() if scn_ef else None,
            'movementDays': movement,
            'currentTotalFloat': cur.get('totalFloat'), 'scenarioTotalFloat': scn.get('totalFloat'),
        }
        if movement is not None:
            if movement > 0:
                improved.append(entry)
            elif movement < 0:
                worsened.append(entry)
            else:
                unchanged.append(entry)

        cur_crit, scn_crit = bool(cur.get('isCritical')), bool(scn.get('isCritical'))
        if scn_crit and not cur_crit:
            newly_critical.append(entry)
        elif cur_crit and not scn_crit:
            left_critical.append(entry)

        cur_tf, scn_tf = cur.get('totalFloat'), scn.get('totalFloat')
        if cur_tf is not None and scn_tf is not None:
            if scn_tf < 0 and cur_tf >= 0:
                newly_negative_float.append(entry)
            elif scn_tf >= 0 and cur_tf < 0:
                recovered_from_negative_float.append(entry)

    return {
        'improved': improved, 'improvedCount': len(improved),
        'worsened': worsened, 'worsenedCount': len(worsened),
        'unchanged': unchanged, 'unchangedCount': len(unchanged),
        'newlyCritical': newly_critical, 'newlyCriticalCount': len(newly_critical),
        'leftCriticalPath': left_critical, 'leftCriticalPathCount': len(left_critical),
        'newlyNegativeFloat': newly_negative_float, 'newlyNegativeFloatCount': len(newly_negative_float),
        'recoveredFromNegativeFloat': recovered_from_negative_float, 'recoveredFromNegativeFloatCount': len(recovered_from_negative_float),
    }


_GANTT_COMPARISON_ROW_CAP = 200


def _gantt_comparison(
    current_cpm: Dict[str, dict], scenario_cpm: Dict[str, dict], activities_by_id: Dict[str, dict],
    affected_activity_ids: List[str], milestone_impact: List[Dict[str, Any]], side_effects: Dict[str, Any],
) -> List[Dict[str, Any]]:
    """Phase 3B item 4 — Before-and-after Gantt data. Deliberately scoped
    to activities that are EITHER directly targeted by the scenario's own
    actions, a milestone already reported in milestoneImpact, or one that
    genuinely changed per `_side_effects` (improved/worsened/newly
    critical/left critical/newly or no-longer negative float) — never the
    full network (thousands of rows on a real schedule, the vast majority
    completely unaffected), and never a fabricated subset: every id here
    traces back to data this function already computed for another
    purpose. Capped at `_GANTT_COMPARISON_ROW_CAP` rows, sorted by the
    largest absolute movement first, so the cap drops the least
    interesting rows, never an arbitrary slice."""
    relevant_ids = set(affected_activity_ids)
    relevant_ids.update(m['activityId'] for m in milestone_impact)
    for bucket_name in ('improved', 'worsened', 'newlyCritical', 'leftCriticalPath', 'newlyNegativeFloat', 'recoveredFromNegativeFloat'):
        relevant_ids.update(e['activityId'] for e in (side_effects.get(bucket_name) or []))

    rows = []
    for aid in relevant_ids:
        cur, scn = current_cpm.get(aid), scenario_cpm.get(aid)
        if not cur or not scn:
            continue
        a = activities_by_id.get(aid, {})
        cur_es, cur_ef = _parse_date(cur.get('earlyStart')), _parse_date(cur.get('earlyFinish'))
        scn_es, scn_ef = _parse_date(scn.get('earlyStart')), _parse_date(scn.get('earlyFinish'))
        movement = (cur_ef - scn_ef).days if (cur_ef and scn_ef) else 0
        rows.append({
            'activityId': aid, 'activityName': a.get('name') or '',
            'isMilestone': bool(a.get('isMilestone')),
            'currentStart': cur_es.isoformat() if cur_es else None, 'currentFinish': cur_ef.isoformat() if cur_ef else None,
            'scenarioStart': scn_es.isoformat() if scn_es else None, 'scenarioFinish': scn_ef.isoformat() if scn_ef else None,
            'currentCritical': bool(cur.get('isCritical')), 'scenarioCritical': bool(scn.get('isCritical')),
            # Phase 3C item 3 — "currentStart" above is already pinned to
            # the real actual start whenever one exists (Phase 3B item 1),
            # but nothing in this row said so explicitly. These verbatim
            # fields (never derived) let a caller distinguish a genuine
            # historical fact from a forward-pass calculation, matching
            # the control-run per-activity result's own actualStart/
            # actualFinish fields.
            'hasActualStart': bool(cur.get('actualStart')), 'hasActualFinish': bool(cur.get('actualFinish')),
            'movementDays': movement,
        })
    rows.sort(key=lambda r: -abs(r['movementDays']))
    return rows[:_GANTT_COMPARISON_ROW_CAP]


def detect_duplicate_activity_codes(activities: List[dict]) -> Dict[str, List[str]]:
    """Phase 3 item 3 — returns {code: [raw internal ids]} for every
    Activity Code shared by 2+ activities in this list. This is the exact
    ambiguity every `{_act_id(a): a for a in activities}` dict-keyed
    lookup throughout this engine (and schedule_logic_intelligence.py)
    silently collapses to "last one wins" — this function only detects
    and reports it; it never resolves it, and never modifies the source
    data (confirmed real in Project Barn's own duplicate_activity_ids)."""
    by_code: Dict[str, List[str]] = {}
    for a in activities:
        code = _act_id(a)
        by_code.setdefault(code, []).append(str(a.get('id') or ''))
    return {code: ids for code, ids in by_code.items() if len(ids) > 1}


def validate_activity_identity_for_scenario(activities: List[dict], actions: List[dict]) -> Dict[str, Any]:
    """Phase 3 item 3 pre-flight check — call BEFORE applying any scenario
    action. Detects duplicate Activity Codes, flags (never silently
    drops) any action that targets an ambiguous code, and determines
    whether the ambiguity reaches into the relationship network itself
    (a duplicated code with at least one predecessor/successor can
    silently misattribute float/dates to the wrong one of the two
    activities in every dict-keyed CPM lookup) — in which case the
    caller must block the calculation entirely rather than return a
    numerically plausible but potentially-misattributed result. An
    isolated duplicate with no relationships is still reported, but
    cannot corrupt anyone else's CPM result, so it does not block."""
    duplicates = detect_duplicate_activity_codes(activities)

    blocked_actions = []
    for action in actions:
        for key in ('activityId', 'predecessorId', 'successorId'):
            aid = action.get(key)
            if aid and aid in duplicates:
                blocked_actions.append({
                    'action': action, 'ambiguousCode': aid, 'candidateInternalIds': duplicates[aid],
                })
                break

    network_affected_codes = sorted(
        code for code in duplicates
        if any((a.get('predecessors') or []) or (a.get('successors') or [])
               for a in activities if _act_id(a) == code)
    )

    return {
        'duplicateActivityCodes': duplicates,
        'blockedActions': blocked_actions,
        'networkAffectedCodes': network_affected_codes,
        'blocksCalculation': bool(network_affected_codes),
    }


def run_scenario(
    current_activities: List[dict],
    actions: List[dict],
    data_date: date,
    current_forecast_finish: Optional[date] = None,
    calendars: Optional[Dict[str, CalendarDefinition]] = None,
    approved_baseline_activities: Optional[List[dict]] = None,
) -> Dict[str, Any]:
    """
    Full scenario calculation: apply actions, recompute CPM, compare against
    the current (unmodified) forecast finish. `current_forecast_finish`
    should come from the already-computed baseline (e.g. the version's own
    forecast_finish) — if not supplied, it's computed here from the
    unmodified activities for a fair before/after comparison.

    When `approved_baseline_activities` is supplied (the project's real
    Approved Baseline version — NOT `current_activities`, which is the
    schedule being modified), the result also includes per-milestone
    Baseline Variance Recovered figures (items 25-27).

    `calendars` ({calendarId: CalendarDefinition}) enables working-day-aware
    date shifting per activity; when omitted or a given activity's calendar
    is unavailable, the pre-existing calendar-day arithmetic is used and
    disclosed via `calendarConfidence`/`calendarAvailable`.

    Identity ambiguity (Phase 3 item 3): validated via
    validate_activity_identity_for_scenario BEFORE anything is applied.
    Any action targeting a duplicated Activity Code is dropped (never
    guessed at) with an explicit warning requiring disambiguation; if the
    ambiguity reaches into the relationship network itself, this function
    returns immediately with `available: False` rather than a CPM result
    that could silently misattribute dates to the wrong activity.
    """
    identity_check = validate_activity_identity_for_scenario(current_activities, actions)
    if identity_check['blocksCalculation']:
        return {
            'available': False,
            'reason': (
                'Unresolved Activity Code ambiguity affects the relationship network — '
                f"codes {identity_check['networkAffectedCodes']} are each shared by multiple activities "
                'with their own predecessors/successors, which would let a dict-keyed CPM lookup silently '
                'misattribute float/dates to the wrong one. Resolve by internal activity id before running this scenario."'
            ),
            'identityAmbiguity': identity_check,
        }

    identity_warnings = []
    blocked_action_signatures = set()
    for b in identity_check['blockedActions']:
        action = b['action']
        identity_warnings.append(
            f"Action on Activity Code '{b['ambiguousCode']}' skipped — this code is shared by "
            f"{len(b['candidateInternalIds'])} different activities in the source version; "
            'explicit disambiguation by internal activity id is required before this action can be applied.'
        )
        blocked_action_signatures.add(id(action))
    actions = [a for a in actions if id(a) not in blocked_action_signatures]

    current_cpm_result = compute_scenario_cpm(current_activities, data_date, calendars)
    if current_forecast_finish is None:
        current_forecast_finish = _parse_date(current_cpm_result['forecastFinish'])

    modified, applied, advisory, warnings = apply_scenario_actions(current_activities, actions)
    warnings = identity_warnings + warnings
    scenario_cpm_result = compute_scenario_cpm(modified, data_date, calendars)
    scenario_finish = _parse_date(scenario_cpm_result['forecastFinish'])

    recovery_days = None
    if current_forecast_finish and scenario_finish:
        recovery_days = (current_forecast_finish - scenario_finish).days

    affected_activity_ids = sorted({
        aid for action in applied
        for aid in (action.get('activityId'), action.get('predecessorId'), action.get('successorId'))
        if aid
    })
    critical_activity_ids = sorted([
        aid for aid, r in scenario_cpm_result['perActivity'].items() if r['isCritical']
    ])

    baseline_by_id = {_act_id(a): a for a in (approved_baseline_activities or [])}
    milestone_impact = _milestone_impact(
        baseline_by_id, modified, current_cpm_result['perActivity'], scenario_cpm_result['perActivity'],
    ) if modified else []

    modified_by_id = {_act_id(a): a for a in modified}
    side_effects = _side_effects(current_cpm_result['perActivity'], scenario_cpm_result['perActivity'], modified_by_id)
    gantt_comparison = _gantt_comparison(
        current_cpm_result['perActivity'], scenario_cpm_result['perActivity'], modified_by_id,
        affected_activity_ids, milestone_impact, side_effects,
    )

    # Project-level baseline recovery — the latest baseline finish among
    # non-milestone activities stands in for "project finish" when no
    # explicit Project Finish milestone is identifiable, mirroring how
    # other engines (e.g. compute_critical_path_movement) treat the
    # driving path's own endpoint.
    project_baseline_finish = None
    if baseline_by_id:
        bl_finishes = [d for d in (_parse_date(a.get('bFinish')) for a in approved_baseline_activities) if d]
        project_baseline_finish = max(bl_finishes) if bl_finishes else None

    project_baseline_recovery = None
    if project_baseline_finish and current_forecast_finish and scenario_finish:
        current_variance = (current_forecast_finish - project_baseline_finish).days
        scenario_variance = (scenario_finish - project_baseline_finish).days
        recovered = current_variance - scenario_variance
        recovery_pct = round(100.0 * recovered / current_variance, 1) if current_variance > 0 else None
        project_baseline_recovery = {
            'baselineFinish': project_baseline_finish.isoformat(),
            'currentBaselineVarianceDays': current_variance,
            'scenarioBaselineVarianceDays': scenario_variance,
            'varianceRecoveredDays': recovered,
            'recoveryPct': recovery_pct,
        }

    return {
        'available': True,
        'currentForecastFinish': current_forecast_finish.isoformat() if current_forecast_finish else None,
        'scenarioForecastFinish': scenario_finish.isoformat() if scenario_finish else None,
        'recoveryDays': recovery_days,
        'appliedActions': applied,
        'advisoryActions': advisory,
        'warnings': warnings,
        'affectedActivityIds': affected_activity_ids,
        'scenarioCriticalPathActivityIds': critical_activity_ids[:200],
        'unresolvedGroups': scenario_cpm_result['unresolvedGroups'],
        'calendarConfidence': scenario_cpm_result['calendarConfidence'],
        'constraintCoverage': scenario_cpm_result['constraintCoverage'],
        'progressHandling': scenario_cpm_result['progressHandling'],
        'milestoneImpact': milestone_impact,
        'sideEffects': side_effects,
        'ganttComparison': gantt_comparison,
        'projectBaselineRecovery': project_baseline_recovery,
        'identityAmbiguity': identity_check,
        'disclaimer': (
            'Scenario results are ScheduleIQ Scenario Calculation planning estimates — '
            'calculated from the schedule\'s relationship network, not the imported P6 '
            'CPM — and must be validated by the project team before modifying the '
            'contractual schedule.'
        ),
    }


def compare_recovery_scenarios(
    scenarios: List[Dict[str, Any]],
    imported_project_finish: Optional[date] = None,
    contractual_completion_date: Optional[date] = None,
    control_run_confidence: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Phase 3 item 10 — a THIN comparison layer over already-persisted
    RecoveryScenario results. `scenarios` is a list of plain dicts, each
    carrying at least {id, name, scheduleUploadId, result} — the view
    layer's responsibility to load from the DB; this function computes
    NOTHING new about any individual scenario and never re-runs a CPM
    pass. It only assembles a side-by-side table from what each
    scenario's own run_scenario() call already produced, plus the two
    figures no single scenario result carries on its own: the imported
    P6 forecast finish (same for every scenario sharing one source
    version) and the contractual completion date (a project-level fact,
    not a scenario-level one).

    Refuses to compare scenarios from different source schedule versions
    or with incompatible calculation settings would produce (Phase 3
    item 10's own explicit warning) — comparing across versions mixes
    two different relationship networks and Data Dates, which is
    meaningless on one chart.

    `control_run_confidence` (Phase 4 item 2 — the narrow Phase 3
    analytical safeguard correction) is the SHARED control run's own
    confidence result (compute_control_run's return, or at minimum its
    `overallConfidence`/`suppressDefinitiveRecoveryClaims` keys) for the
    one version every compared scenario shares. LIMITED_CONFIDENCE_
    SIMULATION is the expected, common case for real data — it does NOT
    suppress `bestScenarioId` (limited-confidence results must remain
    available for exploratory analysis) — but `bestScenarioId` is NEVER
    presented bare: `recommendationCaveat` is always populated, making
    explicit that a positive modeled-recovery figure alone never
    establishes a "recommended" scenario. Only a HARD-BLOCKED control
    run (`suppressDefinitiveRecoveryClaims=True` — circular logic or
    network-affecting identity ambiguity) suppresses `bestScenarioId`
    entirely, via `recommendationsSuppressed`. Omitting this argument
    (e.g. existing callers/tests) keeps the prior behavior — Best is
    still never crowned on a non-positive tie (the Phase 3C fix), and
    `recommendationsSuppressed` is simply always False."""
    if not scenarios:
        return {'available': False, 'reason': 'No scenarios supplied.'}

    source_versions = {s.get('scheduleUploadId') for s in scenarios}
    if len(source_versions) > 1:
        return {
            'available': False,
            'reason': (
                f'Scenarios from different source schedule versions cannot be compared on one chart/table '
                f'({sorted(v for v in source_versions if v)}) — recalculate each scenario against a single shared version first.'
            ),
        }

    rows = []
    for s in scenarios:
        result = s.get('result') or {}
        side_effects = result.get('sideEffects') or {}
        scenario_finish_str = result.get('scenarioForecastFinish')
        scenario_finish = _parse_date(scenario_finish_str)
        remaining_contractual_delay = (
            (scenario_finish - contractual_completion_date).days
            if (scenario_finish and contractual_completion_date) else None
        )
        rows.append({
            'scenarioId': s.get('id'), 'scenarioName': s.get('name'),
            'available': result.get('available', True),
            'importedForecastFinish': imported_project_finish.isoformat() if imported_project_finish else None,
            'controlForecastFinish': result.get('currentForecastFinish'),
            'scenarioForecastFinish': scenario_finish_str,
            'contractualCompletionDate': contractual_completion_date.isoformat() if contractual_completion_date else None,
            'recoveryDaysAgainstControl': result.get('recoveryDays'),
            'remainingContractualDelayDays': remaining_contractual_delay,
            'milestoneImpactCount': len(result.get('milestoneImpact') or []),
            'newlyCriticalCount': side_effects.get('newlyCriticalCount'),
            'leftCriticalPathCount': side_effects.get('leftCriticalPathCount'),
            'worsenedCount': side_effects.get('worsenedCount'),
            'newlyNegativeFloatCount': side_effects.get('newlyNegativeFloatCount'),
            'affectedActivityCount': len(result.get('affectedActivityIds') or []),
            'calendarConfidence': result.get('calendarConfidence'),
            'constraintCoverage': result.get('constraintCoverage'),
            'advisoryActionCount': len(result.get('advisoryActions') or []),
            'unresolvedGroups': result.get('unresolvedGroups'),
        })

    # "Best" = most calendar days recovered against the shared control
    # run, among scenarios that actually produced a usable result — never
    # a scenario whose own identity-ambiguity check blocked calculation.
    #
    # Phase 3C analytical-integrity fix (real-data finding): a scenario
    # whose OWN actions only make things worse (e.g. a material-delay
    # injection, modeled deliberately so its downstream impact is
    # visible) can still tie every other scenario at 0 days of recovery
    # whenever the project's own terminal milestone is anchored by a
    # constraint none of the scenarios touch — confirmed on real Project
    # Barn data. Crowning ANY scenario "best" in that situation, even by
    # a stable tie-break that happens to pick the harmful one first, is
    # a definitive recovery recommendation this engine has no basis to
    # make. `bestScenarioId` is therefore only ever set when the top
    # recovery figure is a GENUINE improvement (> 0) — a three-way tie
    # at 0, or every scenario coming back negative, leaves it None
    # rather than guessing which (if any) is "least bad".
    ranked = sorted(
        (r for r in rows if r['available'] and r['recoveryDaysAgainstControl'] is not None),
        key=lambda r: r['recoveryDaysAgainstControl'], reverse=True,
    )

    # Phase 4 item 2 — only a HARD-BLOCKED control run (never a merely
    # LIMITED one) suppresses bestScenarioId entirely; LIMITED confidence
    # keeps it available for exploratory analysis, per the explicit
    # requirement, but never bare — see recommendationCaveat below.
    recommendations_suppressed = bool(control_run_confidence and control_run_confidence.get('suppressDefinitiveRecoveryClaims'))
    overall_confidence_level = control_run_confidence.get('overallConfidence') if control_run_confidence else None

    best_scenario_id = None
    if not recommendations_suppressed and ranked and ranked[0]['recoveryDaysAgainstControl'] > 0:
        best_scenario_id = ranked[0]['scenarioId']

    if recommendations_suppressed:
        recommendation_caveat = (
            'The shared control run could not be calculated reliably (circular logic or an unresolved '
            'duplicate-Activity-Code identity ambiguity affecting the relationship network) — no scenario '
            'can be presented as a recommendation of any kind, regardless of its modeled recovery figure.'
        )
    elif best_scenario_id:
        recommendation_caveat = (
            f'"Best Scenario" reflects the most modeled recovery among those compared'
            + (f', under {overall_confidence_level} confidence' if overall_confidence_level else '')
            + '. A positive modeled-recovery figure alone never establishes a recommended scenario — review '
            'each scenario\'s own warnings and side effects (including harmful ones) before acting on it.'
        )
    else:
        recommendation_caveat = (
            'No scenario shows a genuine positive recovery against the shared control run — none is presented '
            'as best, and nothing here should be read as a recovery recommendation.'
        )

    return {
        'available': True, 'scenarioCount': len(rows), 'rows': rows, 'bestScenarioId': best_scenario_id,
        'recommendationsSuppressed': recommendations_suppressed,
        'overallControlRunConfidence': overall_confidence_level,
        'recommendationCaveat': recommendation_caveat,
        'disclaimer': (
            'Every figure above is read directly from each scenario\'s own already-computed ScheduleIQ '
            'Scenario Calculation result — comparing them does not recalculate anything.'
        ),
    }
