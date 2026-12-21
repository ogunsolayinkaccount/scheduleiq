"""
P6 Calendar Intelligence — ScheduleIQ Phase D

═══════════════════════════════════════════════════════════════════════════
STEP 1 — CURRENT DATA FLOW (documented before anything below was changed)
═══════════════════════════════════════════════════════════════════════════
scheduler/parsers.py's `extract_xer_reference_data()` reads the XER CALENDAR
table into `Calendar` model rows. Before this module existed, it captured
ONLY the directly-tabulated columns:
    clndr_id, clndr_name, clndr_type, default_flag,
    day_hr_cnt, week_hr_cnt, month_hr_cnt, year_hr_cnt
and stored the `clndr_data` column verbatim in `raw_definition` WITHOUT
decoding it — `has_detailed_definition` was hardcoded False. Every activity
in `xer_to_activities()` already carries `calendarId` (clndr_id) and, since
the gap-fill phase, `calendarName` — but nothing in ScheduleIQ has ever used
the calendar to compute a working day. All "variance" figures throughout
the app (schedule_comparison.py, narrative_engine.py, status_engine.py,
utils.py) are calendar-DAY deltas.

═══════════════════════════════════════════════════════════════════════════
STEP 2 — WHAT THIS MODULE DECODES, AND WHY THE LINE IS DRAWN WHERE IT IS
═══════════════════════════════════════════════════════════════════════════
P6's `clndr_data` is a proprietary nested-parenthesis format. Its outer
grammar (a paren-delimited tree of `Keyword(args)(children)` nodes) is
mechanically parseable and this module does parse it generically — that
part carries no risk of misinterpretation because it doesn't depend on
knowing every field's meaning, only balanced-paren structure.

Within that tree, this module trusts exactly two structural conventions
that are consistently documented across P6 XER implementations:
  1. A `Day(<n>)(...)` node exists per ISO weekday (1=Monday..7=Sunday in
     ScheduleIQ's normalized output; P6 itself uses 1=Sunday..7=Saturday,
     converted here). An EMPTY child list means that weekday has no working
     shifts at all — i.e. it is a non-working day. A NON-empty child list
     means it has at least one working shift.
  2. An `Excp(<serial_date>)(...)` node exists per calendar exception
     (holiday or modified workday), keyed by a serial day-count date
     (the same epoch, 1899-12-30, used by Lotus/Excel serial dates — P6
     inherited this convention). An empty child list means the exception
     day is wholly non-working (a holiday); non-empty means a modified
     (but still at least partially working) day.

What this module deliberately does NOT attempt: decoding the exact
shift START/end clock times embedded inside a working Day/Excp block, or
per-weekday hour variation. Working-day hour totals use the calendar's
own `hours_per_day` field (already reliably captured) uniformly across
working days. This is a real simplification (a calendar with different
hours on, say, Friday vs. Monday would not be captured precisely), but it
never produces a WRONG working/non-working classification — only a
possible imprecision in hour totals, which this codebase does not currently
report at the sub-day level anywhere.

Confidence is reported explicitly on every decode result via `confidence`:
  'high'    — DaysOfWeek and Exceptions blocks both parsed cleanly.
  'partial' — DaysOfWeek parsed; Exceptions missing/unparseable (or vice
              versa) — is_working_day() still works, exception-only
              questions return None.
  'none'    — clndr_data was empty, absent, or did not match the expected
              structural markers at all. No result here should be treated
              as calendar-aware; the standard `has_detailed_definition`
              flag on the Calendar model stays False.

IMPORTANT CAVEAT: this decoder has not been validated against a real
captured P6 XER export in this environment (no sample was available to
test against byte-for-byte). It is built from the structural conventions
documented and cross-implemented across the P6 XER ecosystem, defensively
coded to degrade to 'none'/'partial' confidence rather than raise or
silently misparse on anything unexpected. Treat 'high'-confidence results
as provisional until validated against a real exported calendar, and never
present a 'none'-confidence result as a working-day fact — the calendar
service below enforces this by returning None rather than guessing.
"""

from __future__ import annotations

import functools
import re
from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Tuple

P6_SERIAL_EPOCH = date(1899, 12, 30)
_SERIAL_SANITY_MIN = date(1980, 1, 1)
_SERIAL_SANITY_MAX = date(2100, 1, 1)


def _p6_serial_to_date(serial: Any) -> Optional[date]:
    try:
        n = int(str(serial).strip())
    except (TypeError, ValueError):
        return None
    try:
        d = P6_SERIAL_EPOCH + timedelta(days=n)
    except OverflowError:
        return None
    if d < _SERIAL_SANITY_MIN or d > _SERIAL_SANITY_MAX:
        return None
    return d


# ── Generic balanced-parenthesis tokenizer ─────────────────────────────────
# Turns "(A(1,2)(B()(C)))" into nested Python lists/strings. This part has no
# semantic knowledge of P6's grammar — it just recovers the tree structure,
# which is unambiguous regardless of what each node means.

def _tokenize(raw: str) -> Optional[list]:
    """Returns a nested-list parse of the OUTERMOST paren group, or None on
    unbalanced/empty input. Does not raise."""
    if not raw or '(' not in raw:
        return None
    pos = 0
    length = len(raw)

    def parse_node(p: int) -> Tuple[Any, int]:
        # Expects raw[p] == '('
        p += 1
        header_start = p
        while p < length and raw[p] not in '()':
            p += 1
        header = raw[header_start:p]
        children: list = []
        # Confirmed against a real captured P6 XER export (Project Barn,
        # Phase 3B calendar parser audit): clndr_data is "pretty-printed"
        # with DEL (0x7f) + space indentation BETWEEN sibling nodes, not
        # tightly packed ")(" — e.g. "(...)\x7f\x7f  (...)" . Skipping any
        # non-paren character here (never raising on it) is what makes
        # this real structure parse at all; before this fix the loop
        # below exited the instant it saw that whitespace instead of a
        # '(', then found neither '(' nor ')' and raised, which is
        # exactly why decode_calendar_data silently reported 'none'
        # confidence against every real calendar in that project.
        def _skip_junk(pos: int) -> int:
            while pos < length and raw[pos] not in '()':
                pos += 1
            return pos
        p = _skip_junk(p)
        while p < length and raw[p] == '(':
            child, p = parse_node(p)
            children.append(child)
            p = _skip_junk(p)
        if p < length and raw[p] == ')':
            p += 1
        else:
            raise ValueError('unbalanced parentheses')
        return {'header': header, 'children': children}, p

    try:
        if raw[pos] != '(':
            # Skip leading whitespace/garbage up to the first '('
            idx = raw.find('(')
            if idx == -1:
                return None
            pos = idx
        node, _end = parse_node(pos)
        return node
    except (ValueError, IndexError):
        return None


# Confirmed against a real captured P6 XER export (Project Barn): every
# keyword AND every purely-numeric index in clndr_data carries a leading
# "<digits>||" marker ScheduleIQ had never seen before this audit —
# "0||CalendarData", "0||DaysOfWeek", "0||1" (a day index), etc. Stripped
# before any header comparison, never compared against raw.
_NUMERIC_PREFIX_RE = re.compile(r'^\d*\|\|')


def _clean_header(header: Optional[str]) -> str:
    return _NUMERIC_PREFIX_RE.sub('', header or '').strip()


def _is_wrapped_pair(children: List[dict]) -> bool:
    """The actual signal that distinguishes the WRAPPED convention
    (confirmed real, Project Barn) from the FLAT one (never confirmed
    against a real export, but this decoder's original design assumed
    it) — NOT merely "exactly 2 children", which both conventions can
    produce coincidentally (e.g. CalendarData's own two top-level
    blocks DaysOfWeek+Exceptions is "2 children" under the flat
    convention too). The real tell: WRAPPED's first child is always an
    ANONYMOUS args-placeholder with an EMPTY (cleaned) header, because
    the useful information lives either in the node's OWN header (a
    day index) or isn't needed at all — a FLAT convention's first
    child is always something with a real header (a keyword like
    "DaysOfWeek", or an actual argument digit like "2"), never empty."""
    return (
        len(children) == 2
        and isinstance(children[0], dict) and not _clean_header(children[0].get('header', ''))
        and isinstance(children[1], dict)
    )


def _real_children(node: Optional[dict]) -> List[dict]:
    """The effective child list of a node, aware of BOTH conventions
    this codebase has now actually seen in real P6 exports:
      - WRAPPED (confirmed real, Project Barn): "Node(args)(children)"
        tokenizes as exactly 2 children per _is_wrapped_pair's own
        signal — children[1] is itself a node whose OWN children are
        the real items (an artifact of clndr_data always
        parenthesizing a sibling list as one extra group). This function
        returns children[1]'s children in that case.
      - FLAT (never confirmed against a real export, but this decoder's
        original design assumed it, so still supported as a fallback):
        a node's children ARE the real items directly.
    Deliberately a fallback, not a guess: if the wrapped interpretation
    doesn't apply, the flat one is tried before giving up — this
    decoder would rather try both known conventions than report 'none'
    on a real file that happens to use the untested one."""
    if not node:
        return []
    children = node.get('children', [])
    if _is_wrapped_pair(children):
        return children[1].get('children', [])
    return children


def _primary_arg(node: Optional[dict]) -> Optional[str]:
    """The single "argument" slot of a node — e.g. an Excp entry's date
    is stored here as "d|<serial>", never in the node's own header (the
    day/sequence index is in the header instead; see module docstring)."""
    if not node:
        return None
    children = node.get('children', [])
    if not children:
        return None
    return _clean_header(children[0].get('header', ''))


def _find_named_child(node: Optional[dict], name: str) -> Optional[dict]:
    for child in _real_children(node):
        if isinstance(child, dict) and _clean_header(child.get('header', '')) == name:
            return child
    return None


def _has_nested_content(node: Optional[dict]) -> bool:
    """True when a Day/Excp node carries actual shift data — the ONLY
    reliable working/non-working signal, confirmed against real
    Day AND Excp entries (which, unlike _is_wrapped_pair's structural-
    lookup use case, do NOT need a "child[0] is empty" gate: a Day
    node's child[0] is empty, but an Excp node's child[0] holds the
    actual date — "d|<serial>" — so gating on it would wrongly treat
    every Excp entry as the untested flat convention. Confirmed by
    test this simpler rule is correct for all four real/synthetic
    combinations (Day/Excp, working/non-working) on its own):
      - Exactly 2 children, second one a dict: check WHETHER THAT
        SECOND CHILD has any children of its own — present under
        BOTH conventions when there's real shift data (a wrapper
        with nested shifts under the real convention; the literal
        "Shift(1)" node, itself with a nested "(1)", under the
        untested flat one).
      - Otherwise (exactly 1 child — just the day/date argument,
        no shift child at all): never working, under either
        convention.
    """
    if not node:
        return False
    children = node.get('children', [])
    if len(children) == 2 and isinstance(children[1], dict):
        return bool(children[1].get('children'))
    return len(children) > 1


# P6 numbers weekdays 1=Sunday..7=Saturday internally; ScheduleIQ (and Python's
# date.isoweekday()) uses 1=Monday..7=Sunday. This maps P6's Day(n) index to
# ISO weekday.
_P6_DAY_TO_ISO = {1: 7, 2: 1, 3: 2, 4: 3, 5: 4, 6: 5, 7: 6}


def decode_calendar_data(raw: Optional[str]) -> Dict[str, Any]:
    """
    Best-effort structural decode of a P6 clndr_data blob.

    Returns:
      {
        'confidence': 'high' | 'partial' | 'none',
        'standardWorkweek': {1: bool, ..., 7: bool} | None,   # ISO weekday -> is a working day
        'exceptions': [{'date': iso_str, 'isWorkingDay': bool}],
        'warnings': [str],
      }
    Never raises. 'none' confidence with empty structures is the honest
    result for anything that doesn't match the expected markers.
    """
    warnings: List[str] = []
    if not raw or not raw.strip():
        return {'confidence': 'none', 'standardWorkweek': None, 'exceptions': [], 'warnings': []}

    tree = _tokenize(raw)
    if tree is None:
        return {
            'confidence': 'none', 'standardWorkweek': None, 'exceptions': [],
            'warnings': ['clndr_data did not parse as a balanced-parenthesis structure.'],
        }

    # Confirmed real (Project Barn): the tokenized ROOT node already IS
    # "CalendarData" itself (header "0||CalendarData") — no extra lookup
    # needed. Kept as a fallback for a hypothetical export that nests it
    # one level deeper, which has never actually been observed.
    calendar_data_node = tree if _clean_header(tree.get('header', '')) == 'CalendarData' else (_find_named_child(tree, 'CalendarData') or tree)
    days_node = _find_named_child(calendar_data_node, 'DaysOfWeek')
    exceptions_node = _find_named_child(calendar_data_node, 'Exceptions')

    standard_workweek: Optional[Dict[int, bool]] = None
    if days_node:
        standard_workweek = {}
        for dn in _real_children(days_node):
            header_clean = _clean_header(dn.get('header', ''))
            if header_clean.isdigit():
                # Confirmed real format: the day-of-week index IS the
                # child's own header — there is no separate "Day" keyword
                # per entry (unlike the untested flat convention below).
                day_arg = header_clean
            elif header_clean == 'Day':
                # Untested flat convention this decoder originally assumed:
                # "Day(<n>)(shifts...)" — the digit is a primary argument.
                day_arg = _primary_arg(dn)
            else:
                continue
            if day_arg is None or not day_arg.isdigit():
                continue
            p6_day = int(day_arg)
            iso_day = _P6_DAY_TO_ISO.get(p6_day)
            if iso_day is None:
                continue
            # A Day node always has the same 2-slot shape whether or not
            # it has shift data (see _real_children's own docstring) —
            # "has nested content" is the only reliable working/non-
            # working signal, never a raw child COUNT.
            standard_workweek[iso_day] = _has_nested_content(dn)
        if len(standard_workweek) < 7:
            warnings.append(
                f'Only {len(standard_workweek)} of 7 weekdays were found in DaysOfWeek — '
                'standard workweek may be incomplete.'
            )
    else:
        warnings.append('No DaysOfWeek block found in clndr_data.')

    exceptions: List[Dict[str, Any]] = []
    if exceptions_node:
        unparsed = 0
        for en in _real_children(exceptions_node):
            header_clean = _clean_header(en.get('header', ''))
            if not (header_clean.isdigit() or header_clean == 'Excp'):
                continue
            arg = _primary_arg(en)
            if arg is None:
                unparsed += 1
                continue
            # Confirmed real format: the exception date is stored as
            # "d|<serial>", not a bare serial number — stripped here,
            # never silently assumed to already be a plain integer.
            date_str = arg[2:] if arg.startswith('d|') else arg
            d = _p6_serial_to_date(date_str)
            if d is None:
                unparsed += 1
                continue
            exceptions.append({
                'date': d.isoformat(),
                'isWorkingDay': _has_nested_content(en),
            })
        if unparsed:
            warnings.append(f'{unparsed} exception entr{"y" if unparsed == 1 else "ies"} could not be decoded.')
    else:
        warnings.append('No Exceptions block found in clndr_data.')

    if standard_workweek and exceptions_node is not None:
        confidence = 'high'
    elif standard_workweek or exceptions:
        confidence = 'partial'
    else:
        confidence = 'none'

    return {
        'confidence': confidence,
        'standardWorkweek': standard_workweek,
        'exceptions': exceptions,
        'warnings': warnings,
    }


@functools.lru_cache(maxsize=2048)
def _cached_decode_calendar_data(raw_definition: str) -> Dict[str, Any]:
    """Process-local memoization of decode_calendar_data, keyed on the
    raw text itself — used by CalendarDefinition.from_effective() for
    calendar rows imported before the decoder fix (has_detailed_
    definition=False). Safe because raw_definition is immutable once a
    Calendar row is persisted; two different rows with identical raw
    bytes correctly share one cache entry."""
    return decode_calendar_data(raw_definition)


# ── Calendar service ─────────────────────────────────────────────────────
# Operates on the *decoded* structure above. Every function returns None
# (never a guessed Mon-Fri fallback) when the calendar isn't confidently
# decoded — callers must display "unavailable", never silently substitute
# a simple weekday assumption, per the explicit product requirement.

class CalendarDefinition:
    """A decoded, queryable calendar. Construct via from_calendar_row()."""

    def __init__(self, standard_workweek: Dict[int, bool], exceptions: List[Dict[str, Any]]):
        self.standard_workweek = standard_workweek
        self.exceptions: Dict[date, bool] = {}
        for e in exceptions:
            try:
                d = date.fromisoformat(e['date'])
            except (KeyError, ValueError):
                continue
            self.exceptions[d] = bool(e.get('isWorkingDay'))

    @classmethod
    def from_decoded(cls, decoded: Dict[str, Any]) -> Optional['CalendarDefinition']:
        if decoded.get('confidence') not in ('high', 'partial') or not decoded.get('standardWorkweek'):
            return None
        return cls(decoded['standardWorkweek'], decoded.get('exceptions') or [])

    @classmethod
    def from_stored(
        cls,
        standard_workweek: Optional[Dict[Any, bool]],
        exceptions: Optional[List[dict]],
        has_detailed_definition: bool,
    ) -> Optional['CalendarDefinition']:
        """Builds a CalendarDefinition from a persisted Calendar model row's
        fields. A JSONField round-trip turns the standard_workweek dict's int
        keys into strings, so they're normalized back here."""
        if not has_detailed_definition or not standard_workweek:
            return None
        try:
            normalized = {int(k): bool(v) for k, v in standard_workweek.items()}
        except (TypeError, ValueError):
            return None
        return cls(normalized, exceptions or [])

    @classmethod
    def from_effective(
        cls,
        has_detailed_definition: bool,
        standard_workweek: Optional[Dict[Any, bool]],
        exceptions: Optional[List[dict]],
        raw_definition: Optional[str],
    ) -> Optional['CalendarDefinition']:
        """Historical calendar compatibility layer (ScheduleIQ 2.0 Phase
        3C). Prefers the already-stored, already-decoded fields — the
        fast path every import taken AFTER decode_calendar_data's
        tokenizer/structural fix already uses (has_detailed_definition
        is set correctly at import time now). Only when those are
        unavailable (has_detailed_definition=False — every calendar
        imported BEFORE that fix) does this fall back to decoding
        raw_definition on the fly, through a process-local cache keyed
        on the raw text itself (immutable once imported — the same row
        is never re-saved with different raw_definition content, so
        there is no cache-staleness risk) so repeated requests for the
        same calendar never re-run the parser.

        This NEVER writes to the Calendar row — it is a read-time
        compatibility layer only, never a backfill. `from_stored` keeps
        its own original behavior unchanged and remains directly usable
        wherever only the persisted fields matter (e.g. distinguishing
        stored metadata from this function's effective coverage)."""
        stored = cls.from_stored(standard_workweek, exceptions, has_detailed_definition)
        if stored is not None:
            return stored
        if not raw_definition:
            return None
        decoded = _cached_decode_calendar_data(raw_definition)
        return cls.from_decoded(decoded)

    def is_working_day(self, d: date) -> bool:
        if d in self.exceptions:
            return self.exceptions[d]
        return bool(self.standard_workweek.get(d.isoweekday(), False))


def is_working_day(d: date, calendar: Optional[CalendarDefinition]) -> Optional[bool]:
    """Returns None (not False) when no confidently-decoded calendar is available."""
    if calendar is None:
        return None
    return calendar.is_working_day(d)


def next_working_day(d: date, calendar: Optional[CalendarDefinition]) -> Optional[date]:
    if calendar is None:
        return None
    cur = d + timedelta(days=1)
    for _ in range(3660):  # ~10 years safety bound
        if calendar.is_working_day(cur):
            return cur
        cur += timedelta(days=1)
    return None


def previous_working_day(d: date, calendar: Optional[CalendarDefinition]) -> Optional[date]:
    if calendar is None:
        return None
    cur = d - timedelta(days=1)
    for _ in range(3660):
        if calendar.is_working_day(cur):
            return cur
        cur -= timedelta(days=1)
    return None


def add_working_days(d: date, n: int, calendar: Optional[CalendarDefinition]) -> Optional[date]:
    """Adds n working days (n may be negative) to d. Returns None if the
    calendar isn't available. n == 0 returns d unchanged (even if d itself
    is a non-working day — callers wanting "the next working day on/after d"
    should combine with next_working_day())."""
    if calendar is None:
        return None
    if n == 0:
        return d
    cur = d
    step = 1 if n > 0 else -1
    remaining = abs(n)
    guard = 0
    while remaining > 0:
        cur += timedelta(days=step)
        guard += 1
        if guard > 36600:  # ~100 years safety bound
            return None
        if calendar.is_working_day(cur):
            remaining -= 1
    return cur


def working_days_between(start: date, finish: date, calendar: Optional[CalendarDefinition]) -> Optional[int]:
    """Count of working days strictly between start and finish (exclusive of
    start, inclusive of finish, matching how a duration/slip is normally
    counted) — sign-aware: negative when finish < start. Returns None
    without a decoded calendar."""
    if calendar is None:
        return None
    if start == finish:
        return 0
    forward = finish > start
    lo, hi = (start, finish) if forward else (finish, start)
    count = 0
    cur = lo + timedelta(days=1)
    while cur <= hi:
        if calendar.is_working_day(cur):
            count += 1
        cur += timedelta(days=1)
    return count if forward else -count
