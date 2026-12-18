"""
Schedule Quality Gate — API layer tests (ScheduleIQ 2.0 Phase 1).
Covers project-scoped resolution, reuse of the existing quality_engine
checks and ThresholdProfile defaults, project isolation, and permissions.
"""
from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from scheduler.models import Project, ROLE_VIEWER, ScheduleUpload, ThresholdProfile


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
        'calendarId': 'CAL1', 'calendarName': '5 Day Workweek',
        'onLongestPath': False, 'onLongestPathVerified': True,
        'predecessors': [], 'successors': [],
    }
    d.update(extra)
    return d


class ScheduleQualityGateApiTests(TestCase):
    def setUp(self):
        self.project = Project.objects.create(name='Quality Gate Test')
        self.version = ScheduleUpload.objects.create(
            project=self.project, original_filename='q.xer', sanitized_filename='q.xer', file_type='XER',
            schedule_classification='CURRENT_UPDATE', data_date='2026-08-15',
            activities_json=[
                _act('A1', successors=[{'actId': 'A2', 'relType': 'FS', 'lagDays': 0}]),
                _act('A2', predecessors=[{'actId': 'A1', 'relType': 'FS', 'lagDays': 0}],
                     totalFloat=-5.0, isCritical=True),
                # No WBS, no calendar, no relationships, legacy longest-path (no key at all)
                _act('A3', wbs='', wbsId='', calendarId='', calendarName='', predecessors=[], successors=[]),
            ],
        )
        del self.version.activities_json[-1]['onLongestPathVerified']
        self.version.save(update_fields=['activities_json'])

    def test_returns_200_with_existing_and_new_checks(self):
        resp = self.client.get(f'/api/projects/{self.project.id}/schedule-quality-gate/')
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data['projectId'], str(self.project.id))
        self.assertTrue(data['available'])
        self.assertEqual(data['currentVersionId'], str(self.version.id))
        self.assertEqual(data['currentDataDate'], '2026-08-15')
        # Pre-existing checks still present
        self.assertIn('negative_float', data['checks'])
        self.assertIn('circular_logic', data['checks'])
        # Phase 1 additions present
        self.assertIn('wbs_integrity', data['checks'])
        self.assertIn('calendar_integrity', data['checks'])
        self.assertIn('longest_path_provenance', data['checks'])
        self.assertIn('relationship_integrity', data['checks'])
        self.assertIn('critical_path_discontinuities', data['checks'])
        self.assertFalse(data['checks']['critical_path_discontinuities']['implemented'])

    def test_negative_float_activity_is_an_affected_id_in_the_response(self):
        resp = self.client.get(f'/api/projects/{self.project.id}/schedule-quality-gate/')
        data = resp.json()
        self.assertIn('A2', data['checks']['negative_float']['activity_ids'])

    def test_legacy_activity_flagged_unknown_legacy_not_unavailable(self):
        resp = self.client.get(f'/api/projects/{self.project.id}/schedule-quality-gate/')
        data = resp.json()
        lp = data['checks']['longest_path_provenance']
        self.assertEqual(lp['unknown_legacy_count'], 1)

    def test_uses_default_threshold_profile(self):
        profile = ThresholdProfile.get_or_create_default()
        resp = self.client.get(f'/api/projects/{self.project.id}/schedule-quality-gate/')
        data = resp.json()
        self.assertEqual(data['thresholdProfileId'], str(profile.id))
        self.assertEqual(data['thresholdProfileName'], profile.name)

    def test_overall_score_field_present_and_unchanged_formula(self):
        resp = self.client.get(f'/api/projects/{self.project.id}/schedule-quality-gate/')
        data = resp.json()
        self.assertIsInstance(data['overall_score'], float)
        self.assertGreaterEqual(data['overall_score'], 0.0)
        self.assertLessEqual(data['overall_score'], 100.0)

    def test_no_schedule_version_returns_404(self):
        empty_project = Project.objects.create(name='No Versions')
        resp = self.client.get(f'/api/projects/{empty_project.id}/schedule-quality-gate/')
        self.assertEqual(resp.status_code, 404)

    def test_project_not_found_returns_404(self):
        resp = self.client.get('/api/projects/00000000-0000-0000-0000-000000000000/schedule-quality-gate/')
        self.assertEqual(resp.status_code, 404)


class ScheduleQualityGateProjectIsolationTests(TestCase):
    def test_findings_never_leak_between_projects(self):
        project_a = Project.objects.create(name='QG Project A')
        project_b = Project.objects.create(name='QG Project B')
        ScheduleUpload.objects.create(
            project=project_a, original_filename='a.xer', sanitized_filename='a.xer', file_type='XER',
            schedule_classification='CURRENT_UPDATE', data_date='2026-08-15',
            activities_json=[_act('PA1', totalFloat=-10.0, isCritical=True)],
        )
        ScheduleUpload.objects.create(
            project=project_b, original_filename='b.xer', sanitized_filename='b.xer', file_type='XER',
            schedule_classification='CURRENT_UPDATE', data_date='2026-08-15',
            activities_json=[_act('PB1', totalFloat=10.0)],
        )
        resp_a = self.client.get(f'/api/projects/{project_a.id}/schedule-quality-gate/').json()
        resp_b = self.client.get(f'/api/projects/{project_b.id}/schedule-quality-gate/').json()
        self.assertIn('PA1', resp_a['checks']['negative_float']['activity_ids'])
        self.assertEqual(resp_b['checks']['negative_float']['count'], 0)


@override_settings(AUTO_AUTH_TEST_USER=False)
class ScheduleQualityGatePermissionTests(TestCase):
    def setUp(self):
        self.project = Project.objects.create(name='QG Permission Test')
        ScheduleUpload.objects.create(
            project=self.project, original_filename='c.xer', sanitized_filename='c.xer', file_type='XER',
            schedule_classification='CURRENT_UPDATE', data_date='2026-08-15',
            activities_json=[_act('A1')],
        )
        self.viewer = _user('qg-viewer', ROLE_VIEWER, password='pw-1')

    def test_unauthenticated_refused(self):
        resp = self.client.get(f'/api/projects/{self.project.id}/schedule-quality-gate/')
        self.assertEqual(resp.status_code, 401)

    def test_viewer_can_read(self):
        self.client.login(username='qg-viewer', password='pw-1')
        resp = self.client.get(f'/api/projects/{self.project.id}/schedule-quality-gate/')
        self.assertEqual(resp.status_code, 200)
