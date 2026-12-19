"""
Project Time Machine — multi-version historical analysis engine tests
(ScheduleIQ 2.0 Phase 2C, first increment).
"""
from django.test import SimpleTestCase

from scheduler import time_machine_history as tmh
from .fixtures import make_activity


def _v(version_id, label, data_date, activities):
    return {'versionId': version_id, 'versionLabel': label, 'dataDate': data_date, 'activities': activities}


class VersionTrendTests(SimpleTestCase):
    def test_per_version_snapshot_counts(self):
        versions = [
            _v('v1', 'Update 1', '2026-01-01', [make_activity('A1', total_float=5.0), make_activity('A2', total_float=-2.0)]),
            _v('v2', 'Update 2', '2026-02-01', [make_activity('A1', total_float=-1.0), make_activity('A2', total_float=-2.0)]),
        ]
        result = tmh.build_version_trend(versions)
        self.assertEqual(result['points'][0]['criticalCount'], 1)   # A2 only
        self.assertEqual(result['points'][1]['criticalCount'], 2)   # A1 now critical too
        self.assertEqual(result['points'][0]['negativeFloatCount'], 1)
        self.assertEqual(result['criticalityBasis'], 'TOTAL_FLOAT_LTE_ZERO')

    def test_step_never_compares_non_adjacent_versions(self):
        versions = [
            _v('v1', 'U1', '2026-01-01', [make_activity('A1', total_float=10.0)]),
            _v('v2', 'U2', '2026-02-01', [make_activity('A1', total_float=10.0)]),
            _v('v3', 'U3', '2026-03-01', [make_activity('A1', total_float=-5.0)]),
        ]
        result = tmh.build_version_trend(versions)
        self.assertEqual(len(result['steps']), 2)
        self.assertEqual(result['steps'][0]['newlyCritical'], 0)  # v1->v2: unchanged
        self.assertEqual(result['steps'][1]['newlyCritical'], 1)  # v2->v3: became critical
        self.assertEqual(result['steps'][0]['fromVersionId'], 'v1')
        self.assertEqual(result['steps'][0]['toVersionId'], 'v2')

    def test_added_and_removed_counted_per_step(self):
        versions = [
            _v('v1', 'U1', '2026-01-01', [make_activity('A1'), make_activity('A2')]),
            _v('v2', 'U2', '2026-02-01', [make_activity('A1'), make_activity('A3')]),
        ]
        result = tmh.build_version_trend(versions)
        self.assertEqual(result['steps'][0]['activitiesAdded'], 1)
        self.assertEqual(result['steps'][0]['activitiesRemoved'], 1)

    def test_longest_path_transitions_never_counted_when_unverified(self):
        # A1 lacks onLongestPathVerified entirely on both sides (UNKNOWN_LEGACY) —
        # must never register as becameOnLongestPath despite Total Float moving.
        versions = [
            _v('v1', 'U1', '2026-01-01', [make_activity('A1', total_float=10.0)]),
            _v('v2', 'U2', '2026-02-01', [make_activity('A1', total_float=-5.0)]),
        ]
        result = tmh.build_version_trend(versions)
        self.assertEqual(result['steps'][0]['becameOnLongestPath'], 0)
        self.assertEqual(result['steps'][0]['bothSidesVerifiedLongestPathCount'], 0)

    def test_longest_path_transition_counted_only_when_both_sides_verified(self):
        versions = [
            _v('v1', 'U1', '2026-01-01', [make_activity('A1', onLongestPath=False, onLongestPathVerified=True)]),
            _v('v2', 'U2', '2026-02-01', [make_activity('A1', onLongestPath=True, onLongestPathVerified=True)]),
        ]
        result = tmh.build_version_trend(versions)
        self.assertEqual(result['steps'][0]['becameOnLongestPath'], 1)
        self.assertEqual(result['steps'][0]['bothSidesVerifiedLongestPathCount'], 1)

    def test_wbs_filter_scopes_the_whole_trend(self):
        versions = [
            _v('v1', 'U1', '2026-01-01', [make_activity('A1', wbs='Foundations', total_float=-1.0), make_activity('A2', wbs='Electrical', total_float=-1.0)]),
        ]
        result = tmh.build_version_trend(versions, wbs='Foundations')
        self.assertEqual(result['points'][0]['totalActivityCount'], 1)
        self.assertEqual(result['points'][0]['criticalCount'], 1)

    def test_single_version_produces_no_steps(self):
        versions = [_v('v1', 'U1', '2026-01-01', [make_activity('A1')])]
        result = tmh.build_version_trend(versions)
        self.assertEqual(result['steps'], [])
        self.assertEqual(len(result['points']), 1)


class MilestoneHistoryTests(SimpleTestCase):
    def test_present_and_absent_rows(self):
        versions = [
            _v('v1', 'U1', '2026-01-01', [make_activity('MS1', is_milestone=True, b_finish='2026-06-01')]),
            _v('v2', 'U2', '2026-02-01', []),  # milestone removed this update
        ]
        result = tmh.build_milestone_history(versions, ['MS1'])
        rows = result['milestones'][0]['rows']
        self.assertTrue(rows[0]['present'])
        self.assertFalse(rows[1]['present'])
        self.assertIsNone(rows[1]['finish'])  # never inferred

    def test_baseline_variance_and_movement_from_previous(self):
        baseline = [make_activity('MS1', is_milestone=True, b_finish='2026-05-01')]
        versions = [
            _v('v1', 'U1', '2026-01-01', [make_activity('MS1', is_milestone=True, b_finish='2026-05-10')]),
            _v('v2', 'U2', '2026-02-01', [make_activity('MS1', is_milestone=True, b_finish='2026-05-20')]),
        ]
        result = tmh.build_milestone_history(versions, ['MS1'], baseline_activities=baseline)
        rows = result['milestones'][0]['rows']
        self.assertEqual(rows[0]['baselineVarianceDays'], 9)
        self.assertEqual(rows[1]['baselineVarianceDays'], 19)
        self.assertEqual(rows[1]['movementFromPreviousDays'], 10)

    def test_no_baseline_means_variance_is_none_not_zero(self):
        versions = [_v('v1', 'U1', '2026-01-01', [make_activity('MS1', is_milestone=True, b_finish='2026-05-01')])]
        result = tmh.build_milestone_history(versions, ['MS1'])
        self.assertIsNone(result['milestones'][0]['rows'][0]['baselineVarianceDays'])
        self.assertFalse(result['milestones'][0]['hasBaseline'])

    def test_peak_delay_current_delay_and_latest_recovery(self):
        baseline = [make_activity('MS1', is_milestone=True, b_finish='2026-01-01')]
        versions = [
            _v('v1', 'U1', '2026-01-01', [make_activity('MS1', is_milestone=True, b_finish='2026-01-23')]),  # +22
            _v('v2', 'U2', '2026-02-01', [make_activity('MS1', is_milestone=True, b_finish='2026-01-31')]),  # +30 (peak)
            _v('v3', 'U3', '2026-03-01', [make_activity('MS1', is_milestone=True, b_finish='2026-01-24')]),  # +23, recovered 7d from peak
        ]
        result = tmh.build_milestone_history(versions, ['MS1'], baseline_activities=baseline)
        m = result['milestones'][0]
        self.assertEqual(m['peakDelayDays'], 30)
        self.assertEqual(m['currentDelayDays'], 23)
        self.assertEqual(m['latestRecoveryDays'], 7)

    def test_multiple_milestones_requested_at_once(self):
        versions = [_v('v1', 'U1', '2026-01-01', [
            make_activity('MS1', is_milestone=True, b_finish='2026-05-01'),
            make_activity('MS2', is_milestone=True, b_finish='2026-06-01'),
        ])]
        result = tmh.build_milestone_history(versions, ['MS1', 'MS2'])
        self.assertEqual(len(result['milestones']), 2)
        self.assertEqual({m['activityId'] for m in result['milestones']}, {'MS1', 'MS2'})

    def test_actual_finish_only_set_when_status_is_complete(self):
        versions = [
            _v('v1', 'U1', '2026-01-01', [make_activity('MS1', is_milestone=True, status='TK_NotStart', earlyFinish='2026-06-10')]),
            _v('v2', 'U2', '2026-02-01', [make_activity('MS1', is_milestone=True, status='TK_Complete', finish='2026-06-05')]),
        ]
        result = tmh.build_milestone_history(versions, ['MS1'])
        rows = result['milestones'][0]['rows']
        self.assertIsNone(rows[0]['actualFinish'])
        self.assertEqual(rows[0]['forecastFinish'], '2026-06-10')
        self.assertEqual(rows[1]['actualFinish'], '2026-06-05')
        self.assertIsNone(rows[1]['forecastFinish'])  # never forecasts a date that already happened

    def test_absent_row_carries_null_actual_and_forecast_finish(self):
        versions = [_v('v1', 'U1', '2026-01-01', [])]
        result = tmh.build_milestone_history(versions, ['MS1'])
        row = result['milestones'][0]['rows'][0]
        self.assertIsNone(row['actualFinish'])
        self.assertIsNone(row['forecastFinish'])


class ActivityHistoryTests(SimpleTestCase):
    def test_full_snapshot_fields_present(self):
        versions = [_v('v1', 'U1', '2026-01-01', [make_activity('A1', total_float=-3.0, onLongestPath=True, onLongestPathVerified=True)])]
        result = tmh.build_activity_history(versions, 'A1')
        row = result['rows'][0]
        self.assertTrue(row['present'])
        self.assertEqual(row['totalFloatCriticality'], True)
        self.assertEqual(row['longestPathStatus'], 'YES')
        self.assertIn('predecessors', row)

    def test_forecast_dates_blank_once_actual_dates_exist(self):
        versions = [
            _v('v1', 'U1', '2026-01-01', [make_activity('A1', status='TK_NotStart', earlyStart='2026-03-01', earlyFinish='2026-03-10')]),
            _v('v2', 'U2', '2026-02-01', [make_activity('A1', status='TK_Complete', start='2026-03-02', finish='2026-03-09')]),
        ]
        result = tmh.build_activity_history(versions, 'A1')
        rows = result['rows']
        self.assertEqual(rows[0]['forecastStart'], '2026-03-01')
        self.assertEqual(rows[0]['forecastFinish'], '2026-03-10')
        self.assertIsNone(rows[0]['actualStart'])
        self.assertEqual(rows[1]['actualStart'], '2026-03-02')
        self.assertEqual(rows[1]['actualFinish'], '2026-03-09')
        self.assertIsNone(rows[1]['forecastStart'])
        self.assertIsNone(rows[1]['forecastFinish'])

    def test_area_field_carried_through(self):
        versions = [_v('v1', 'U1', '2026-01-01', [make_activity('A1', area='North Yard')])]
        result = tmh.build_activity_history(versions, 'A1')
        self.assertEqual(result['rows'][0]['area'], 'North Yard')

    def test_absence_never_inferred_as_completion(self):
        versions = [
            _v('v1', 'U1', '2026-01-01', [make_activity('A1')]),
            _v('v2', 'U2', '2026-02-01', []),
        ]
        result = tmh.build_activity_history(versions, 'A1')
        self.assertFalse(result['rows'][1]['present'])
        self.assertNotIn('status', result['rows'][1])  # no fabricated status

    def test_disappear_then_reappear_detected(self):
        versions = [
            _v('v1', 'U1', '2026-01-01', [make_activity('A1')]),
            _v('v2', 'U2', '2026-02-01', []),
            _v('v3', 'U3', '2026-03-01', [make_activity('A1')]),
        ]
        result = tmh.build_activity_history(versions, 'A1')
        self.assertTrue(result['everDisappeared'])
        self.assertTrue(result['reappeared'])
        self.assertEqual(result['firstAppearedIndex'], 0)

    def test_never_present_has_no_first_appeared_index(self):
        versions = [_v('v1', 'U1', '2026-01-01', [])]
        result = tmh.build_activity_history(versions, 'A1')
        self.assertIsNone(result['firstAppearedIndex'])
        self.assertFalse(result['everDisappeared'])


class SearchActivitiesTests(SimpleTestCase):
    def test_matches_id_or_name_case_insensitively(self):
        versions = [_v('v1', 'U1', '2026-01-01', [make_activity('FOUND-100', name='Foundation Pour')])]
        self.assertEqual(len(tmh.search_activities(versions, 'found')), 1)
        self.assertEqual(len(tmh.search_activities(versions, 'pour')), 1)
        self.assertEqual(len(tmh.search_activities(versions, 'nonexistent')), 0)

    def test_searches_only_the_latest_version(self):
        versions = [
            _v('v1', 'U1', '2026-01-01', [make_activity('OLD1', name='Old Only')]),
            _v('v2', 'U2', '2026-02-01', [make_activity('NEW1', name='New Only')]),
        ]
        self.assertEqual(len(tmh.search_activities(versions, 'old')), 0)
        self.assertEqual(len(tmh.search_activities(versions, 'new')), 1)

    def test_empty_query_returns_nothing(self):
        versions = [_v('v1', 'U1', '2026-01-01', [make_activity('A1')])]
        self.assertEqual(tmh.search_activities(versions, ''), [])

    def test_no_versions_returns_nothing(self):
        self.assertEqual(tmh.search_activities([], 'anything'), [])

    def test_milestones_only_excludes_non_milestone_activities(self):
        versions = [_v('v1', 'U1', '2026-01-01', [
            make_activity('MS1', name='Substation Energization', is_milestone=True),
            make_activity('A1', name='Substation Wiring', is_milestone=False),
        ])]
        results = tmh.search_activities(versions, 'substation', milestones_only=True)
        self.assertEqual([r['activityId'] for r in results], ['MS1'])

    def test_wbs_filter_narrows_search_candidates(self):
        versions = [_v('v1', 'U1', '2026-01-01', [
            make_activity('A1', name='Pour Footing', wbsId='Foundations'),
            make_activity('A2', name='Pour Slab', wbsId='Electrical'),
        ])]
        results = tmh.search_activities(versions, 'pour', wbs='Foundations')
        self.assertEqual([r['activityId'] for r in results], ['A1'])

    def test_result_rows_carry_isMilestone_flag(self):
        versions = [_v('v1', 'U1', '2026-01-01', [make_activity('MS1', name='Turnover', is_milestone=True)])]
        results = tmh.search_activities(versions, 'turnover')
        self.assertEqual(results[0]['isMilestone'], True)
