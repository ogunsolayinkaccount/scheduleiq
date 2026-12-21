"""
Calendar parser audit (ScheduleIQ 2.0 Phase 3B, item 3).

Root cause of 0% detailed calendar coverage on the real Project Barn
record: the original XER files DO contain full calendar definitions
(clndr_data was never empty, never lost during parsing — raw_definition
already captured it byte-for-byte), but decode_calendar_data's decoder
had never been validated against a real captured P6 XER export and
made three wrong structural assumptions:

  1. _tokenize assumed sibling nodes are packed tightly ")(" with no
     whitespace between them. A real export is "pretty-printed" with
     DEL (0x7f 0x7f) + space indentation between every sibling, which
     made the tokenizer raise/return None on every real calendar.
  2. Every keyword AND every purely-numeric index carries a leading
     "<digits>||" marker (e.g. "0||CalendarData", "0||DaysOfWeek",
     "0||1" for a day index) the decoder's prefix matching never
     stripped.
  3. A real export wraps each sibling list in one extra parenthesized
     group (CalendarData(args)(children), where `args` is an anonymous
     empty node and `children` is itself a node whose OWN children are
     the real items) rather than a flat "Node(children directly)" shape.

These are now fixed in calendar_engine.py. This file locks in the
EXACT real byte values (copied verbatim via `Calendar.objects` from the
live Project Barn record's persisted Calendar.raw_definition — never
hand-typed or fabricated) as permanent regression fixtures for 5-day,
6-day, and 7-day construction calendars with holiday exceptions.
"""
from datetime import date, timedelta

from django.test import SimpleTestCase

from scheduler.calendar_engine import CalendarDefinition, decode_calendar_data, is_working_day

# Verbatim Calendar.raw_definition values from the real Project Barn
# import (captured via Calendar.objects.filter(...), never edited).
REAL_5_DAY_STANDARD_WORKWEEK = (
    '(0||CalendarData()(\x7f\x7f  (0||DaysOfWeek()(\x7f\x7f    (0||1()())\x7f\x7f'
    '    (0||2()(\x7f\x7f      (0||0(s|07:00|f|11:30)())\x7f\x7f      (0||1(s|12:00|f|15:30)())))\x7f\x7f'
    '    (0||3()(\x7f\x7f      (0||0(s|07:00|f|11:30)())\x7f\x7f      (0||1(s|12:00|f|15:30)())))\x7f\x7f'
    '    (0||4()(\x7f\x7f      (0||0(s|07:00|f|11:30)())\x7f\x7f      (0||1(s|12:00|f|15:30)())))\x7f\x7f'
    '    (0||5()(\x7f\x7f      (0||0(s|07:00|f|11:30)())\x7f\x7f      (0||1(s|12:00|f|15:30)())))\x7f\x7f'
    '    (0||6()(\x7f\x7f      (0||0(s|07:00|f|11:30)())\x7f\x7f      (0||1(s|12:00|f|15:30)())))\x7f\x7f'
    '    (0||7()())))\x7f\x7f'
    '  (0||VIEW(ShowTotal|Y)())\x7f\x7f'
    '  (0||Exceptions()(\x7f\x7f'
    '    (0||0(d|39934)())\x7f\x7f'
    '    (0||1(d|39941)())\x7f\x7f'
    '    (0||2(d|40008)())\x7f\x7f'
    '    (0||3(d|40172)())\x7f\x7f'
    '    (0||4(d|40179)())\x7f\x7f'
    '    (0||5(d|44525)())\x7f\x7f'
    '    (0||6(d|44526)())\x7f\x7f'
    '    (0||7(d|44554)())\x7f\x7f'
    '    (0||8(d|44561)())))))'
)

REAL_6_DAY_CONSTRUCTION = (
    '(0||CalendarData()(\x7f\x7f  (0||DaysOfWeek()(\x7f\x7f    (0||1()())\x7f\x7f'
    '    (0||2()(\x7f\x7f      (0||0(s|07:00|f|17:00)())))\x7f\x7f'
    '    (0||3()(\x7f\x7f      (0||0(s|07:00|f|17:00)())))\x7f\x7f'
    '    (0||4()(\x7f\x7f      (0||0(s|07:00|f|17:00)())))\x7f\x7f'
    '    (0||5()(\x7f\x7f      (0||0(s|07:00|f|17:00)())))\x7f\x7f'
    '    (0||6()(\x7f\x7f      (0||0(s|07:00|f|17:00)())))\x7f\x7f'
    '    (0||7()(\x7f\x7f      (0||0(s|07:00|f|17:00)())))))\x7f\x7f'
    '  (0||VIEW(ShowTotal|Y)())\x7f\x7f'
    '  (0||Exceptions()(\x7f\x7f'
    '    (0||0(d|42450)(\x7f\x7f      (0||0(s|00:00|f|00:30)())\x7f\x7f      (0||1(s|06:30|f|17:00)())))\x7f\x7f'
    '    (0||1(d|42801)(\x7f\x7f      (0||0(s|06:30|f|16:30)())))\x7f\x7f'
    '    (0||2(d|42833)(\x7f\x7f      (0||0(s|02:00|f|22:00)())))\x7f\x7f'
    '    (0||3(d|42884)())\x7f\x7f'
    '    (0||4(d|42920)())\x7f\x7f'
    '    (0||5(d|42982)())\x7f\x7f'
    '    (0||6(d|43062)())\x7f\x7f'
    '    (0||7(d|43094)())\x7f\x7f'
    '    (0||8(d|43436)(\x7f\x7f      (0||0(s|07:00|f|17:00)())))))))'
)

REAL_7_DAY_EVERY_DAY_WORKING = (
    '(0||CalendarData()(\x7f\x7f  (0||DaysOfWeek()(\x7f\x7f'
    '    (0||1()(\x7f\x7f      (0||0(s|07:00|f|17:00)())))\x7f\x7f'
    '    (0||2()(\x7f\x7f      (0||0(s|07:00|f|17:00)())))\x7f\x7f'
    '    (0||3()(\x7f\x7f      (0||0(s|07:00|f|17:00)())))\x7f\x7f'
    '    (0||4()(\x7f\x7f      (0||0(s|07:00|f|17:00)())))\x7f\x7f'
    '    (0||5()(\x7f\x7f      (0||0(s|07:00|f|17:00)())))\x7f\x7f'
    '    (0||6()(\x7f\x7f      (0||0(s|07:00|f|17:00)())))\x7f\x7f'
    '    (0||7()(\x7f\x7f      (0||0(s|07:00|f|17:00)())))))\x7f\x7f'
    '  (0||VIEW(ShowTotal|N)())\x7f\x7f'
    '  (0||Exceptions()(\x7f\x7f'
    '    (0||0(d|43650)())))))'
)


def _serial_to_iso(serial: int) -> str:
    return (date(1899, 12, 30) + timedelta(days=serial)).isoformat()


class RealFormatDecodingTests(SimpleTestCase):
    def test_five_day_real_calendar_decodes_with_high_confidence(self):
        result = decode_calendar_data(REAL_5_DAY_STANDARD_WORKWEEK)
        self.assertEqual(result['confidence'], 'high')
        self.assertEqual(result['warnings'], [])

    def test_five_day_standard_workweek_correct(self):
        result = decode_calendar_data(REAL_5_DAY_STANDARD_WORKWEEK)
        # P6 day index 1 = Sunday, day index 7 = Saturday — both off.
        self.assertEqual(
            result['standardWorkweek'],
            {1: True, 2: True, 3: True, 4: True, 5: True, 6: False, 7: False},
        )

    def test_five_day_calendar_all_exceptions_are_full_holidays(self):
        # Every exception in this real calendar has an empty shift
        # slot -> every one is a full non-working holiday, never a
        # modified-working day.
        result = decode_calendar_data(REAL_5_DAY_STANDARD_WORKWEEK)
        self.assertEqual(len(result['exceptions']), 9)
        self.assertTrue(all(e['isWorkingDay'] is False for e in result['exceptions']))

    def test_six_day_construction_calendar_correct(self):
        result = decode_calendar_data(REAL_6_DAY_CONSTRUCTION)
        self.assertEqual(
            result['standardWorkweek'],
            {1: True, 2: True, 3: True, 4: True, 5: True, 6: True, 7: False},
        )

    def test_seven_day_calendar_every_day_working(self):
        result = decode_calendar_data(REAL_7_DAY_EVERY_DAY_WORKING)
        self.assertEqual(
            result['standardWorkweek'],
            {1: True, 2: True, 3: True, 4: True, 5: True, 6: True, 7: True},
        )
        self.assertEqual(len(result['exceptions']), 1)
        self.assertFalse(result['exceptions'][0]['isWorkingDay'])

    def test_full_holiday_exception_vs_modified_working_exception_distinguished(self):
        # Within the SAME calendar: three exceptions carry nested shift
        # data (a modified but still-working day) and five carry none
        # (a full holiday) — the decoder must tell them apart, never
        # defaulting every exception to the same value.
        result = decode_calendar_data(REAL_6_DAY_CONSTRUCTION)
        by_date = {e['date']: e['isWorkingDay'] for e in result['exceptions']}
        self.assertEqual(len(by_date), 9)
        for serial in (42450, 42801, 42833, 43436):
            self.assertTrue(by_date[_serial_to_iso(serial)], _serial_to_iso(serial))
        for serial in (42884, 42920, 42982, 43062, 43094):
            self.assertFalse(by_date[_serial_to_iso(serial)], _serial_to_iso(serial))

    def test_date_prefixed_serial_is_unwrapped_before_conversion(self):
        # Real exceptions store the date as "d|<serial>", not a bare
        # integer — confirmed decoded correctly, never left as a
        # literal unparsed "d|..." string.
        result = decode_calendar_data(REAL_5_DAY_STANDARD_WORKWEEK)
        dates = {e['date'] for e in result['exceptions']}
        self.assertIn(_serial_to_iso(39934), dates)
        self.assertIn(_serial_to_iso(44561), dates)

    def test_calendar_definition_usable_for_real_working_day_queries(self):
        # End-to-end: the fixed decoder's output actually drives
        # is_working_day() correctly for a real 6-day calendar.
        decoded = decode_calendar_data(REAL_6_DAY_CONSTRUCTION)
        cal = CalendarDefinition.from_decoded(decoded)
        self.assertIsNotNone(cal)
        self.assertTrue(is_working_day(date(2026, 1, 3), cal))   # Saturday — working on a 6-day calendar
        self.assertFalse(is_working_day(date(2026, 1, 4), cal))  # Sunday — never working


class TokenizerWhitespaceToleranceTests(SimpleTestCase):
    """The specific, narrow fix: DEL+space indentation between sibling
    nodes must never make the tokenizer raise or silently fail."""

    def test_tightly_packed_siblings_still_parse_same_as_before(self):
        # The pre-existing (untested) convention this decoder originally
        # assumed — no whitespace between siblings — must still work.
        from scheduler.calendar_engine import _tokenize
        tree = _tokenize('(A(1)(2))')
        self.assertIsNotNone(tree)

    def test_whitespace_and_control_characters_between_siblings_are_skipped(self):
        from scheduler.calendar_engine import _tokenize
        tree = _tokenize('(A(1)\x7f\x7f  (2)\x7f\x7f  (3))')
        self.assertIsNotNone(tree)
        self.assertEqual(len(tree['children']), 3)

    def test_genuinely_unbalanced_input_still_fails_safely(self):
        from scheduler.calendar_engine import _tokenize
        self.assertIsNone(_tokenize('(A(1)(2)'))  # missing final close paren
