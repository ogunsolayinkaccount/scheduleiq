"""
CPM Analytical Validation — ScheduleIQ 2.0 Phase 3, item 2.

Deterministic fixtures proving exactly what recovery_engine.py's forward/
backward-pass CPM does and does NOT reproduce, before it is trusted as
the foundation of the Recovery Scenario Simulator. This is validation
against known-correct CPM arithmetic, NOT against an actual Primavera P6
recalculation — see each test's own assertion for the specific, narrow
claim it proves. recovery_engine.py's own module docstring carries the
same disclaimer.
"""
from datetime import date

from django.test import SimpleTestCase

from scheduler.calendar_engine import CalendarDefinition
from scheduler.recovery_engine import (
    apply_scenario_actions, compute_scenario_cpm, run_scenario, _milestone_impact,
    detect_duplicate_activity_codes, validate_activity_identity_for_scenario,
    compute_control_run, compare_recovery_scenarios,
    CONFIDENCE_VALIDATED, CONFIDENCE_LIMITED, CONFIDENCE_UNSUPPORTED,
)
from .fixtures import make_activity

DD = date(2026, 1, 1)
FIVE_DAY = CalendarDefinition({1: True, 2: True, 3: True, 4: True, 5: True, 6: False, 7: False}, [])
SIX_DAY = CalendarDefinition({1: True, 2: True, 3: True, 4: True, 5: True, 6: True, 7: False}, [])
SEVEN_DAY = CalendarDefinition({1: True, 2: True, 3: True, 4: True, 5: True, 6: True, 7: True}, [])


class DuplicateActivityCodeCpmCorruptionTests(SimpleTestCase):
    """Phase 3B item 2 — a real, previously-undiscovered defect: two
    activities sharing one duplicated code used to collapse into one
    dict entry inside the topological sort, which made the WHOLE project
    group wrongly look circular (`len(order) != len(group)`) even with
    zero relationships. compute_scenario_cpm now deduplicates (last-
    wins) before the pass runs, so this never happens — fixed at the
    root, not worked around per-caller."""

    def test_isolated_duplicate_codes_no_longer_corrupt_the_whole_group_into_unresolved(self):
        dup_a = make_activity('DUP1', dur=5.0)
        dup_a['id'] = 'raw1'
        dup_b = make_activity('DUP1', dur=5.0)
        dup_b['id'] = 'raw2'
        unrelated = make_activity('A1', dur=3.0)
        result = compute_scenario_cpm([dup_a, dup_b, unrelated], DD)
        self.assertEqual(result['unresolvedGroups'], 0)
        self.assertIn('A1', result['perActivity'])
        self.assertEqual(result['duplicateActivityCodesRemoved'], 1)

    def test_network_affecting_duplicates_can_still_spuriously_fail_the_pass_after_dedup(self):
        # Deliberately documents a REMAINING limitation, not a fix: when
        # a relationship is only declared on the DISCARDED half of a
        # duplicate pair, last-wins deduplication can orphan that edge
        # (the survivor has no matching successor, while the OTHER
        # endpoint still claims a predecessor), producing an asymmetric
        # graph whose indegree-based cycle check then spuriously reports
        # "circular" even though nothing is actually circular. This is
        # exactly why run_scenario/validate_activity_identity_for_
        # scenario hard-block NETWORK-AFFECTING duplicates BEFORE ever
        # calling compute_scenario_cpm, rather than trusting dedup to
        # resolve them — calling compute_scenario_cpm directly (bypassing
        # that guard, as this test does) can still misreport the group
        # as unresolved.
        dup_a = make_activity('DUP1', dur=5.0, successors=[{'actId': 'A2', 'relType': 'FS', 'lagDays': 0}])
        dup_a['id'] = 'raw1'
        dup_b = make_activity('DUP1', dur=5.0)
        dup_b['id'] = 'raw2'
        a2 = make_activity('A2', dur=3.0, predecessors=[{'actId': 'DUP1', 'relType': 'FS', 'lagDays': 0}])
        result = compute_scenario_cpm([dup_a, dup_b, a2], DD)
        self.assertEqual(result['unresolvedGroups'], 1)
        self.assertEqual(result['perActivity'], {})


class RelationshipTypeTests(SimpleTestCase):
    """FS/SS/FF/SF — each proven in isolation with hand-computed dates."""

    def test_finish_to_start_no_lag(self):
        a1 = make_activity('A1', dur=5.0, successors=[{'actId': 'A2', 'relType': 'FS', 'lagDays': 0}])
        a2 = make_activity('A2', dur=3.0, predecessors=[{'actId': 'A1', 'relType': 'FS', 'lagDays': 0}])
        result = compute_scenario_cpm([a1, a2], DD)
        self.assertEqual(result['perActivity']['A1']['earlyFinish'], '2026-01-06')
        self.assertEqual(result['perActivity']['A2']['earlyStart'], '2026-01-06')
        self.assertEqual(result['perActivity']['A2']['earlyFinish'], '2026-01-09')

    def test_start_to_start_no_lag(self):
        a1 = make_activity('A1', dur=5.0, successors=[{'actId': 'A2', 'relType': 'SS', 'lagDays': 0}])
        a2 = make_activity('A2', dur=3.0, predecessors=[{'actId': 'A1', 'relType': 'SS', 'lagDays': 0}])
        result = compute_scenario_cpm([a1, a2], DD)
        self.assertEqual(result['perActivity']['A2']['earlyStart'], result['perActivity']['A1']['earlyStart'])

    def test_finish_to_finish_no_lag(self):
        a1 = make_activity('A1', dur=5.0, successors=[{'actId': 'A2', 'relType': 'FF', 'lagDays': 0}])
        a2 = make_activity('A2', dur=3.0, predecessors=[{'actId': 'A1', 'relType': 'FF', 'lagDays': 0}])
        result = compute_scenario_cpm([a1, a2], DD)
        self.assertEqual(result['perActivity']['A2']['earlyFinish'], result['perActivity']['A1']['earlyFinish'])

    def test_start_to_finish_no_lag(self):
        # SF: successor's finish can't precede predecessor's start + lag.
        a1 = make_activity('A1', dur=5.0, successors=[{'actId': 'A2', 'relType': 'SF', 'lagDays': 0}])
        a2 = make_activity('A2', dur=10.0, predecessors=[{'actId': 'A1', 'relType': 'SF', 'lagDays': 0}])
        result = compute_scenario_cpm([a1, a2], DD)
        a1_es = date.fromisoformat(result['perActivity']['A1']['earlyStart'])
        a2_ef = date.fromisoformat(result['perActivity']['A2']['earlyFinish'])
        self.assertGreaterEqual(a2_ef, a1_es)


class LagTests(SimpleTestCase):
    def test_positive_lag_delays_successor(self):
        a1 = make_activity('A1', dur=5.0, successors=[{'actId': 'A2', 'relType': 'FS', 'lagDays': 3}])
        a2 = make_activity('A2', dur=3.0, predecessors=[{'actId': 'A1', 'relType': 'FS', 'lagDays': 3}])
        result = compute_scenario_cpm([a1, a2], DD)
        self.assertEqual(result['perActivity']['A2']['earlyStart'], '2026-01-09')  # 2026-01-06 + 3

    def test_negative_lag_overlaps_successor(self):
        a1 = make_activity('A1', dur=5.0, successors=[{'actId': 'A2', 'relType': 'FS', 'lagDays': -2}])
        a2 = make_activity('A2', dur=3.0, predecessors=[{'actId': 'A1', 'relType': 'FS', 'lagDays': -2}])
        result = compute_scenario_cpm([a1, a2], DD)
        self.assertEqual(result['perActivity']['A2']['earlyStart'], '2026-01-04')  # 2026-01-06 - 2

    def test_lag_applied_as_calendar_days_even_with_a_calendar_assigned(self):
        # Documented limitation (module docstring): the LAG portion of a
        # relationship shift is NEVER calendar-aware, regardless of
        # calendar availability — only each activity's own DURATION
        # shift is. Proven by isolating the gap between predecessor
        # finish and successor start (= the lag) under two calendars
        # that disagree about which days are working days; if lag were
        # calendar-shifted, that gap would differ between them.
        a1 = make_activity('A1', dur=5.0, calendarId='C1', successors=[{'actId': 'A2', 'relType': 'FS', 'lagDays': 3}])
        a2 = make_activity('A2', dur=3.0, calendarId='C1', predecessors=[{'actId': 'A1', 'relType': 'FS', 'lagDays': 3}])
        five_day = compute_scenario_cpm([a1, a2], DD, calendars={'C1': FIVE_DAY})
        six_day = compute_scenario_cpm([a1, a2], DD, calendars={'C1': SIX_DAY})

        def _lag_gap(result):
            a1_ef = date.fromisoformat(result['perActivity']['A1']['earlyFinish'])
            a2_es = date.fromisoformat(result['perActivity']['A2']['earlyStart'])
            return (a2_es - a1_ef).days

        self.assertEqual(_lag_gap(five_day), 3)
        self.assertEqual(_lag_gap(six_day), 3)
        # A1's own finish DOES legitimately differ between the two
        # calendars (duration shifting is calendar-aware) — confirming
        # the two cases are genuinely different, not a no-op comparison.
        self.assertNotEqual(five_day['perActivity']['A1']['earlyFinish'], six_day['perActivity']['A1']['earlyFinish'])


class RelationshipLagAllTypesTests(SimpleTestCase):
    """Phase 3B item 2 — SS/FF/SF with non-zero lag, hand-computed, not
    just FS (already covered by LagTests). Negative-lag cases push A1's
    own dates well past the Data Date (via an actual `start`) so the
    lag's effect is visible rather than clipped by the Data Date floor —
    a deliberate test design choice, not a change in engine behavior."""

    def test_start_to_start_positive_lag(self):
        a1 = make_activity('A1', dur=5.0, successors=[{'actId': 'A2', 'relType': 'SS', 'lagDays': 3}])
        a2 = make_activity('A2', dur=3.0, predecessors=[{'actId': 'A1', 'relType': 'SS', 'lagDays': 3}])
        result = compute_scenario_cpm([a1, a2], DD)
        self.assertEqual(result['perActivity']['A2']['earlyStart'], '2026-01-04')  # A1 ES (01-01) + 3

    def test_finish_to_finish_positive_lag(self):
        a1 = make_activity('A1', dur=5.0, successors=[{'actId': 'A2', 'relType': 'FF', 'lagDays': 4}])
        a2 = make_activity('A2', dur=3.0, predecessors=[{'actId': 'A1', 'relType': 'FF', 'lagDays': 4}])
        result = compute_scenario_cpm([a1, a2], DD)
        self.assertEqual(result['perActivity']['A2']['earlyFinish'], '2026-01-10')  # A1 EF (01-06) + 4

    def test_start_to_finish_positive_lag(self):
        a1 = make_activity('A1', dur=5.0, successors=[{'actId': 'A2', 'relType': 'SF', 'lagDays': 10}])
        a2 = make_activity('A2', dur=3.0, predecessors=[{'actId': 'A1', 'relType': 'SF', 'lagDays': 10}])
        result = compute_scenario_cpm([a1, a2], DD)
        self.assertEqual(result['perActivity']['A2']['earlyFinish'], '2026-01-11')  # A1 ES (01-01) + 10

    def test_start_to_start_negative_lag(self):
        a1 = make_activity('A1', dur=5.0, start='2026-02-01', successors=[{'actId': 'A2', 'relType': 'SS', 'lagDays': -2}])
        a2 = make_activity('A2', dur=3.0, predecessors=[{'actId': 'A1', 'relType': 'SS', 'lagDays': -2}])
        result = compute_scenario_cpm([a1, a2], DD)
        self.assertEqual(result['perActivity']['A1']['earlyStart'], '2026-02-01')  # actual start, pinned
        self.assertEqual(result['perActivity']['A2']['earlyStart'], '2026-01-30')  # A1 ES (02-01) - 2

    def test_finish_to_finish_negative_lag(self):
        a1 = make_activity('A1', dur=5.0, start='2026-02-01', successors=[{'actId': 'A2', 'relType': 'FF', 'lagDays': -2}])
        a2 = make_activity('A2', dur=3.0, predecessors=[{'actId': 'A1', 'relType': 'FF', 'lagDays': -2}])
        result = compute_scenario_cpm([a1, a2], DD)
        self.assertEqual(result['perActivity']['A1']['earlyFinish'], '2026-02-06')
        self.assertEqual(result['perActivity']['A2']['earlyFinish'], '2026-02-04')  # A1 EF (02-06) - 2

    def test_start_to_finish_negative_lag(self):
        a1 = make_activity('A1', dur=5.0, start='2026-02-01', successors=[{'actId': 'A2', 'relType': 'SF', 'lagDays': -2}])
        a2 = make_activity('A2', dur=3.0, predecessors=[{'actId': 'A1', 'relType': 'SF', 'lagDays': -2}])
        result = compute_scenario_cpm([a1, a2], DD)
        self.assertEqual(result['perActivity']['A2']['earlyFinish'], '2026-01-30')  # A1 ES (02-01) - 2

    def test_finish_to_finish_lag_also_unaffected_by_calendar_choice(self):
        # Generalizes the existing FS-only proof (LagTests) to a second
        # relationship type. For FF, the lag formula constrains A2's
        # earlySTART (constraint = pred EF + lag - succDuration), never
        # its finish directly — A2's own earlyFinish then undergoes ITS
        # OWN calendar-aware duration shift, which legitimately differs
        # between calendars (just like A1's does). So the invariant to
        # check is the A1-finish-to-A2-start gap, not a finish-to-finish
        # gap, which would (correctly) differ once a calendar is involved.
        a1 = make_activity('A1', dur=5.0, calendarId='C1', successors=[{'actId': 'A2', 'relType': 'FF', 'lagDays': 4}])
        a2 = make_activity('A2', dur=3.0, calendarId='C1', predecessors=[{'actId': 'A1', 'relType': 'FF', 'lagDays': 4}])
        five_day = compute_scenario_cpm([a1, a2], DD, calendars={'C1': FIVE_DAY})
        six_day = compute_scenario_cpm([a1, a2], DD, calendars={'C1': SIX_DAY})

        def _constraint_gap(result):
            a1_ef = date.fromisoformat(result['perActivity']['A1']['earlyFinish'])
            a2_es = date.fromisoformat(result['perActivity']['A2']['earlyStart'])
            return (a2_es - a1_ef).days

        self.assertEqual(_constraint_gap(five_day), 1)  # lag(4) - A2 duration(3)
        self.assertEqual(_constraint_gap(six_day), 1)
        self.assertNotEqual(five_day['perActivity']['A1']['earlyFinish'], six_day['perActivity']['A1']['earlyFinish'])


class CalendarTests(SimpleTestCase):
    def test_seven_day_calendar_treats_every_day_as_working(self):
        a = make_activity('A1', dur=6.0, calendarId='C1')
        result = compute_scenario_cpm([a], DD, calendars={'C1': SEVEN_DAY})
        self.assertTrue(result['perActivity']['A1']['calendarAvailable'])
        # 6 working days on a 7-day calendar from 2026-01-01 is just +6
        # calendar days — no weekend to skip, unlike FIVE_DAY/SIX_DAY.
        self.assertEqual(result['perActivity']['A1']['earlyFinish'], '2026-01-07')

    def test_holiday_exception_does_not_change_the_lag_gap_between_activities(self):
        # The duration shift is calendar-aware (a holiday pushes A1's own
        # finish later); the LAG portion between A1 and A2 must still be
        # exactly the declared lag, regardless of that holiday.
        cal_with_holiday = CalendarDefinition(
            {1: True, 2: True, 3: True, 4: True, 5: True, 6: False, 7: False},
            [{'date': '2026-01-02', 'isWorkingDay': False}],
        )
        a1 = make_activity('A1', dur=3.0, calendarId='C1', successors=[{'actId': 'A2', 'relType': 'FS', 'lagDays': 2}])
        a2 = make_activity('A2', dur=2.0, calendarId='C1', predecessors=[{'actId': 'A1', 'relType': 'FS', 'lagDays': 2}])
        result = compute_scenario_cpm([a1, a2], DD, calendars={'C1': cal_with_holiday})
        a1_ef = date.fromisoformat(result['perActivity']['A1']['earlyFinish'])
        a2_es = date.fromisoformat(result['perActivity']['A2']['earlyStart'])
        self.assertEqual((a2_es - a1_ef).days, 2)

    def test_multiple_different_calendars_on_the_same_network(self):
        a1 = make_activity('A1', dur=6.0, calendarId='FIVE', successors=[{'actId': 'A2', 'relType': 'FS', 'lagDays': 0}])
        a2 = make_activity('A2', dur=6.0, calendarId='SIX', predecessors=[{'actId': 'A1', 'relType': 'FS', 'lagDays': 0}])
        result = compute_scenario_cpm([a1, a2], DD, calendars={'FIVE': FIVE_DAY, 'SIX': SIX_DAY})
        self.assertTrue(result['perActivity']['A1']['calendarAvailable'])
        self.assertTrue(result['perActivity']['A2']['calendarAvailable'])
        # 6 working days on a 5-day calendar from Thu 2026-01-01 spans a
        # weekend; on a 6-day calendar it does not — the two activities'
        # durations must resolve to DIFFERENT calendar-day spans.
        a1_span = (date.fromisoformat(result['perActivity']['A1']['earlyFinish']) - DD).days
        a2_start = date.fromisoformat(result['perActivity']['A2']['earlyStart'])
        a2_span = (date.fromisoformat(result['perActivity']['A2']['earlyFinish']) - a2_start).days
        self.assertNotEqual(a1_span, a2_span)

    def test_nonworking_day_exception_shifts_finish(self):
        cal_with_holiday = CalendarDefinition({1: True, 2: True, 3: True, 4: True, 5: True, 6: False, 7: False}, [{'date': '2026-01-02', 'isWorkingDay': False}])
        a = make_activity('A1', dur=3.0, calendarId='C1', b_start='2026-01-01')
        result_holiday = compute_scenario_cpm([a], DD, calendars={'C1': cal_with_holiday})
        result_plain = compute_scenario_cpm([a], DD, calendars={'C1': FIVE_DAY})
        self.assertNotEqual(result_holiday['perActivity']['A1']['earlyFinish'], result_plain['perActivity']['A1']['earlyFinish'])

    def test_no_calendar_falls_back_to_calendar_day_arithmetic_and_discloses_it(self):
        a = make_activity('A1', dur=5.0, calendarId='UNKNOWN')
        result = compute_scenario_cpm([a], DD, calendars={})
        self.assertFalse(result['perActivity']['A1']['calendarAvailable'])
        self.assertEqual(result['perActivity']['A1']['earlyFinish'], '2026-01-06')


class DataDateAndActualDateTests(SimpleTestCase):
    def test_unstarted_activity_never_starts_before_data_date(self):
        a = make_activity('A1', dur=5.0)
        result = compute_scenario_cpm([a], date(2026, 3, 1))
        self.assertEqual(result['perActivity']['A1']['earlyStart'], '2026-03-01')

    def test_actual_start_preserved_never_pulled_later_or_earlier(self):
        a = make_activity('A1', dur=5.0, start='2025-12-01', pct_complete=40.0)
        result = compute_scenario_cpm([a], DD)
        self.assertEqual(result['perActivity']['A1']['earlyStart'], '2025-12-01')

    def test_completed_activity_contributes_zero_remaining_duration(self):
        a = make_activity('A1', dur=5.0, start='2025-12-01', finish='2025-12-06', pct_complete=100.0)
        result = compute_scenario_cpm([a], DD)
        self.assertEqual(result['perActivity']['A1']['earlyStart'], result['perActivity']['A1']['earlyFinish'])

    def test_in_progress_activity_uses_remaining_duration_not_original(self):
        a = make_activity('A1', dur=10.0, start='2025-12-01', pct_complete=50.0, remainDur=4.0)
        result = compute_scenario_cpm([a], DD)
        es = date.fromisoformat(result['perActivity']['A1']['earlyStart'])
        ef = date.fromisoformat(result['perActivity']['A1']['earlyFinish'])
        self.assertEqual((ef - es).days, 4)

    def test_out_of_sequence_actual_start_is_preserved_and_flagged(self):
        # CORRECTED BEHAVIOR (Phase 3B item 1 — the first increment's
        # engine instead let predecessor logic override the actual
        # start; that was reviewed and rejected as unacceptable, since
        # actual dates are immutable historical facts). An activity that
        # genuinely started before its predecessor's own computed finish
        # keeps its real actual start as `earlyStart` AND `actualStart`
        # — never overridden — and is flagged `outOfSequence: True`
        # rather than silently resolved either way (this engine
        # implements neither P6's Retained-Logic nor Progress-Override
        # convention for how that affects DOWNSTREAM scheduling).
        pred = make_activity('A1', dur=5.0, successors=[{'actId': 'A2', 'relType': 'FS', 'lagDays': 0}])
        succ = make_activity('A2', dur=3.0, start='2025-12-15', pct_complete=20.0, remainDur=2.4,
                              predecessors=[{'actId': 'A1', 'relType': 'FS', 'lagDays': 0}])
        result = compute_scenario_cpm([pred, succ], DD)
        self.assertEqual(result['perActivity']['A1']['earlyFinish'], '2026-01-06')
        self.assertEqual(result['perActivity']['A2']['earlyStart'], '2025-12-15')
        self.assertEqual(result['perActivity']['A2']['actualStart'], '2025-12-15')
        self.assertTrue(result['perActivity']['A2']['outOfSequence'])
        self.assertEqual(result['progressHandling']['outOfSequenceCount'], 1)

    def test_in_sequence_activity_is_never_flagged_out_of_sequence(self):
        pred = make_activity('A1', dur=5.0, successors=[{'actId': 'A2', 'relType': 'FS', 'lagDays': 0}])
        succ = make_activity('A2', dur=3.0, start='2026-01-06', pct_complete=20.0, remainDur=2.4,
                              predecessors=[{'actId': 'A1', 'relType': 'FS', 'lagDays': 0}])
        result = compute_scenario_cpm([pred, succ], DD)
        self.assertFalse(result['perActivity']['A2']['outOfSequence'])
        self.assertEqual(result['progressHandling']['outOfSequenceCount'], 0)

    def test_actual_start_and_finish_reported_verbatim_independent_of_early_dates(self):
        a = make_activity('A1', dur=10.0, start='2025-12-01', finish='2025-12-11', pct_complete=100.0)
        result = compute_scenario_cpm([a], DD)
        row = result['perActivity']['A1']
        self.assertEqual(row['actualStart'], '2025-12-01')
        self.assertEqual(row['actualFinish'], '2025-12-11')
        self.assertEqual(row['remainingEarlyStart'], row['earlyStart'])
        self.assertEqual(row['remainingEarlyFinish'], row['earlyFinish'])

    def test_unstarted_activity_has_no_actual_dates_and_is_never_out_of_sequence(self):
        a = make_activity('A1', dur=5.0)
        result = compute_scenario_cpm([a], DD)
        row = result['perActivity']['A1']
        self.assertIsNone(row['actualStart'])
        self.assertIsNone(row['actualFinish'])
        self.assertFalse(row['outOfSequence'])

    def test_constraint_never_applied_to_an_already_started_activity_even_when_out_of_sequence(self):
        pred = make_activity('A1', dur=5.0, successors=[{'actId': 'A2', 'relType': 'FS', 'lagDays': 0}])
        succ = make_activity('A2', dur=3.0, start='2025-12-15', pct_complete=20.0, remainDur=2.4,
                              constraintType='CS_MSOA', constraintDate='2026-05-01',
                              predecessors=[{'actId': 'A1', 'relType': 'FS', 'lagDays': 0}])
        result = compute_scenario_cpm([pred, succ], DD)
        self.assertEqual(result['perActivity']['A2']['earlyStart'], '2025-12-15')


class ConstraintTests(SimpleTestCase):
    def test_start_on_or_after_floors_early_start(self):
        a = make_activity('A1', dur=5.0, constraintType='CS_MSOA', constraintDate='2026-02-01')
        result = compute_scenario_cpm([a], DD)
        self.assertEqual(result['perActivity']['A1']['earlyStart'], '2026-02-01')
        self.assertEqual(result['constraintCoverage']['applied'].get('CS_MSOA'), 1)

    def test_start_on_or_after_never_overrides_an_actual_start(self):
        a = make_activity('A1', dur=5.0, start='2025-12-01', pct_complete=10.0,
                           constraintType='CS_MSOA', constraintDate='2026-02-01')
        result = compute_scenario_cpm([a], DD)
        self.assertEqual(result['perActivity']['A1']['earlyStart'], '2025-12-01')

    def test_finish_on_or_before_ceils_late_finish(self):
        a1 = make_activity('A1', dur=5.0, constraintType='CS_MEOB', constraintDate='2026-01-03')
        result = compute_scenario_cpm([a1], DD)
        self.assertEqual(result['perActivity']['A1']['lateFinish'], '2026-01-03')
        self.assertEqual(result['constraintCoverage']['applied'].get('CS_MEOB'), 1)

    def test_unsupported_constraint_type_counted_never_applied(self):
        a = make_activity('A1', dur=5.0, constraintType='CS_ALAP', constraintDate='2026-02-01')
        result = compute_scenario_cpm([a], DD)
        self.assertEqual(result['perActivity']['A1']['earlyStart'], '2026-01-01')  # unaffected
        self.assertEqual(result['constraintCoverage']['unsupported'].get('CS_ALAP'), 1)
        self.assertNotIn('CS_ALAP', result['constraintCoverage']['applied'])

    def test_contradictory_early_constraint_date_has_no_effect_when_earlier_than_natural_start(self):
        # A CS_MSOA date that is EARLIER than what predecessor logic would
        # already produce is a degenerate/contradictory source input —
        # the floor only raises `es`, it must never pull it backward.
        a0 = make_activity('A0', dur=10.0, successors=[{'actId': 'A1', 'relType': 'FS', 'lagDays': 0}])
        a1 = make_activity('A1', dur=5.0, constraintType='CS_MSOA', constraintDate='2026-01-02',
                            predecessors=[{'actId': 'A0', 'relType': 'FS', 'lagDays': 0}])
        result = compute_scenario_cpm([a0, a1], DD)
        # A0 finishes 2026-01-11 (DD + 10); the constraint date (01-02) is
        # earlier and must be ignored — A1 starts from its predecessor.
        self.assertEqual(result['perActivity']['A1']['earlyStart'], '2026-01-11')
        self.assertEqual(result['constraintCoverage']['applied'].get('CS_MSOA'), 1)

    def test_finish_on_or_before_still_applies_to_an_in_progress_activity(self):
        # Asymmetric by design: CS_MSOA (a floor on the forward pass) never
        # applies once an activity has an actual start — but CS_MEOB (a
        # ceiling on the BACKWARD pass / late finish) is still meaningful
        # for float calculation even for an in-progress activity, since it
        # never touches the early dates at all. This matches real P6
        # semantics: a Finish-On-or-Before constraint bounds the late
        # finish for float purposes regardless of progress.
        # A1's own natural late finish (= its early finish, the only
        # terminal activity in this network) is 2025-12-28 (2025-12-20
        # actual start + 8 remaining days at 20% complete) — the
        # constraint date must be EARLIER than that to actually clamp
        # late finish down, which is what exercises the ceiling.
        a = make_activity('A1', dur=10.0, start='2025-12-20', pct_complete=20.0,
                           constraintType='CS_MEOB', constraintDate='2025-12-24')
        result = compute_scenario_cpm([a], DD)
        self.assertEqual(result['perActivity']['A1']['earlyStart'], '2025-12-20')  # actual start untouched
        self.assertEqual(result['perActivity']['A1']['earlyFinish'], '2025-12-28')  # unaffected, forward pass only
        self.assertEqual(result['perActivity']['A1']['lateFinish'], '2025-12-24')  # constraint still applied
        self.assertEqual(result['constraintCoverage']['applied'].get('CS_MEOB'), 1)
        self.assertLess(result['perActivity']['A1']['totalFloat'], 0)

    def test_terminal_milestone_with_finish_constraint_produces_negative_float(self):
        # Reproduces the real-world shape behind Project Barn's own
        # terminal-milestone finding: a driving terminal milestone
        # constrained to finish earlier than the network naturally
        # supports must show negative float, never silently clamp to zero.
        a1 = make_activity('A1', dur=20.0, successors=[{'actId': 'MS1', 'relType': 'FS', 'lagDays': 0}])
        ms1 = make_activity('MS1', dur=0.0, is_milestone=True, constraintType='CS_MEOB', constraintDate='2026-01-05',
                             predecessors=[{'actId': 'A1', 'relType': 'FS', 'lagDays': 0}])
        result = compute_scenario_cpm([a1, ms1], DD)
        self.assertLess(result['perActivity']['MS1']['totalFloat'], 0)
        self.assertTrue(result['perActivity']['MS1']['isCritical'])
        self.assertEqual(result['forecastFinish'], result['perActivity']['A1']['earlyFinish'])

    def test_secondary_constraint_is_disclosed_never_silently_applied(self):
        # P6's secondary constraint (constraint2Type/constraint2Date) is
        # parsed from XER but never evaluated by this engine at all — it
        # must be counted/disclosed, never silently invisible, and must
        # never affect the CPM result on its own.
        a = make_activity('A1', dur=5.0, constraint2Type='CS_MEOB', constraint2Date='2026-01-02')
        result = compute_scenario_cpm([a], DD)
        self.assertEqual(result['perActivity']['A1']['earlyStart'], '2026-01-01')  # unaffected
        self.assertEqual(result['perActivity']['A1']['earlyFinish'], '2026-01-06')  # unaffected
        self.assertEqual(result['constraintCoverage']['secondaryConstraintsPresent'], 1)

    def test_constraint_modification_from_one_supported_type_to_another(self):
        # Additions/removals are already covered elsewhere — this proves
        # a genuine MODIFICATION: the old constraint's effect must be
        # fully gone and the new one's effect must fully apply, never a
        # residual mix of both.
        a = make_activity('A1', dur=5.0, constraintType='CS_MSOA', constraintDate='2026-02-01')
        modified, applied, _, warnings = apply_scenario_actions(
            [a], [{'type': 'change_constraint', 'activityId': 'A1', 'newConstraintType': 'CS_MEOB', 'newConstraintDate': '2026-01-03'}],
        )
        self.assertEqual(len(applied), 1)
        self.assertEqual(warnings, [])
        result = compute_scenario_cpm(modified, DD)
        self.assertEqual(result['perActivity']['A1']['earlyStart'], '2026-01-01')  # old CS_MSOA floor is gone
        self.assertEqual(result['perActivity']['A1']['lateFinish'], '2026-01-03')  # new CS_MEOB ceiling applies
        self.assertLess(result['perActivity']['A1']['totalFloat'], 0)


class MultipleTerminalActivitiesTests(SimpleTestCase):
    def test_every_dangling_terminal_activity_gets_project_finish_as_late_finish(self):
        a1 = make_activity('A1', dur=5.0)  # no successors
        a2 = make_activity('A2', dur=9.0)  # no successors, longer — drives project finish
        result = compute_scenario_cpm([a1, a2], DD)
        project_finish = result['forecastFinish']
        self.assertEqual(result['perActivity']['A1']['lateFinish'], project_finish)
        self.assertEqual(result['perActivity']['A2']['lateFinish'], project_finish)
        # A2 drives the finish, so A1 (the shorter, non-driving terminal
        # activity) must show POSITIVE float, not zero.
        self.assertGreater(result['perActivity']['A1']['totalFloat'], 0)


class CircularAndDanglingRelationshipTests(SimpleTestCase):
    def test_circular_relationship_returns_none_never_a_guessed_result(self):
        a1 = make_activity('A1', dur=5.0, predecessors=[{'actId': 'A2', 'relType': 'FS', 'lagDays': 0}], successors=[{'actId': 'A2', 'relType': 'FS', 'lagDays': 0}])
        a2 = make_activity('A2', dur=5.0, predecessors=[{'actId': 'A1', 'relType': 'FS', 'lagDays': 0}], successors=[{'actId': 'A1', 'relType': 'FS', 'lagDays': 0}])
        result = compute_scenario_cpm([a1, a2], DD)
        self.assertEqual(result['unresolvedGroups'], 1)
        self.assertEqual(result['perActivity'], {})

    def test_dangling_relationship_reference_silently_excluded_from_cpm_network(self):
        # DOCUMENTED LIMITATION: a predecessor/successor pointing at an
        # activity that doesn't exist in this group is filtered out of the
        # CPM network entirely (never crashes, never guesses) — but this
        # pass itself does not surface a warning for it; that signal comes
        # from schedule_logic_intelligence.compare_relationships instead.
        a = make_activity('A1', dur=5.0, predecessors=[{'actId': 'GHOST', 'relType': 'FS', 'lagDays': 0}])
        result = compute_scenario_cpm([a], DD)
        self.assertEqual(result['perActivity']['A1']['earlyStart'], '2026-01-01')


class NegativeFloatTests(SimpleTestCase):
    def test_finish_on_or_before_earlier_than_early_finish_produces_negative_float(self):
        a = make_activity('A1', dur=10.0, constraintType='CS_MEOB', constraintDate='2026-01-05')
        result = compute_scenario_cpm([a], DD)
        self.assertLess(result['perActivity']['A1']['totalFloat'], 0)
        self.assertTrue(result['perActivity']['A1']['isCritical'])


class MilestoneImpactValidationTests(SimpleTestCase):
    def test_milestone_impact_reports_current_scenario_and_baseline_variance(self):
        baseline = [make_activity('MS1', is_milestone=True, b_finish='2026-01-10')]
        current = [make_activity('A1', dur=15.0, successors=[{'actId': 'MS1', 'relType': 'FS', 'lagDays': 0}]),
                   make_activity('MS1', dur=0.0, is_milestone=True, predecessors=[{'actId': 'A1', 'relType': 'FS', 'lagDays': 0}])]
        scenario = apply_scenario_actions(current, [{'type': 'reduce_duration', 'activityId': 'A1', 'newDuration': 10.0}])[0]
        current_cpm = compute_scenario_cpm(current, DD)['perActivity']
        scenario_cpm = compute_scenario_cpm(scenario, DD)['perActivity']
        baseline_by_id = {'MS1': baseline[0]}
        impact = _milestone_impact(baseline_by_id, current, current_cpm, scenario_cpm)
        self.assertEqual(len(impact), 1)
        row = impact[0]
        self.assertEqual(row['activityId'], 'MS1')
        self.assertGreater(row['movementDays'], 0)  # scenario recovers days
        self.assertIsNotNone(row['currentBaselineVarianceDays'])
        self.assertIsNotNone(row['scenarioBaselineVarianceDays'])


class GanttComparisonTests(SimpleTestCase):
    """Phase 3B item 4 — Before-and-after Gantt data returned from
    run_scenario. Scoped to activities that actually changed or were
    directly targeted, never the full network."""

    def test_gantt_comparison_includes_the_directly_targeted_activity_with_both_dates(self):
        a1 = make_activity('A1', dur=10.0, successors=[{'actId': 'A2', 'relType': 'FS', 'lagDays': 0}])
        a2 = make_activity('A2', dur=5.0, predecessors=[{'actId': 'A1', 'relType': 'FS', 'lagDays': 0}])
        result = run_scenario([a1, a2], [{'type': 'reduce_duration', 'activityId': 'A1', 'newDuration': 5.0}], DD)
        rows_by_id = {r['activityId']: r for r in result['ganttComparison']}
        self.assertIn('A1', rows_by_id)
        self.assertIn('A2', rows_by_id)
        a2_row = rows_by_id['A2']
        self.assertIsNotNone(a2_row['currentStart'])
        self.assertIsNotNone(a2_row['scenarioStart'])
        self.assertGreater(a2_row['movementDays'], 0)  # A2 moved earlier — a genuine improvement

    def test_gantt_comparison_flags_a_genuine_actual_start_distinct_from_a_calculated_one(self):
        # Phase 3C item 3 — a reviewer looking at the Before/After Gantt
        # must be able to tell a historical fact from a forward-pass
        # calculation; hasActualStart/hasActualFinish are verbatim flags
        # for exactly that, never derived from earlyStart/earlyFinish.
        a1 = make_activity('A1', dur=10.0, start='2025-12-15', pct_complete=20.0,
                            successors=[{'actId': 'A2', 'relType': 'FS', 'lagDays': 0}])
        a2 = make_activity('A2', dur=5.0, predecessors=[{'actId': 'A1', 'relType': 'FS', 'lagDays': 0}])
        result = run_scenario([a1, a2], [{'type': 'reduce_duration', 'activityId': 'A1', 'newDuration': 5.0}], DD)
        rows_by_id = {r['activityId']: r for r in result['ganttComparison']}
        self.assertTrue(rows_by_id['A1']['hasActualStart'])
        self.assertFalse(rows_by_id['A1']['hasActualFinish'])  # still in progress, no actual finish yet

    def test_gantt_comparison_excludes_unaffected_unchanged_activities(self):
        a1 = make_activity('A1', dur=10.0, successors=[{'actId': 'A2', 'relType': 'FS', 'lagDays': 0}])
        a2 = make_activity('A2', dur=5.0, predecessors=[{'actId': 'A1', 'relType': 'FS', 'lagDays': 0}])
        unrelated = make_activity('A3', dur=3.0)  # no relationship to the targeted activity at all
        result = run_scenario([a1, a2, unrelated], [{'type': 'reduce_duration', 'activityId': 'A1', 'newDuration': 5.0}], DD)
        rows_by_id = {r['activityId']: r for r in result['ganttComparison']}
        self.assertNotIn('A3', rows_by_id)

    def test_gantt_comparison_includes_milestones_from_milestone_impact(self):
        a1 = make_activity('A1', dur=10.0, successors=[{'actId': 'MS1', 'relType': 'FS', 'lagDays': 0}])
        ms1 = make_activity('MS1', dur=0.0, is_milestone=True, predecessors=[{'actId': 'A1', 'relType': 'FS', 'lagDays': 0}])
        result = run_scenario([a1, ms1], [{'type': 'reduce_duration', 'activityId': 'A1', 'newDuration': 5.0}], DD)
        rows_by_id = {r['activityId']: r for r in result['ganttComparison']}
        self.assertIn('MS1', rows_by_id)
        self.assertTrue(rows_by_id['MS1']['isMilestone'])

    def test_gantt_comparison_rows_sorted_by_largest_movement_first(self):
        a1 = make_activity('A1', dur=10.0, successors=[{'actId': 'A2', 'relType': 'FS', 'lagDays': 0}, {'actId': 'A3', 'relType': 'FS', 'lagDays': 0}])
        a2 = make_activity('A2', dur=2.0, predecessors=[{'actId': 'A1', 'relType': 'FS', 'lagDays': 0}])
        a3 = make_activity('A3', dur=2.0, predecessors=[{'actId': 'A1', 'relType': 'FS', 'lagDays': 0}])
        result = run_scenario([a1, a2, a3], [{'type': 'reduce_duration', 'activityId': 'A1', 'newDuration': 3.0}], DD)
        movements = [abs(r['movementDays']) for r in result['ganttComparison']]
        self.assertEqual(movements, sorted(movements, reverse=True))


class DeterministicGenuineRecoveryFixtureTests(SimpleTestCase):
    """Phase 3B item 4's own explicit requirement: demonstrate genuine
    nonzero recovery on a deterministic, fully-supported fixture — never
    manufactured, and never substituted for the real Project Barn
    scenarios' own honest zero-day result (that project's terminal
    milestone is constraint-anchored; see ControlRunTests). This fixture
    is independent of real data and uses a working-day calendar (the
    exact capability Phase 3B's calendar correction restored) so the
    recovery figure is calendar-aware, not a trivial calendar-day count."""

    def test_reducing_duration_on_the_critical_path_produces_genuine_calendar_aware_recovery(self):
        cal = CalendarDefinition({1: True, 2: True, 3: True, 4: True, 5: True, 6: False, 7: False}, [])
        a1 = make_activity('A1', dur=10.0, calendarId='C1', successors=[{'actId': 'MS1', 'relType': 'FS', 'lagDays': 0}])
        ms1 = make_activity('MS1', dur=0.0, is_milestone=True, calendarId='C1',
                             predecessors=[{'actId': 'A1', 'relType': 'FS', 'lagDays': 0}])
        calendars = {'C1': cal}

        baseline = run_scenario([a1, ms1], [], DD, calendars=calendars)
        self.assertEqual(baseline['recoveryDays'], 0)  # unmodified — nothing to recover yet

        recovered = run_scenario(
            [a1, ms1], [{'type': 'reduce_duration', 'activityId': 'A1', 'newDuration': 6.0}], DD, calendars=calendars,
        )
        self.assertTrue(recovered['available'])
        self.assertEqual(recovered['warnings'], [])
        self.assertGreater(recovered['recoveryDays'], 0)
        self.assertEqual(recovered['unresolvedGroups'], 0)
        self.assertTrue(recovered['calendarConfidence']['available'])
        self.assertFalse(recovered['identityAmbiguity']['blocksCalculation'])
        self.assertEqual(len(recovered['milestoneImpact']), 1)
        self.assertGreater(recovered['milestoneImpact'][0]['movementDays'], 0)


class InjectDelayActionTests(SimpleTestCase):
    """Phase 3 item 7 — the ADDITIONAL_DURATION mechanism (the only one
    inject_delay implements; "activity start delay" is modeled via
    change_constraint/CS_MSOA instead — see recovery_engine.py's own
    docstring on why a second code path isn't needed)."""

    def test_calendar_days_added_directly_to_duration(self):
        a = make_activity('A1', dur=5.0)
        modified, applied, advisory, warnings = apply_scenario_actions(
            [a], [{'type': 'inject_delay', 'activityId': 'A1', 'delayAmount': 3, 'unit': 'CALENDAR_DAYS'}],
        )
        self.assertEqual(modified[0]['dur'], 8.0)
        self.assertEqual(len(applied), 1)
        self.assertEqual(warnings, [])

    def test_working_hours_converted_via_explicit_eight_hour_day(self):
        a = make_activity('A1', dur=5.0)
        modified, applied, _, _ = apply_scenario_actions(
            [a], [{'type': 'inject_delay', 'activityId': 'A1', 'delayAmount': 16, 'unit': 'WORKING_HOURS'}],
        )
        self.assertEqual(modified[0]['dur'], 7.0)  # 16h / 8h-per-day = 2 days

    def test_missing_unit_is_rejected_never_silently_assumed(self):
        a = make_activity('A1', dur=5.0)
        modified, applied, _, warnings = apply_scenario_actions(
            [a], [{'type': 'inject_delay', 'activityId': 'A1', 'delayAmount': 3}],
        )
        self.assertEqual(applied, [])
        self.assertTrue(any('unit' in w for w in warnings))
        self.assertEqual(modified[0]['dur'], 5.0)

    def test_completed_activity_cannot_receive_an_injected_delay(self):
        a = make_activity('A1', dur=5.0, pct_complete=100.0)
        modified, applied, _, warnings = apply_scenario_actions(
            [a], [{'type': 'inject_delay', 'activityId': 'A1', 'delayAmount': 3, 'unit': 'CALENDAR_DAYS'}],
        )
        self.assertEqual(applied, [])
        self.assertTrue(any('complete' in w for w in warnings))

    def test_propagates_through_the_forward_pass_like_any_duration_change(self):
        a1 = make_activity('A1', dur=5.0, successors=[{'actId': 'A2', 'relType': 'FS', 'lagDays': 0}])
        a2 = make_activity('A2', dur=3.0, predecessors=[{'actId': 'A1', 'relType': 'FS', 'lagDays': 0}])
        modified, _, _, _ = apply_scenario_actions(
            [a1, a2], [{'type': 'inject_delay', 'activityId': 'A1', 'delayAmount': 4, 'unit': 'CALENDAR_DAYS'}],
        )
        result = compute_scenario_cpm(modified, DD)
        self.assertEqual(result['perActivity']['A2']['earlyStart'], '2026-01-10')  # was 2026-01-06, +4


class ChangeConstraintActionTests(SimpleTestCase):
    def test_setting_a_supported_constraint_applies_in_the_cpm(self):
        a = make_activity('A1', dur=5.0)
        modified, applied, _, warnings = apply_scenario_actions(
            [a], [{'type': 'change_constraint', 'activityId': 'A1', 'newConstraintType': 'CS_MSOA', 'newConstraintDate': '2026-02-01'}],
        )
        self.assertEqual(len(applied), 1)
        self.assertEqual(warnings, [])
        result = compute_scenario_cpm(modified, DD)
        self.assertEqual(result['perActivity']['A1']['earlyStart'], '2026-02-01')

    def test_setting_an_unsupported_but_known_constraint_warns_never_silently_claims_effect(self):
        a = make_activity('A1', dur=5.0)
        modified, applied, _, warnings = apply_scenario_actions(
            [a], [{'type': 'change_constraint', 'activityId': 'A1', 'newConstraintType': 'CS_ALAP', 'newConstraintDate': None}],
        )
        self.assertEqual(len(applied), 1)
        self.assertTrue(any('not' in w and 'supported' in w for w in warnings))

    def test_unknown_constraint_type_rejected(self):
        a = make_activity('A1', dur=5.0)
        modified, applied, _, warnings = apply_scenario_actions(
            [a], [{'type': 'change_constraint', 'activityId': 'A1', 'newConstraintType': 'NOT_A_REAL_TYPE', 'newConstraintDate': '2026-02-01'}],
        )
        self.assertEqual(applied, [])
        self.assertTrue(any('unknown' in w.lower() for w in warnings))

    def test_date_requiring_type_without_a_date_rejected(self):
        a = make_activity('A1', dur=5.0)
        modified, applied, _, warnings = apply_scenario_actions(
            [a], [{'type': 'change_constraint', 'activityId': 'A1', 'newConstraintType': 'CS_MSOA', 'newConstraintDate': None}],
        )
        self.assertEqual(applied, [])

    def test_removing_a_constraint_with_empty_type(self):
        a = make_activity('A1', dur=5.0, constraintType='CS_MSOA', constraintDate='2026-05-01')
        modified, applied, _, warnings = apply_scenario_actions(
            [a], [{'type': 'change_constraint', 'activityId': 'A1', 'newConstraintType': ''}],
        )
        self.assertEqual(modified[0]['constraintType'], '')
        self.assertIsNone(modified[0]['constraintDate'])
        self.assertEqual(len(applied), 1)

    def test_cannot_change_constraint_on_an_activity_with_an_actual_start(self):
        a = make_activity('A1', dur=5.0, start='2025-12-01', pct_complete=20.0)
        modified, applied, _, warnings = apply_scenario_actions(
            [a], [{'type': 'change_constraint', 'activityId': 'A1', 'newConstraintType': 'CS_MSOA', 'newConstraintDate': '2026-02-01'}],
        )
        self.assertEqual(applied, [])
        self.assertTrue(any('actual start' in w for w in warnings))

    def test_cannot_change_constraint_on_a_completed_activity(self):
        a = make_activity('A1', dur=5.0, pct_complete=100.0)
        modified, applied, _, warnings = apply_scenario_actions(
            [a], [{'type': 'change_constraint', 'activityId': 'A1', 'newConstraintType': 'CS_MSOA', 'newConstraintDate': '2026-02-01'}],
        )
        self.assertEqual(applied, [])


class DuplicateActivityIdentityTests(SimpleTestCase):
    """Phase 3 item 3 — duplicate Activity Codes must never be silently
    shadowed when a scenario is actually run (confirmed real in Project
    Barn's own duplicate_activity_ids)."""

    def test_detect_duplicate_activity_codes_finds_real_duplicates(self):
        a1 = make_activity('DUP1')
        a1['id'] = 'raw1'
        a2 = make_activity('DUP1')
        a2['id'] = 'raw2'
        unique = make_activity('A1')
        unique['id'] = 'raw3'
        dupes = detect_duplicate_activity_codes([a1, a2, unique])
        self.assertEqual(set(dupes.keys()), {'DUP1'})
        self.assertEqual(sorted(dupes['DUP1']), ['raw1', 'raw2'])

    def test_no_duplicates_returns_empty(self):
        self.assertEqual(detect_duplicate_activity_codes([make_activity('A1'), make_activity('A2')]), {})

    def test_action_targeting_an_isolated_duplicate_is_blocked_but_calculation_proceeds(self):
        dup_a = make_activity('DUP1', dur=5.0)
        dup_a['id'] = 'raw1'
        dup_b = make_activity('DUP1', dur=5.0)
        dup_b['id'] = 'raw2'
        check = validate_activity_identity_for_scenario(
            [dup_a, dup_b], [{'type': 'reduce_duration', 'activityId': 'DUP1', 'newDuration': 2}],
        )
        self.assertEqual(len(check['blockedActions']), 1)
        self.assertEqual(check['networkAffectedCodes'], [])  # no relationships -> isolated
        self.assertFalse(check['blocksCalculation'])

    def test_duplicate_with_relationships_blocks_the_whole_calculation(self):
        dup_a = make_activity('DUP1', dur=5.0, successors=[{'actId': 'A2', 'relType': 'FS', 'lagDays': 0}])
        dup_a['id'] = 'raw1'
        dup_b = make_activity('DUP1', dur=5.0)
        dup_b['id'] = 'raw2'
        a2 = make_activity('A2', dur=3.0, predecessors=[{'actId': 'DUP1', 'relType': 'FS', 'lagDays': 0}])
        check = validate_activity_identity_for_scenario([dup_a, dup_b, a2], [])
        self.assertEqual(check['networkAffectedCodes'], ['DUP1'])
        self.assertTrue(check['blocksCalculation'])

    def test_run_scenario_refuses_to_calculate_when_network_is_ambiguous(self):
        dup_a = make_activity('DUP1', dur=5.0, successors=[{'actId': 'A2', 'relType': 'FS', 'lagDays': 0}])
        dup_a['id'] = 'raw1'
        dup_b = make_activity('DUP1', dur=5.0)
        dup_b['id'] = 'raw2'
        a2 = make_activity('A2', dur=3.0, predecessors=[{'actId': 'DUP1', 'relType': 'FS', 'lagDays': 0}])
        result = run_scenario([dup_a, dup_b, a2], [{'type': 'reduce_duration', 'activityId': 'A2', 'newDuration': 1}], DD)
        self.assertFalse(result['available'])
        self.assertIn('DUP1', result['reason'])
        self.assertNotIn('scenarioForecastFinish', result)

    def test_run_scenario_drops_an_action_on_an_isolated_duplicate_with_a_clear_warning(self):
        dup_a = make_activity('DUP1', dur=5.0)
        dup_a['id'] = 'raw1'
        dup_b = make_activity('DUP1', dur=5.0)
        dup_b['id'] = 'raw2'
        result = run_scenario([dup_a, dup_b], [{'type': 'reduce_duration', 'activityId': 'DUP1', 'newDuration': 1}], DD)
        self.assertTrue(result['available'])
        self.assertEqual(result['appliedActions'], [])
        self.assertTrue(any('DUP1' in w for w in result['warnings']))

    def test_run_scenario_reports_duplicates_even_when_nothing_targets_them(self):
        dup_a = make_activity('DUP1', dur=5.0)
        dup_a['id'] = 'raw1'
        dup_b = make_activity('DUP1', dur=5.0)
        dup_b['id'] = 'raw2'
        result = run_scenario([dup_a, dup_b], [], DD)
        self.assertTrue(result['available'])
        self.assertIn('DUP1', result['identityAmbiguity']['duplicateActivityCodes'])


class ControlRunTests(SimpleTestCase):
    """Phase 3 item 6 — unmodified control run vs. the imported P6 CPM's
    OWN stored dates. Never attributes a pre-existing disagreement
    between the two calculation methods to any scenario action."""

    def test_identical_imported_and_recalculated_dates_report_no_differences(self):
        a = make_activity('A1', dur=5.0, earlyStart='2026-01-01', earlyFinish='2026-01-06', total_float=0.0)
        result = compute_control_run([a], DD)
        self.assertEqual(result['activityDifferenceCount'], 0)
        self.assertEqual(result['projectCompletionDifferenceDays'], 0)
        self.assertTrue(result['reliable'])

    def test_disagreement_between_imported_and_recalculated_is_reported_per_activity(self):
        a = make_activity('A1', dur=5.0, earlyStart='2026-01-10', earlyFinish='2026-01-15', total_float=3.0)
        result = compute_control_run([a], DD)
        self.assertEqual(result['activityDifferenceCount'], 1)
        row = result['activityDifferences'][0]
        self.assertEqual(row['activityId'], 'A1')
        self.assertIsNotNone(row['startDifferenceDays'])
        self.assertIsNotNone(row['totalFloatDifference'])

    def test_milestone_differences_reported_separately_from_activity_differences(self):
        ms = make_activity('MS1', dur=0.0, is_milestone=True, earlyFinish='2026-01-20')
        result = compute_control_run([ms], DD)
        self.assertEqual(len(result['milestoneDifferences']), 1)
        self.assertEqual(result['milestoneDifferences'][0]['activityId'], 'MS1')

    def test_circular_logic_makes_the_control_run_unreliable(self):
        a1 = make_activity('A1', dur=5.0, predecessors=[{'actId': 'A2', 'relType': 'FS', 'lagDays': 0}], successors=[{'actId': 'A2', 'relType': 'FS', 'lagDays': 0}])
        a2 = make_activity('A2', dur=5.0, predecessors=[{'actId': 'A1', 'relType': 'FS', 'lagDays': 0}], successors=[{'actId': 'A1', 'relType': 'FS', 'lagDays': 0}])
        result = compute_control_run([a1, a2], DD)
        self.assertFalse(result['reliable'])
        self.assertTrue(any('circular' in r for r in result['reliabilityIssues']))

    def test_dangling_relationship_degrades_confidence_without_hard_blocking(self):
        # A dangling relationship degrades confidence (LIMITED) but does
        # not, by itself, make the calculation unusable the way circular
        # logic or network-affecting identity ambiguity does — `reliable`
        # (now meaning "not hard-blocked") stays True; the specific
        # relationshipIntegrity dimension and the overall rollup both
        # drop out of VALIDATED.
        a = make_activity('A1', dur=5.0, predecessors=[{'actId': 'GHOST', 'relType': 'FS', 'lagDays': 0}])
        result = compute_control_run([a], DD)
        self.assertTrue(result['reliable'])
        self.assertEqual(result['relationshipIntegrity']['danglingCount'], 1)
        self.assertEqual(result['confidenceIndicators']['relationshipIntegrity']['level'], CONFIDENCE_UNSUPPORTED)
        self.assertEqual(result['overallConfidence'], CONFIDENCE_LIMITED)
        self.assertFalse(result['suppressDefinitiveRecoveryClaims'])

    def test_large_project_completion_disagreement_flagged_by_materiality_threshold(self):
        a = make_activity('A1', dur=5.0, earlyStart='2026-01-01', earlyFinish='2026-06-01')
        result = compute_control_run([a], DD)
        self.assertEqual(result['confidenceIndicators']['projectCompletionReproduction']['level'], CONFIDENCE_UNSUPPORTED)
        self.assertEqual(result['overallConfidence'], CONFIDENCE_LIMITED)
        self.assertTrue(any('materiality threshold' in r for r in result['reliabilityIssues']))

    def test_scenario_recovery_is_never_measured_against_imported_dates_directly(self):
        # run_scenario's own current_forecast_finish comes from
        # compute_scenario_cpm on the UNMODIFIED activities (the same
        # control run), never from the imported earlyFinish field — so a
        # pre-existing imported-vs-control disagreement can never leak
        # into a scenario's own recoveryDays figure.
        a1 = make_activity('A1', dur=10.0, earlyStart='2026-03-01', earlyFinish='2026-03-20',  # wildly different imported dates
                            successors=[{'actId': 'A2', 'relType': 'FS', 'lagDays': 0}])
        a2 = make_activity('A2', dur=5.0, predecessors=[{'actId': 'A1', 'relType': 'FS', 'lagDays': 0}])
        result = run_scenario([a1, a2], [{'type': 'reduce_duration', 'activityId': 'A1', 'newDuration': 5.0}], DD)
        self.assertEqual(result['recoveryDays'], 5)  # exactly the duration reduction, nothing from the imported-date gap

    def test_circular_logic_hard_blocks_the_overall_confidence(self):
        a1 = make_activity('A1', dur=5.0, predecessors=[{'actId': 'A2', 'relType': 'FS', 'lagDays': 0}], successors=[{'actId': 'A2', 'relType': 'FS', 'lagDays': 0}])
        a2 = make_activity('A2', dur=5.0, predecessors=[{'actId': 'A1', 'relType': 'FS', 'lagDays': 0}], successors=[{'actId': 'A1', 'relType': 'FS', 'lagDays': 0}])
        result = compute_control_run([a1, a2], DD)
        self.assertEqual(result['overallConfidence'], CONFIDENCE_UNSUPPORTED)
        self.assertFalse(result['reliable'])
        self.assertTrue(result['suppressDefinitiveRecoveryClaims'])

    def test_network_affecting_duplicate_identity_hard_blocks_the_overall_confidence(self):
        dup_a = make_activity('DUP1', dur=5.0, successors=[{'actId': 'A2', 'relType': 'FS', 'lagDays': 0}])
        dup_a['id'] = 'raw1'
        dup_b = make_activity('DUP1', dur=5.0)
        dup_b['id'] = 'raw2'
        a2 = make_activity('A2', dur=3.0, predecessors=[{'actId': 'DUP1', 'relType': 'FS', 'lagDays': 0}])
        result = compute_control_run([dup_a, dup_b, a2], DD)
        self.assertEqual(result['overallConfidence'], CONFIDENCE_UNSUPPORTED)
        self.assertEqual(result['confidenceIndicators']['activityIdentityIntegrity']['level'], CONFIDENCE_UNSUPPORTED)
        self.assertTrue(result['suppressDefinitiveRecoveryClaims'])

    def test_isolated_duplicate_identity_only_limits_confidence_never_hard_blocks(self):
        dup_a = make_activity('DUP1', dur=5.0)
        dup_a['id'] = 'raw1'
        dup_b = make_activity('DUP1', dur=5.0)
        dup_b['id'] = 'raw2'
        result = compute_control_run([dup_a, dup_b], DD)
        self.assertEqual(result['confidenceIndicators']['activityIdentityIntegrity']['level'], CONFIDENCE_LIMITED)
        self.assertEqual(result['overallConfidence'], CONFIDENCE_LIMITED)
        self.assertFalse(result['suppressDefinitiveRecoveryClaims'])

    def test_completion_match_explained_by_constraint_is_flagged_never_silently_treated_as_full_validation(self):
        # Reproduces the EXACT real Project Barn finding that prompted
        # this redesign: a terminal milestone anchored by a supported
        # constraint matches the imported finish exactly, while every
        # OTHER activity in the network disagrees substantially — the
        # matching completion date must never be presented as evidence
        # the whole network reproduces P6.
        driver = make_activity(
            'MS1', dur=0.0, is_milestone=True, earlyStart='2028-04-03', earlyFinish='2028-04-03',
            constraintType='CS_MSOA', constraintDate='2028-04-03',
        )
        other = make_activity('A1', dur=5.0, earlyStart='2026-01-01', earlyFinish='2026-01-20')  # wildly different, unrelated activity
        result = compute_control_run([driver, other], DD)
        self.assertEqual(result['projectCompletionDifferenceDays'], 0)
        indicator = result['confidenceIndicators']['projectCompletionReproduction']
        self.assertTrue(indicator['explainedByConstraint'])
        self.assertIsNotNone(indicator['caveat'])
        self.assertNotEqual(indicator['level'], CONFIDENCE_VALIDATED)
        self.assertTrue(any('constraint' in issue.lower() for issue in result['reliabilityIssues']))

    def test_genuine_completion_match_without_a_constraint_is_fully_validated(self):
        # With no predecessors/constraint, an unstarted activity's
        # recalculated ES is simply the Data Date itself — set the
        # imported dates to match THAT (2026-01-01, == DD), not an
        # arbitrary later date, so this is a genuine match the engine
        # reaches on its own rather than one the test fixture assumes.
        driver = make_activity('MS1', dur=0.0, is_milestone=True, earlyStart='2026-01-01', earlyFinish='2026-01-01')
        result = compute_control_run([driver], DD)
        indicator = result['confidenceIndicators']['projectCompletionReproduction']
        self.assertFalse(indicator['explainedByConstraint'])
        self.assertIsNone(indicator['caveat'])
        self.assertEqual(indicator['level'], CONFIDENCE_VALIDATED)

    def test_date_difference_statistics_report_distribution_not_just_exact_match_count(self):
        # Phase 3B revalidation item 1 — mean/median/max absolute
        # difference and a within-one-day count, not just "N exact
        # matches out of M". A1 matches exactly; A2 is off by 2 days.
        a1 = make_activity('A1', dur=5.0, earlyStart='2026-01-01', earlyFinish='2026-01-06')
        a2 = make_activity('A2', dur=5.0, earlyStart='2026-01-03', earlyFinish='2026-01-08')
        result = compute_control_run([a1, a2], DD)
        start_stats = result['dateDifferenceStatistics']['start']
        self.assertEqual(start_stats['totalCompared'], 2)
        self.assertEqual(start_stats['exactMatches'], 1)
        self.assertEqual(start_stats['maxAbsoluteDifferenceDays'], 2)
        self.assertEqual(start_stats['meanAbsoluteDifferenceDays'], 1.0)
        self.assertEqual(start_stats['medianAbsoluteDifferenceDays'], 1.0)

    def test_date_difference_statistics_empty_when_nothing_comparable(self):
        # No imported earlyStart/earlyFinish at all -> vacuously empty,
        # never a crash or a fabricated zero.
        a = make_activity('A1', dur=5.0, earlyStart=None, earlyFinish=None)
        result = compute_control_run([a], DD)
        start_stats = result['dateDifferenceStatistics']['start']
        self.assertEqual(start_stats['totalCompared'], 0)
        self.assertIsNone(start_stats['meanAbsoluteDifferenceDays'])
        self.assertIsNone(start_stats['maxAbsoluteDifferenceDays'])

    def test_calculation_execution_time_is_reported_and_positive(self):
        a = make_activity('A1', dur=5.0, earlyStart='2026-01-01', earlyFinish='2026-01-06')
        result = compute_control_run([a], DD)
        self.assertIsInstance(result['calculationExecutionTimeMs'], float)
        self.assertGreaterEqual(result['calculationExecutionTimeMs'], 0.0)

    def test_calendar_assignment_without_a_decodable_definition_is_distinguished_from_usage(self):
        # Reproduces the exact real Project Barn situation this
        # revalidation is about: every activity has a calendarId
        # assigned, but NO decoded CalendarDefinition exists for it
        # (calendars={}) — assignment coverage must show 100% while
        # usage coverage correctly shows 0%, so a decoding bug is never
        # indistinguishable from "no calendar assigned at all".
        a = make_activity('A1', dur=5.0, calendarId='CAL1')
        result = compute_control_run([a], DD, calendars={})
        cc = result['calendarConfidence']
        self.assertEqual(cc['activitiesWithCalendarAssigned'], 1)
        self.assertEqual(cc['distinctCalendarIdsReferenced'], 1)
        self.assertEqual(cc['distinctCalendarIdsWithDecodedDefinition'], 0)
        self.assertEqual(cc['activitiesWithCalendar'], 0)

    def test_calendar_definition_decoded_and_actually_used_are_both_reported(self):
        cal = CalendarDefinition({1: True, 2: True, 3: True, 4: True, 5: True, 6: False, 7: False}, [])
        a = make_activity('A1', dur=5.0, calendarId='CAL1')
        result = compute_control_run([a], DD, calendars={'CAL1': cal})
        cc = result['calendarConfidence']
        self.assertEqual(cc['activitiesWithCalendarAssigned'], 1)
        self.assertEqual(cc['distinctCalendarIdsWithDecodedDefinition'], 1)
        self.assertEqual(cc['activitiesWithCalendar'], 1)

    def test_no_lagged_relationships_is_vacuously_validated_for_lag_convention(self):
        a1 = make_activity('A1', dur=5.0, successors=[{'actId': 'A2', 'relType': 'FS', 'lagDays': 0}])
        a2 = make_activity('A2', dur=3.0, predecessors=[{'actId': 'A1', 'relType': 'FS', 'lagDays': 0}])
        result = compute_control_run([a1, a2], DD)
        indicator = result['confidenceIndicators']['relationshipLagCalendarConvention']
        self.assertEqual(indicator['level'], CONFIDENCE_VALIDATED)
        self.assertEqual(indicator['laggedRelationshipCount'], 0)

    def test_lagged_relationship_degrades_lag_convention_confidence_without_hard_blocking(self):
        # The governing calendar for this lag (predecessor/successor/
        # project-default/24-hour) is never known — this must always
        # read LIMITED once any lag is actually present, soft-degrading
        # the overall rollup, never hard-blocking it.
        a1 = make_activity('A1', dur=5.0, successors=[{'actId': 'A2', 'relType': 'FS', 'lagDays': 3}])
        a2 = make_activity('A2', dur=3.0, predecessors=[{'actId': 'A1', 'relType': 'FS', 'lagDays': 3}])
        result = compute_control_run([a1, a2], DD)
        indicator = result['confidenceIndicators']['relationshipLagCalendarConvention']
        self.assertEqual(indicator['level'], CONFIDENCE_LIMITED)
        self.assertEqual(indicator['laggedRelationshipCount'], 1)
        self.assertEqual(result['overallConfidence'], CONFIDENCE_LIMITED)
        self.assertFalse(result['suppressDefinitiveRecoveryClaims'])
        self.assertTrue(any('lag-governing calendar convention' in issue for issue in result['reliabilityIssues']))

    def test_constraint_coverage_fully_validated_when_no_constraints_present(self):
        a = make_activity('A1', dur=5.0)
        result = compute_control_run([a], DD)
        indicator = result['confidenceIndicators']['constraintCoverage']
        self.assertEqual(indicator['level'], CONFIDENCE_VALIDATED)
        self.assertEqual(indicator['secondaryConstraintsPresent'], 0)

    def test_constraint_coverage_limited_by_an_unsupported_type_even_if_others_apply(self):
        a1 = make_activity('A1', dur=5.0, constraintType='CS_MSOA', constraintDate='2026-02-01')
        a2 = make_activity('A2', dur=5.0, constraintType='CS_ALAP', constraintDate='2026-02-01')
        result = compute_control_run([a1, a2], DD)
        indicator = result['confidenceIndicators']['constraintCoverage']
        self.assertEqual(indicator['level'], CONFIDENCE_LIMITED)
        self.assertEqual(indicator['appliedCount'], 1)
        self.assertEqual(indicator['unsupportedCount'], 1)

    def test_constraint_coverage_unsupported_when_nothing_present_is_applicable(self):
        a = make_activity('A1', dur=5.0, constraintType='CS_ALAP', constraintDate='2026-02-01')
        result = compute_control_run([a], DD)
        indicator = result['confidenceIndicators']['constraintCoverage']
        self.assertEqual(indicator['level'], CONFIDENCE_UNSUPPORTED)
        self.assertEqual(result['overallConfidence'], CONFIDENCE_LIMITED)  # soft-degrade, never hard-blocked

    def test_secondary_constraint_degrades_constraint_coverage_confidence_and_is_disclosed(self):
        a = make_activity('A1', dur=5.0, constraint2Type='CS_MEOB', constraint2Date='2026-01-02')
        result = compute_control_run([a], DD)
        indicator = result['confidenceIndicators']['constraintCoverage']
        self.assertEqual(indicator['secondaryConstraintsPresent'], 1)
        self.assertEqual(indicator['level'], CONFIDENCE_LIMITED)


def _scenario_summary(sid, name, schedule_upload_id, result):
    return {'id': sid, 'name': name, 'scheduleUploadId': schedule_upload_id, 'result': result}


class CompareRecoveryScenariosTests(SimpleTestCase):
    """Phase 3 item 10 — recomputes nothing; only assembles already-
    computed scenario results."""

    def test_no_scenarios_is_explicitly_unavailable(self):
        result = compare_recovery_scenarios([])
        self.assertFalse(result['available'])

    def test_scenarios_from_different_source_versions_are_refused(self):
        result = compare_recovery_scenarios([
            _scenario_summary('s1', 'A', 'v1', {'recoveryDays': 5}),
            _scenario_summary('s2', 'B', 'v2', {'recoveryDays': 8}),
        ])
        self.assertFalse(result['available'])
        self.assertIn('different source schedule versions', result['reason'])

    def test_best_scenario_is_the_one_with_the_most_recovery_against_control(self):
        result = compare_recovery_scenarios([
            _scenario_summary('s1', 'Acceleration', 'v1', {'recoveryDays': 5, 'available': True}),
            _scenario_summary('s2', 'Resequencing', 'v1', {'recoveryDays': 12, 'available': True}),
            _scenario_summary('s3', 'Combined', 'v1', {'recoveryDays': 8, 'available': True}),
        ])
        self.assertTrue(result['available'])
        self.assertEqual(result['bestScenarioId'], 's2')
        self.assertEqual(result['scenarioCount'], 3)

    def test_blocked_scenario_never_wins_best_even_with_a_stale_recoveryDays(self):
        result = compare_recovery_scenarios([
            _scenario_summary('s1', 'Blocked', 'v1', {'recoveryDays': 99, 'available': False}),
            _scenario_summary('s2', 'Real', 'v1', {'recoveryDays': 3, 'available': True}),
        ])
        self.assertEqual(result['bestScenarioId'], 's2')

    def test_no_scenario_is_crowned_best_when_every_recovery_figure_ties_at_zero(self):
        # Real Project Barn finding (Phase 3C): a material-delay injection
        # scenario (which only makes things worse) tied a duration-
        # reduction scenario at 0 days of recovery, because the project's
        # own terminal milestone is anchored by a constraint neither
        # scenario touches — a stable tie-break would otherwise have
        # crowned the HARMFUL scenario "best" just because it was listed
        # first. Zero is never a genuine improvement, so bestScenarioId
        # must be withheld rather than guessing.
        result = compare_recovery_scenarios([
            _scenario_summary('s1', 'Material Delay (harmful)', 'v1', {'recoveryDays': 0, 'available': True}),
            _scenario_summary('s2', 'Duration Reduction', 'v1', {'recoveryDays': 0, 'available': True}),
        ])
        self.assertIsNone(result['bestScenarioId'])

    def test_no_scenario_is_crowned_best_when_every_recovery_figure_is_negative(self):
        result = compare_recovery_scenarios([
            _scenario_summary('s1', 'Made It Worse', 'v1', {'recoveryDays': -4, 'available': True}),
            _scenario_summary('s2', 'Made It Worse Less', 'v1', {'recoveryDays': -1, 'available': True}),
        ])
        self.assertIsNone(result['bestScenarioId'])

    def test_a_genuine_positive_improvement_still_wins_best_even_alongside_zero_and_negative_scenarios(self):
        result = compare_recovery_scenarios([
            _scenario_summary('s1', 'Harmful', 'v1', {'recoveryDays': -2, 'available': True}),
            _scenario_summary('s2', 'No Effect', 'v1', {'recoveryDays': 0, 'available': True}),
            _scenario_summary('s3', 'Genuine Improvement', 'v1', {'recoveryDays': 4, 'available': True}),
        ])
        self.assertEqual(result['bestScenarioId'], 's3')

    def test_best_scenario_never_presented_without_a_caveat(self):
        # Phase 4 item 2 — a bare "best" was the complaint: positive
        # recovery alone must never read as a definitive recommendation.
        result = compare_recovery_scenarios([
            _scenario_summary('s1', 'Genuine Improvement', 'v1', {'recoveryDays': 4, 'available': True}),
        ])
        self.assertEqual(result['bestScenarioId'], 's1')
        self.assertIsNotNone(result['recommendationCaveat'])
        self.assertIn('never establishes a recommended scenario', result['recommendationCaveat'])

    def test_limited_confidence_still_allows_a_best_scenario_for_exploratory_analysis(self):
        # Explicit requirement: limited-confidence results remain
        # available for exploratory analysis — LIMITED must never
        # suppress bestScenarioId the way a hard block does.
        result = compare_recovery_scenarios(
            [_scenario_summary('s1', 'Genuine Improvement', 'v1', {'recoveryDays': 4, 'available': True})],
            control_run_confidence={'overallConfidence': CONFIDENCE_LIMITED, 'suppressDefinitiveRecoveryClaims': False},
        )
        self.assertEqual(result['bestScenarioId'], 's1')
        self.assertFalse(result['recommendationsSuppressed'])
        self.assertEqual(result['overallControlRunConfidence'], CONFIDENCE_LIMITED)
        self.assertIn(CONFIDENCE_LIMITED, result['recommendationCaveat'])

    def test_hard_blocked_control_run_suppresses_best_scenario_even_with_positive_recovery(self):
        result = compare_recovery_scenarios(
            [_scenario_summary('s1', 'Genuine Improvement', 'v1', {'recoveryDays': 4, 'available': True})],
            control_run_confidence={'overallConfidence': CONFIDENCE_UNSUPPORTED, 'suppressDefinitiveRecoveryClaims': True},
        )
        self.assertIsNone(result['bestScenarioId'])
        self.assertTrue(result['recommendationsSuppressed'])
        self.assertIn('no scenario can be presented as a recommendation'.lower(), result['recommendationCaveat'].lower())

    def test_harmful_side_effects_remain_visible_even_when_a_scenario_is_best(self):
        # "Harmful side effects must remain visible" — newlyCriticalCount/
        # worsenedCount etc. must never be hidden or filtered out of a
        # row just because it happens to carry the best recovery figure.
        result = compare_recovery_scenarios([
            _scenario_summary('s1', 'Mixed Outcome', 'v1', {
                'recoveryDays': 4, 'available': True,
                'sideEffects': {'newlyCriticalCount': 3, 'worsenedCount': 2, 'newlyNegativeFloatCount': 1},
            }),
        ])
        self.assertEqual(result['bestScenarioId'], 's1')
        row = result['rows'][0]
        self.assertEqual(row['newlyCriticalCount'], 3)
        self.assertEqual(row['worsenedCount'], 2)
        self.assertEqual(row['newlyNegativeFloatCount'], 1)

    def test_no_control_run_confidence_supplied_never_suppresses_a_genuine_best(self):
        # Backward compatibility — omitting the new argument entirely
        # (existing callers) must behave exactly as before this fix.
        result = compare_recovery_scenarios([
            _scenario_summary('s1', 'Genuine Improvement', 'v1', {'recoveryDays': 4, 'available': True}),
        ])
        self.assertEqual(result['bestScenarioId'], 's1')
        self.assertFalse(result['recommendationsSuppressed'])
        self.assertIsNone(result['overallControlRunConfidence'])

    def test_remaining_contractual_delay_computed_against_contractual_date_not_control(self):
        result = compare_recovery_scenarios(
            [_scenario_summary('s1', 'A', 'v1', {'scenarioForecastFinish': '2026-10-15', 'available': True})],
            contractual_completion_date=date(2026, 9, 30),
        )
        self.assertEqual(result['rows'][0]['remainingContractualDelayDays'], 15)

    def test_imported_forecast_finish_is_a_shared_fact_not_per_scenario(self):
        result = compare_recovery_scenarios(
            [_scenario_summary('s1', 'A', 'v1', {}), _scenario_summary('s2', 'B', 'v1', {})],
            imported_project_finish=date(2026, 10, 30),
        )
        self.assertTrue(all(r['importedForecastFinish'] == '2026-10-30' for r in result['rows']))
