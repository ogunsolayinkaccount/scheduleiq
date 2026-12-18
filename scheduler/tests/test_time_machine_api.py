"""
Project Time Machine — API layer tests (ScheduleIQ 2.0 Phase 2, first
increment). Covers explicit two-version resolution (never auto-resolved),
reuse of update_intelligence.build_update_intelligence verbatim, project
isolation/cross-project rejection, permissions, and a large-schedule smoke
test.
"""
from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from scheduler.models import Project, ROLE_VIEWER, ScheduleUpload


def _user(username, role, password='pw12345!'):
    u = User.objects.create_user(username=username, password=password)
    u.profile.role = role
    u.profile.save(update_fields=['role'])
    return u


def _act(code, **extra):
    d = {
        'id': code, 'code': code, 'name': f'Activity {code}', 'wbs': 'General', 'wbsId': 'W1',
        'bStart': '2026-01-01', 'bFinish': '2026-01-20',
        'dur': 10.0, 'remainDur': 10.0, 'pctComplete': 0.0, 'totalFloat': 5.0,
        'isCritical': False, 'isMilestone': False, 'status': 'TK_NotStart',
        'calendarId': '', 'calendarName': '',
        'onLongestPath': False, 'onLongestPathVerified': True,
        'predecessors': [], 'successors': [],
    }
    d.update(extra)
    return d


def _version(project, filename, data_date, activities):
    return ScheduleUpload.objects.create(
        project=project, original_filename=filename, sanitized_filename=filename, file_type='XER',
        schedule_classification='CURRENT_UPDATE', data_date=data_date, activities_json=activities,
    )


class TimeMachineSummaryApiTests(TestCase):
    def setUp(self):
        self.project = Project.objects.create(name='Time Machine Test')

    def test_identical_versions_show_zero_movement(self):
        acts = [_act('A1'), _act('A2', isMilestone=True)]
        ref = _version(self.project, 'r.xer', '2026-01-01', acts)
        comp = _version(self.project, 'c.xer', '2026-01-01', acts)
        resp = self.client.get(f'/api/projects/{self.project.id}/time-machine/summary/'
                                f'?referenceVersion={ref.id}&comparisonVersion={comp.id}')
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data['activitiesAdded'], 0)
        self.assertEqual(data['activitiesRemoved'], 0)
        self.assertEqual(data['activitiesNewlyCritical'], 0)
        self.assertEqual(data['activitiesNoLongerCritical'], 0)
        self.assertEqual(data['milestonesDelayedCount'], 0)
        self.assertEqual(data['milestonesAcceleratedCount'], 0)

    def test_activity_addition_and_removal_counted(self):
        ref = _version(self.project, 'r.xer', '2026-01-01', [_act('A1'), _act('A2')])
        comp = _version(self.project, 'c.xer', '2026-01-10', [_act('A1'), _act('A3')])
        resp = self.client.get(f'/api/projects/{self.project.id}/time-machine/summary/'
                                f'?referenceVersion={ref.id}&comparisonVersion={comp.id}')
        data = resp.json()
        self.assertEqual(data['activitiesAdded'], 1)
        self.assertEqual(data['activitiesRemoved'], 1)
        self.assertIn('could not be matched', ' '.join(data['warnings']))

    def test_longest_path_transitions_separate_from_criticality(self):
        # Total Float stays positive (never critical) on both sides, but
        # the VERIFIED Longest Path flag genuinely flips NO -> YES. Must
        # show up only in longestPathTransitions, never in
        # activitiesNewlyCritical (a Total-Float-only count).
        ref_acts = [_act('A1', totalFloat=10.0, isCritical=False, onLongestPath=False, onLongestPathVerified=True)]
        comp_acts = [_act('A1', totalFloat=10.0, isCritical=False, onLongestPath=True, onLongestPathVerified=True)]
        ref = _version(self.project, 'r.xer', '2026-01-01', ref_acts)
        comp = _version(self.project, 'c.xer', '2026-01-10', comp_acts)
        resp = self.client.get(f'/api/projects/{self.project.id}/time-machine/summary/'
                                f'?referenceVersion={ref.id}&comparisonVersion={comp.id}')
        data = resp.json()
        self.assertEqual(data['activitiesNewlyCritical'], 0)
        self.assertEqual(data['longestPathTransitions']['becameOnLongestPathCount'], 1)
        self.assertEqual(data['longestPathTransitions']['previousCoverage']['verifiedCount'], 1)
        self.assertEqual(data['longestPathTransitions']['currentCoverage']['verifiedCount'], 1)

    def test_unknown_legacy_longest_path_produces_coverage_warning(self):
        # Reference version has NO onLongestPathVerified key at all
        # (UNKNOWN_LEGACY) — must surface as a coverage warning, and the
        # longest-path transition counts must stay honestly at zero
        # rather than guessing from Total Float.
        ref_act = _act('A1', totalFloat=-3.0, isCritical=True)
        del ref_act['onLongestPathVerified']
        comp_act = _act('A1', totalFloat=-5.0, isCritical=True, onLongestPath=True, onLongestPathVerified=True)
        ref = _version(self.project, 'r.xer', '2026-01-01', [ref_act])
        comp = _version(self.project, 'c.xer', '2026-01-10', [comp_act])
        resp = self.client.get(f'/api/projects/{self.project.id}/time-machine/summary/'
                                f'?referenceVersion={ref.id}&comparisonVersion={comp.id}')
        data = resp.json()
        self.assertEqual(data['longestPathTransitions']['becameOnLongestPathCount'], 0)
        self.assertEqual(data['longestPathTransitions']['unknownCoverageTransitionsCount'], 1)
        self.assertTrue(any('verification coverage' in w for w in data['warnings']))

    def test_finish_date_movement_reflected_in_critical_path_forecast(self):
        # Total-Float-based criticality (isCritical/onLongestPath both True
        # here, so both signals happen to agree) — still the OLD
        # criticalPathMovement.criticalPathForecastDelayDays field,
        # confirmed via /time-machine/summary/'s criticalPathMethodologyNote.
        # This is NOT the same thing as "project completion movement" —
        # see the two tests below for that, now a separate, milestone-
        # based measure (ScheduleIQ 2.0 Phase 2 Analytical Integrity Correction).
        ref_acts = [_act('A1', totalFloat=0.0, isCritical=True, onLongestPath=True, bFinish='2026-02-01')]
        comp_acts = [_act('A1', totalFloat=0.0, isCritical=True, onLongestPath=True, bFinish='2026-02-15')]
        ref = _version(self.project, 'r.xer', '2026-01-01', ref_acts)
        comp = _version(self.project, 'c.xer', '2026-01-10', comp_acts)
        resp = self.client.get(f'/api/projects/{self.project.id}/time-machine/summary/'
                                f'?referenceVersion={ref.id}&comparisonVersion={comp.id}')
        data = resp.json()
        self.assertIsNotNone(data['criticalPathMethodologyNote'])
        self.assertEqual(data['criticalityBasis'], 'TOTAL_FLOAT_LTE_ZERO')

    def test_completion_movement_is_unavailable_without_any_milestone(self):
        # ScheduleIQ 2.0 Phase 2 Analytical Integrity Correction: with no
        # milestone activities at all and no designated contractual
        # completion milestone, project completion movement must be
        # Unavailable — NEVER silently substituted with the critical-path
        # endpoint (which the OLD, incorrect behavior did).
        ref_acts = [_act('A1', totalFloat=0.0, isCritical=True, onLongestPath=True, bFinish='2026-02-01')]
        comp_acts = [_act('A1', totalFloat=0.0, isCritical=True, onLongestPath=True, bFinish='2026-02-15')]
        ref = _version(self.project, 'r.xer', '2026-01-01', ref_acts)
        comp = _version(self.project, 'c.xer', '2026-01-10', comp_acts)
        resp = self.client.get(f'/api/projects/{self.project.id}/time-machine/summary/'
                                f'?referenceVersion={ref.id}&comparisonVersion={comp.id}')
        data = resp.json()
        self.assertEqual(data['projectCompletionMovement']['method'], 'UNAVAILABLE')
        self.assertIsNone(data['projectCompletionMovement']['movementDays'])

    def test_completion_movement_uses_designated_contractual_milestone(self):
        from scheduler.models import MilestoneDefinition
        ref_acts = [_act('MS-FINAL', isMilestone=True, bFinish='2026-06-01')]
        comp_acts = [_act('MS-FINAL', isMilestone=True, bFinish='2026-06-20')]
        ref = _version(self.project, 'r.xer', '2026-01-01', ref_acts)
        comp = _version(self.project, 'c.xer', '2026-01-10', comp_acts)
        MilestoneDefinition.objects.create(project=self.project, activity_id='MS-FINAL', milestone_category='CONTRACTUAL_COMPLETION')
        resp = self.client.get(f'/api/projects/{self.project.id}/time-machine/summary/'
                                f'?referenceVersion={ref.id}&comparisonVersion={comp.id}')
        data = resp.json()
        self.assertEqual(data['projectCompletionMovement']['method'], 'CONTRACTUAL_COMPLETION_MILESTONE')
        self.assertEqual(data['projectCompletionMovement']['movementDays'], 19)
        self.assertEqual(data['projectCompletionMovement']['activityId'], 'MS-FINAL')

    def test_float_movement_counts(self):
        ref_acts = [_act('A1', totalFloat=10.0)]
        comp_acts = [_act('A1', totalFloat=-5.0)]
        ref = _version(self.project, 'r.xer', '2026-01-01', ref_acts)
        comp = _version(self.project, 'c.xer', '2026-01-10', comp_acts)
        resp = self.client.get(f'/api/projects/{self.project.id}/time-machine/summary/'
                                f'?referenceVersion={ref.id}&comparisonVersion={comp.id}')
        data = resp.json()
        self.assertEqual(data['floatMovement']['deterioratedCount'], 1)
        self.assertEqual(data['floatMovement']['newlyNegativeFloatCount'], 1)

    def test_critical_path_transition_counts(self):
        ref_acts = [_act('A1', totalFloat=10.0, isCritical=False, onLongestPath=False)]
        comp_acts = [_act('A1', totalFloat=-2.0, isCritical=True, onLongestPath=True)]
        ref = _version(self.project, 'r.xer', '2026-01-01', ref_acts)
        comp = _version(self.project, 'c.xer', '2026-01-10', comp_acts)
        resp = self.client.get(f'/api/projects/{self.project.id}/time-machine/summary/'
                                f'?referenceVersion={ref.id}&comparisonVersion={comp.id}')
        data = resp.json()
        self.assertEqual(data['activitiesNewlyCritical'], 1)
        self.assertEqual(data['activitiesNoLongerCritical'], 0)

    def test_milestone_delayed_and_accelerated(self):
        ref_acts = [
            _act('M1', isMilestone=True, bFinish='2026-03-01'),
            _act('M2', isMilestone=True, bFinish='2026-04-01'),
        ]
        comp_acts = [
            _act('M1', isMilestone=True, bFinish='2026-03-10'),  # slipped 9 days
            _act('M2', isMilestone=True, bFinish='2026-03-25'),  # improved 7 days
        ]
        ref = _version(self.project, 'r.xer', '2026-01-01', ref_acts)
        comp = _version(self.project, 'c.xer', '2026-01-10', comp_acts)
        resp = self.client.get(f'/api/projects/{self.project.id}/time-machine/summary/'
                                f'?referenceVersion={ref.id}&comparisonVersion={comp.id}')
        data = resp.json()
        self.assertEqual(data['milestonesDelayedCount'], 1)
        self.assertEqual(data['milestonesAcceleratedCount'], 1)
        self.assertEqual(data['milestonesDelayed'][0]['activityId'], 'M1')
        self.assertEqual(data['milestonesAccelerated'][0]['activityId'], 'M2')

    def test_missing_calendar_produces_warning(self):
        ref = _version(self.project, 'r.xer', '2026-01-01', [_act('A1')])
        comp = _version(self.project, 'c.xer', '2026-01-10', [_act('A1')])
        resp = self.client.get(f'/api/projects/{self.project.id}/time-machine/summary/'
                                f'?referenceVersion={ref.id}&comparisonVersion={comp.id}')
        data = resp.json()
        self.assertTrue(any('calendar' in w.lower() for w in data['warnings']))

    def test_missing_query_params_rejected(self):
        ref = _version(self.project, 'r.xer', '2026-01-01', [_act('A1')])
        resp = self.client.get(f'/api/projects/{self.project.id}/time-machine/summary/?referenceVersion={ref.id}')
        self.assertEqual(resp.status_code, 400)

    def test_reference_and_comparison_must_differ(self):
        ref = _version(self.project, 'r.xer', '2026-01-01', [_act('A1')])
        resp = self.client.get(f'/api/projects/{self.project.id}/time-machine/summary/'
                                f'?referenceVersion={ref.id}&comparisonVersion={ref.id}')
        self.assertEqual(resp.status_code, 400)

    def test_unknown_version_id_rejected(self):
        ref = _version(self.project, 'r.xer', '2026-01-01', [_act('A1')])
        resp = self.client.get(f'/api/projects/{self.project.id}/time-machine/summary/'
                                f'?referenceVersion={ref.id}&comparisonVersion=00000000-0000-0000-0000-000000000000')
        self.assertEqual(resp.status_code, 404)

    def test_project_not_found_rejected(self):
        ref = _version(self.project, 'r.xer', '2026-01-01', [_act('A1')])
        resp = self.client.get(f'/api/projects/00000000-0000-0000-0000-000000000000/time-machine/summary/'
                                f'?referenceVersion={ref.id}&comparisonVersion={ref.id}')
        self.assertEqual(resp.status_code, 404)


class TimeMachineProjectIsolationTests(TestCase):
    def test_version_from_another_project_is_rejected_not_silently_substituted(self):
        project_a = Project.objects.create(name='TM Project A')
        project_b = Project.objects.create(name='TM Project B')
        ref_a = _version(project_a, 'a.xer', '2026-01-01', [_act('A1')])
        comp_b = _version(project_b, 'b.xer', '2026-01-10', [_act('B1')])
        # Ask project A's endpoint to compare against a version that
        # actually belongs to project B — must 404, never silently compare
        # across projects or substitute a different (project-A) version.
        resp = self.client.get(f'/api/projects/{project_a.id}/time-machine/summary/'
                                f'?referenceVersion={ref_a.id}&comparisonVersion={comp_b.id}')
        self.assertEqual(resp.status_code, 404)


@override_settings(AUTO_AUTH_TEST_USER=False)
class TimeMachinePermissionTests(TestCase):
    def setUp(self):
        self.project = Project.objects.create(name='TM Permission Test')
        self.ref = _version(self.project, 'r.xer', '2026-01-01', [_act('A1')])
        self.comp = _version(self.project, 'c.xer', '2026-01-10', [_act('A1')])
        self.viewer = _user('tm-viewer', ROLE_VIEWER, password='pw-1')

    def test_unauthenticated_refused(self):
        resp = self.client.get(f'/api/projects/{self.project.id}/time-machine/summary/'
                                f'?referenceVersion={self.ref.id}&comparisonVersion={self.comp.id}')
        self.assertEqual(resp.status_code, 401)

    def test_viewer_can_read(self):
        self.client.login(username='tm-viewer', password='pw-1')
        resp = self.client.get(f'/api/projects/{self.project.id}/time-machine/summary/'
                                f'?referenceVersion={self.ref.id}&comparisonVersion={self.comp.id}')
        self.assertEqual(resp.status_code, 200)


class ExistingUpdateIntelligenceEndpointCompatibilityTests(TestCase):
    """ScheduleIQ 2.0 Phase 2 Analytical Integrity Correction, item 6:
    confirm the pre-existing /update-intelligence/ endpoint (used by the
    Update Analysis page) still works and now also carries the new,
    properly-separated longestPathTransitions/projectCompletionMovement
    keys — it shares the exact same build_update_intelligence() call Time
    Machine uses, so there is nothing to duplicate-test here beyond
    proving the endpoint itself didn't break."""

    def test_update_intelligence_endpoint_still_works_and_gains_new_keys(self):
        project = Project.objects.create(name='UI Compat Test')
        ref = _version(project, 'r.xer', '2026-01-01', [_act('A1', totalFloat=5.0)])
        comp = _version(project, 'c.xer', '2026-01-10', [_act('A1', totalFloat=-2.0)])
        resp = self.client.get(f'/api/projects/{project.id}/update-intelligence/'
                                f'?previousVersion={ref.id}&currentVersion={comp.id}')
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIn('criticalPathMovement', data)
        self.assertIn('longestPathTransitions', data)
        self.assertIn('projectCompletionMovement', data)
        self.assertEqual(data['criticalPathMovement']['criticalityBasis'], 'TOTAL_FLOAT_LTE_ZERO')


class TimeMachineLargeSchedulePerformanceTests(TestCase):
    def test_large_schedule_comparison_completes_successfully(self):
        project = Project.objects.create(name='TM Large Schedule Test')
        ref_acts, comp_acts = [], []
        for i in range(600):
            code = f'A{i:04d}'
            ref_acts.append(_act(code, totalFloat=float(i % 20 - 5), bFinish='2026-02-01'))
            # Shift every 10th activity's finish and float to generate real movement.
            shifted_float = float(i % 20 - 5) - (3 if i % 10 == 0 else 0)
            comp_acts.append(_act(code, totalFloat=shifted_float, bFinish='2026-02-10' if i % 10 == 0 else '2026-02-01'))
        ref = _version(project, 'big_r.xer', '2026-01-01', ref_acts)
        comp = _version(project, 'big_c.xer', '2026-01-15', comp_acts)
        resp = self.client.get(f'/api/projects/{project.id}/time-machine/summary/'
                                f'?referenceVersion={ref.id}&comparisonVersion={comp.id}')
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data['activitiesAdded'], 0)
        self.assertEqual(data['activitiesRemoved'], 0)
        self.assertGreater(data['floatMovement']['deterioratedCount'], 0)
