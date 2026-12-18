from datetime import date

from django.test import SimpleTestCase

from scheduler.quality_engine import assess_quality, _CHECK_WEIGHTS
from scheduler.status_engine import ThresholdValues
from .fixtures import make_activity

DD = date(2026, 6, 1)


class EmptyAndSingleActivityTests(SimpleTestCase):
    def test_empty_schedule_does_not_crash_and_scores_perfect(self):
        result = assess_quality([], DD)
        self.assertEqual(result['activity_count'], 0)
        self.assertEqual(result['overall_score'], 100.0)
        self.assertEqual(result['circular_logic_count'], 0)
        self.assertEqual(result['findings'], [])

    def test_single_activity_with_no_relationships_flags_open_ends(self):
        acts = [make_activity('A1', predecessors=[], successors=[])]
        result = assess_quality(acts, DD)
        self.assertTrue(result['checks']['open_ends']['flag'])
        self.assertEqual(result['checks']['open_ends']['pct'], 100.0)
        self.assertLess(result['overall_score'], 100.0)


class OpenEndsTests(SimpleTestCase):
    def test_missing_predecessors_and_successors_counted(self):
        acts = [
            make_activity('A1', predecessors=[], successors=[{'actId': 'A2', 'relType': 'FS', 'lagDays': 0}]),
            make_activity('A2', predecessors=[{'actId': 'A1', 'relType': 'FS', 'lagDays': 0}], successors=[]),
        ]
        result = assess_quality(acts, DD)
        oe = result['checks']['open_ends']
        # A1 has no predecessor, A2 has no successor — both are legitimate
        # chain ends, not "missing logic", but the check counts them
        # structurally (it only forgives milestone start/end nodes).
        self.assertEqual(oe['no_predecessors'], 1)
        self.assertEqual(oe['no_successors'], 1)

    def test_start_and_end_milestones_are_not_penalized_as_open_ends(self):
        acts = [
            make_activity('M1', is_milestone=True, dur=0, predecessors=[], successors=[{'actId': 'A1', 'relType': 'FS', 'lagDays': 0}]),
            make_activity('A1', predecessors=[{'actId': 'M1', 'relType': 'FS', 'lagDays': 0}], successors=[{'actId': 'M2', 'relType': 'FS', 'lagDays': 0}]),
            make_activity('M2', is_milestone=True, dur=0, predecessors=[{'actId': 'A1', 'relType': 'FS', 'lagDays': 0}], successors=[]),
        ]
        result = assess_quality(acts, DD)
        # Only the milestones are open-ended, and both are forgiven — the
        # single real activity (A1) is fully linked, so open ends should be 0.
        self.assertEqual(result['checks']['open_ends']['count'], 0)


class NegativeFloatAndCriticalTests(SimpleTestCase):
    def test_negative_float_flagged_and_reported_in_findings(self):
        acts = [make_activity(f'A{i}', total_float=-5.0, pct_complete=20.0) for i in range(5)]
        result = assess_quality(acts, DD)
        nf = result['checks']['negative_float']
        self.assertEqual(nf['count'], 5)
        self.assertEqual(nf['min_float_days'], -5.0)
        self.assertTrue(any(f['check'] == 'Negative Float' for f in result['findings']))

    def test_positive_float_within_range_not_flagged(self):
        acts = [make_activity(f'A{i}', total_float=5.0, pct_complete=20.0) for i in range(5)]
        result = assess_quality(acts, DD)
        self.assertEqual(result['checks']['negative_float']['count'], 0)
        self.assertFalse(result['checks']['negative_float']['flag'])

    def test_completed_activities_excluded_from_negative_float_check(self):
        acts = [make_activity('A1', total_float=-20.0, pct_complete=100.0)]
        result = assess_quality(acts, DD)
        self.assertEqual(result['checks']['negative_float']['count'], 0)

    def test_high_float_outliers_flagged(self):
        acts = [make_activity(f'A{i}', total_float=60.0, pct_complete=10.0) for i in range(10)]
        result = assess_quality(acts, DD, ThresholdValues(max_high_float_pct=5.0))
        self.assertTrue(result['checks']['high_float']['flag'])
        self.assertEqual(result['checks']['high_float']['count'], 10)


class DurationTests(SimpleTestCase):
    def test_unusually_long_duration_flagged(self):
        acts = [make_activity(f'A{i}', dur=45.0) for i in range(5)]
        result = assess_quality(acts, DD)
        dur = result['checks']['durations']
        self.assertEqual(dur['long_duration_count'], 5)
        self.assertTrue(dur['flag'])

    def test_zero_duration_non_milestone_flagged_as_no_duration(self):
        acts = [make_activity('A1', dur=0.0, is_milestone=False)]
        result = assess_quality(acts, DD)
        self.assertEqual(result['checks']['durations']['no_duration_count'], 1)
        self.assertEqual(result['checks']['durations']['severity'], 'RED')

    def test_milestones_excluded_from_duration_checks(self):
        acts = [make_activity('M1', is_milestone=True, dur=0.0)]
        result = assess_quality(acts, DD)
        self.assertEqual(result['checks']['durations']['no_duration_count'], 0)


class LagAndConstraintTests(SimpleTestCase):
    def test_negative_lag_flagged_as_red(self):
        acts = [
            make_activity('A1'),
            make_activity('A2', predecessors=[{'actId': 'A1', 'relType': 'FS', 'lagDays': -3}]),
        ]
        result = assess_quality(acts, DD)
        lags = result['checks']['lags']
        self.assertEqual(lags['negative_lag_count'], 1)
        self.assertEqual(lags['severity'], 'RED')

    def test_hard_constraint_flagged(self):
        acts = [make_activity(f'A{i}', constraintType='CS_MANDSTART') for i in range(3)]
        result = assess_quality(acts, DD)
        con = result['checks']['constraints']
        self.assertEqual(con['hard_constrained'], 3)
        self.assertEqual(con['severity'], 'RED')


class CircularLogicTests(SimpleTestCase):
    def test_circular_logic_detected(self):
        acts = [
            make_activity('A1', predecessors=[{'actId': 'A2', 'relType': 'FS', 'lagDays': 0}]),
            make_activity('A2', predecessors=[{'actId': 'A1', 'relType': 'FS', 'lagDays': 0}]),
        ]
        result = assess_quality(acts, DD)
        self.assertEqual(result['circular_logic_count'], 2)
        self.assertTrue(any(f['check'] == 'Circular Logic' for f in result['findings']))
        # Circular logic is an automatic full 25-point deduction regardless of
        # every other check passing.
        self.assertLessEqual(result['overall_score'], 75.0)

    def test_no_circular_logic_in_a_normal_chain(self):
        acts = [
            make_activity('A1', predecessors=[]),
            make_activity('A2', predecessors=[{'actId': 'A1', 'relType': 'FS', 'lagDays': 0}]),
            make_activity('A3', predecessors=[{'actId': 'A2', 'relType': 'FS', 'lagDays': 0}]),
        ]
        result = assess_quality(acts, DD)
        self.assertEqual(result['circular_logic_count'], 0)


class OutOfSequenceAndInvalidActualsTests(SimpleTestCase):
    def test_out_of_sequence_progress_flagged(self):
        acts = [
            make_activity('A1', pct_complete=0.0),  # predecessor still incomplete
            make_activity('A2', predecessors=[{'actId': 'A1', 'relType': 'FS', 'lagDays': 0}], start='2026-05-01'),
        ]
        result = assess_quality(acts, DD)
        self.assertEqual(result['checks']['out_of_sequence']['count'], 1)

    def test_invalid_actual_dates_after_data_date_flagged(self):
        acts = [make_activity('A1', start='2026-07-01')]  # after DD of 2026-06-01
        result = assess_quality(acts, DD)
        ia = result['checks']['invalid_actuals']
        self.assertEqual(ia['count'], 1)
        self.assertIn('A1', ia['activity_ids'])


class OverallScoreTests(SimpleTestCase):
    def test_healthy_schedule_scores_high(self):
        acts = [
            make_activity('A1', predecessors=[], successors=[{'actId': 'A2', 'relType': 'FS', 'lagDays': 0}],
                           total_float=10.0, dur=5.0, pct_complete=100.0,
                           b_start='2026-01-01', b_finish='2026-01-06'),
            make_activity('A2', predecessors=[{'actId': 'A1', 'relType': 'FS', 'lagDays': 0}], successors=[],
                           total_float=10.0, dur=5.0, pct_complete=0.0,
                           b_start='2026-06-10', b_finish='2026-06-15'),
        ]
        result = assess_quality(acts, DD)
        self.assertGreaterEqual(result['overall_score'], 85.0)

    def test_score_never_negative(self):
        # Stack every possible red flag onto a tiny schedule.
        acts = [
            make_activity('A1', predecessors=[{'actId': 'A2', 'relType': 'FS', 'lagDays': -5}],
                           total_float=-30.0, dur=0.0, constraintType='CS_MANDSTART'),
            make_activity('A2', predecessors=[{'actId': 'A1', 'relType': 'FS', 'lagDays': 0}],
                           total_float=-30.0, dur=0.0, constraintType='CS_MANDSTART'),
        ]
        result = assess_quality(acts, DD)
        self.assertGreaterEqual(result['overall_score'], 0.0)


# ─── ScheduleIQ 2.0 Phase 1 additions ──────────────────────────────────────

class WbsIntegrityTests(SimpleTestCase):
    def test_missing_wbs_flagged(self):
        acts = [make_activity('A1', wbs=''), make_activity('A2', wbs='General')]
        result = assess_quality(acts, DD)
        check = result['checks']['wbs_integrity']
        self.assertTrue(check['flag'])
        self.assertEqual(check['count'], 1)
        self.assertIn('A1', check['activity_ids'])

    def test_fully_assigned_wbs_not_flagged(self):
        acts = [make_activity('A1'), make_activity('A2')]
        result = assess_quality(acts, DD)
        self.assertFalse(result['checks']['wbs_integrity']['flag'])


class CalendarIntegrityTests(SimpleTestCase):
    def test_missing_calendar_flagged(self):
        acts = [
            make_activity('A1', calendarId='', calendarName=''),
            make_activity('A2', calendarId='CAL1', calendarName='5 Day Workweek'),
        ]
        result = assess_quality(acts, DD)
        check = result['checks']['calendar_integrity']
        self.assertTrue(check['flag'])
        self.assertEqual(check['count'], 1)
        self.assertIn('A1', check['activity_ids'])

    def test_milestones_excluded_from_calendar_check(self):
        acts = [make_activity('M1', is_milestone=True, calendarId='', calendarName='')]
        result = assess_quality(acts, DD)
        self.assertFalse(result['checks']['calendar_integrity']['flag'])


class LongestPathProvenanceTests(SimpleTestCase):
    def test_verified_yes_no_not_flagged(self):
        acts = [
            make_activity('A1', onLongestPathVerified=True, onLongestPath=True),
            make_activity('A2', onLongestPathVerified=True, onLongestPath=False),
        ]
        result = assess_quality(acts, DD)
        check = result['checks']['longest_path_provenance']
        self.assertFalse(check['flag'])
        self.assertEqual(check['verified_count'], 2)

    def test_legacy_import_with_no_verification_key_is_unknown_legacy_not_unavailable(self):
        acts = [make_activity('A1'), make_activity('A2')]  # no onLongestPathVerified key at all
        result = assess_quality(acts, DD)
        check = result['checks']['longest_path_provenance']
        self.assertTrue(check['flag'])
        self.assertEqual(check['unknown_legacy_count'], 2)
        self.assertEqual(check['unavailable_count'], 0)
        self.assertEqual(check['severity'], 'YELLOW')

    def test_source_file_without_the_flag_counted_as_unavailable(self):
        acts = [make_activity('A1', onLongestPathVerified=False)]
        result = assess_quality(acts, DD)
        check = result['checks']['longest_path_provenance']
        self.assertEqual(check['unavailable_count'], 1)
        self.assertEqual(check['unknown_legacy_count'], 0)

    def test_never_rises_above_yellow(self):
        acts = [make_activity('A1'), make_activity('A2')]
        result = assess_quality(acts, DD)
        self.assertIn(result['checks']['longest_path_provenance']['severity'], ('OK', 'YELLOW'))

    def test_empty_schedule_does_not_falsely_report_one_unavailable_activity(self):
        result = assess_quality([], DD)
        check = result['checks']['longest_path_provenance']
        self.assertFalse(check['flag'])
        self.assertEqual(check['unavailable_count'], 0)
        self.assertEqual(check['unknown_legacy_count'], 0)


class RelationshipIntegrityTests(SimpleTestCase):
    def test_dangling_predecessor_reference_flagged(self):
        acts = [make_activity('A1', predecessors=[{'actId': 'GHOST', 'relType': 'FS', 'lagDays': 0}])]
        result = assess_quality(acts, DD)
        check = result['checks']['relationship_integrity']
        self.assertTrue(check['flag'])
        self.assertEqual(check['count'], 1)
        self.assertIn('A1', check['activity_ids'])

    def test_resolved_relationship_not_flagged(self):
        acts = [
            make_activity('A1', successors=[{'actId': 'A2', 'relType': 'FS', 'lagDays': 0}]),
            make_activity('A2', predecessors=[{'actId': 'A1', 'relType': 'FS', 'lagDays': 0}]),
        ]
        result = assess_quality(acts, DD)
        self.assertFalse(result['checks']['relationship_integrity']['flag'])


class CriticalPathDiscontinuitiesPlaceholderTests(SimpleTestCase):
    def test_deferred_check_reported_but_not_implemented(self):
        acts = [make_activity('A1')]
        result = assess_quality(acts, DD)
        self.assertFalse(result['checks']['critical_path_discontinuities']['implemented'])
        matches = [f for f in result['findings'] if f['check'] == 'Critical Path Discontinuities']
        self.assertEqual(len(matches), 1)
        self.assertTrue(matches[0]['notImplemented'])

    def test_empty_schedule_has_no_deferred_check_finding(self):
        result = assess_quality([], DD)
        self.assertEqual(result['findings'], [])


class NewChecksExcludedFromScoreWeightsTests(SimpleTestCase):
    """The existing overall_score formula is left exactly as it was — the
    four Phase 1 checks (plus the deferred placeholder) are new findings
    on the dashboard, not yet a change to a score every existing caller
    already reads."""
    def test_new_checks_not_in_score_weights(self):
        for key in ('wbs_integrity', 'calendar_integrity', 'longest_path_provenance',
                    'relationship_integrity', 'critical_path_discontinuities'):
            self.assertNotIn(key, _CHECK_WEIGHTS)


class EvidenceIdsOnExistingChecksTests(SimpleTestCase):
    """New in this increment: existing checks now also return affected
    activity IDs, not just counts/percentages — needed for the Schedule
    Quality Gate dashboard's 'affected activities' column."""
    def test_open_ends_reports_affected_ids(self):
        acts = [make_activity('A1', predecessors=[], successors=[])]
        result = assess_quality(acts, DD)
        oe = result['checks']['open_ends']
        self.assertIn('A1', oe['no_predecessor_ids'])
        self.assertIn('A1', oe['no_successor_ids'])

    def test_negative_float_reports_affected_ids(self):
        acts = [make_activity('A1', total_float=-5.0)]
        result = assess_quality(acts, DD)
        self.assertIn('A1', result['checks']['negative_float']['activity_ids'])

    def test_hard_constraint_reports_affected_ids(self):
        acts = [make_activity('A1', constraintType='CS_MANDSTART')]
        result = assess_quality(acts, DD)
        self.assertIn('A1', result['checks']['constraints']['hard_constrained_ids'])


class ActIdNamespaceRegressionTests(SimpleTestCase):
    """Real P6/MSP imports record each predecessor/successor's `actId` as
    the raw internal id (P6 task_id, or MSP's `{proj}-{uid}`), which is a
    DIFFERENT string from the human-readable Activity Code. Every fixture
    above sets code == id, which would hide a check that accidentally
    keys its lookup by Code instead of id — these tests use code != id
    deliberately, to prove circular_logic, out_of_sequence, and
    relationship_integrity actually resolve relationships correctly on
    real-shaped data, not just on fixtures where the distinction never
    mattered. (Caught live against a real P6 schedule, where circular_logic
    and out_of_sequence had both been silently inert in production.)"""

    def _act_with_distinct_code_and_id(self, raw_id, code, **extra):
        a = make_activity(code, **extra)
        a['id'] = raw_id
        a['code'] = code
        return a

    def test_circular_logic_detected_when_actid_is_the_raw_id_not_the_code(self):
        acts = [
            self._act_with_distinct_code_and_id('100', 'A1010', predecessors=[{'actId': '200', 'relType': 'FS', 'lagDays': 0}]),
            self._act_with_distinct_code_and_id('200', 'A1020', predecessors=[{'actId': '100', 'relType': 'FS', 'lagDays': 0}]),
        ]
        result = assess_quality(acts, DD)
        self.assertGreater(result['circular_logic_count'], 0)

    def test_circular_logic_not_falsely_detected_on_a_normal_chain_with_distinct_ids(self):
        acts = [
            self._act_with_distinct_code_and_id('100', 'A1010', successors=[{'actId': '200', 'relType': 'FS', 'lagDays': 0}]),
            self._act_with_distinct_code_and_id('200', 'A1020', predecessors=[{'actId': '100', 'relType': 'FS', 'lagDays': 0}]),
        ]
        result = assess_quality(acts, DD)
        self.assertEqual(result['circular_logic_count'], 0)

    def test_out_of_sequence_detected_when_actid_is_the_raw_id_not_the_code(self):
        acts = [
            self._act_with_distinct_code_and_id('100', 'A1010', pct_complete=0.0),  # predecessor, not yet complete
            self._act_with_distinct_code_and_id(
                '200', 'A1020', predecessors=[{'actId': '100', 'relType': 'FS', 'lagDays': 0}], start='2026-05-01',
            ),  # successor already started
        ]
        result = assess_quality(acts, DD)
        self.assertGreater(result['checks']['out_of_sequence']['count'], 0)
        self.assertIn('A1020', result['checks']['out_of_sequence']['activity_ids'])

    def test_dangling_relationship_resolved_correctly_when_actid_is_the_raw_id(self):
        acts = [
            self._act_with_distinct_code_and_id('100', 'A1010', successors=[{'actId': '200', 'relType': 'FS', 'lagDays': 0}]),
            self._act_with_distinct_code_and_id('200', 'A1020', predecessors=[{'actId': '100', 'relType': 'FS', 'lagDays': 0}]),
        ]
        result = assess_quality(acts, DD)
        self.assertFalse(result['checks']['relationship_integrity']['flag'])

    def test_dangling_relationship_still_detected_when_actid_is_the_raw_id(self):
        acts = [
            self._act_with_distinct_code_and_id('100', 'A1010', predecessors=[{'actId': 'GHOST-999', 'relType': 'FS', 'lagDays': 0}]),
        ]
        result = assess_quality(acts, DD)
        check = result['checks']['relationship_integrity']
        self.assertTrue(check['flag'])
        self.assertIn('A1010', check['activity_ids'])  # display uses the human-readable Code
