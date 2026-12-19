"""
Historical Executive Overview tests (ScheduleIQ 2.0 Phase 2D) — pure
orchestration of existing engines, never a new calculation path.
"""
from django.test import SimpleTestCase

from scheduler.executive_overview import build_executive_overview
from scheduler.tests.fixtures import make_activity


def _v(version_id, label, data_date, activities):
    return {'versionId': version_id, 'versionLabel': label, 'dataDate': data_date, 'activities': activities}


class ExecutiveOverviewTests(SimpleTestCase):
    def test_period_and_version_count(self):
        versions = [
            _v('v1', 'U1', '2026-01-01', [make_activity('A1', total_float=5.0)]),
            _v('v2', 'U2', '2026-02-01', [make_activity('A1', total_float=-1.0)]),
            _v('v3', 'U3', '2026-03-01', [make_activity('A1', total_float=-5.0)]),
        ]
        result = build_executive_overview('Barn Project', versions, [])
        self.assertEqual(result['historicalAnalysisPeriod']['startDataDate'], '2026-01-01')
        self.assertEqual(result['historicalAnalysisPeriod']['endDataDate'], '2026-03-01')
        self.assertEqual(result['historicalAnalysisPeriod']['versionsAnalyzedCount'], 3)
        self.assertEqual(result['projectName'], 'Barn Project')

    def test_completion_indicators_reuse_whole_period_trend_not_a_second_calculation(self):
        versions = [
            _v('v1', 'U1', '2026-01-01', [make_activity('A1', total_float=5.0), make_activity('A2', total_float=5.0)]),
            _v('v2', 'U2', '2026-06-01', [make_activity('A1', total_float=-1.0), make_activity('A3', total_float=1.0)]),
        ]
        result = build_executive_overview('X', versions, [])
        # A1 became critical (5->-1); A2 removed; A3 added.
        self.assertEqual(result['completionIndicators']['netNewlyCriticalCount'], 1)
        self.assertEqual(result['completionIndicators']['netActivitiesAdded'], 1)
        self.assertEqual(result['completionIndicators']['netActivitiesRemoved'], 1)

    def test_contractual_milestones_summarized_with_peak_and_recovery(self):
        versions = [
            _v('v1', 'U1', '2026-01-01', [make_activity('MS1', is_milestone=True, b_finish='2026-06-01')]),
            _v('v2', 'U2', '2026-02-01', [make_activity('MS1', is_milestone=True, b_finish='2026-06-10')]),
        ]
        baseline = [make_activity('MS1', is_milestone=True, b_finish='2026-05-20')]
        result = build_executive_overview('X', versions, [{'activityId': 'MS1', 'activityName': 'Substation Energization'}], baseline_activities=baseline)
        self.assertEqual(result['milestoneSummary']['contractualMilestoneCount'], 1)
        m = result['milestoneSummary']['milestones'][0]
        self.assertEqual(m['activityId'], 'MS1')
        self.assertIsNotNone(m['peakDelayDays'])

    def test_no_contractual_milestones_produces_empty_summary_and_a_warning(self):
        versions = [_v('v1', 'U1', '2026-01-01', [make_activity('A1')]), _v('v2', 'U2', '2026-02-01', [make_activity('A1')])]
        result = build_executive_overview('X', versions, [])
        self.assertEqual(result['milestoneSummary']['milestones'], [])
        self.assertTrue(any('No contractual milestones' in w for w in result['dataQualityWarnings']))

    def test_relationship_and_wbs_change_summaries_reuse_schedule_logic_intelligence(self):
        versions = [
            _v('v1', 'U1', '2026-01-01', [
                make_activity('A1', wbsCode='ROOT.AREA1', successors=[{'actId': 'A2', 'relType': 'FS', 'lagDays': 0}]),
                make_activity('A2', wbsCode='ROOT.AREA1'),
            ]),
            _v('v2', 'U2', '2026-02-01', [
                make_activity('A1', wbsCode='ROOT.AREA2'),
                make_activity('A2', wbsCode='ROOT.AREA1'),
            ]),
        ]
        result = build_executive_overview('X', versions, [])
        self.assertEqual(result['relationshipChangeSummary']['removedCount'], 1)
        self.assertEqual(result['wbsChangeSummary']['activitiesMovedCount'], 1)

    def test_zero_verified_longest_path_coverage_produces_a_warning(self):
        versions = [_v('v1', 'U1', '2026-01-01', [make_activity('A1')]), _v('v2', 'U2', '2026-02-01', [make_activity('A1')])]
        result = build_executive_overview('X', versions, [])
        self.assertTrue(any('0%' in w for w in result['dataQualityWarnings']))
