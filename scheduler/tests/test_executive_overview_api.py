from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from scheduler.models import MilestoneDefinition, Project, ROLE_VIEWER, ScheduleUpload


def _user(username, role, password='pw12345!'):
    u = User.objects.create_user(username=username, password=password)
    u.profile.role = role
    u.profile.save(update_fields=['role'])
    return u


def _act(code, **extra):
    d = {'id': code, 'code': code, 'name': f'Activity {code}', 'wbs': 'General', 'wbsId': 'W1', 'wbsCode': 'ROOT.GEN',
         'totalFloat': 5.0, 'isMilestone': False, 'onLongestPath': False, 'onLongestPathVerified': False,
         'predecessors': [], 'successors': []}
    d.update(extra)
    return d


def _version(project, filename, data_date, activities):
    return ScheduleUpload.objects.create(
        project=project, original_filename=filename, sanitized_filename=filename, file_type='XER',
        schedule_classification='CURRENT_UPDATE', data_date=data_date, activities_json=activities,
    )


class ExecutiveOverviewApiTests(TestCase):
    def setUp(self):
        self.project = Project.objects.create(name='Exec Overview Test Project')
        self.user = _user('sched_exec', ROLE_VIEWER)
        self.client.force_login(self.user)

    def test_requires_at_least_two_versions(self):
        v1 = _version(self.project, 'v1.xer', '2026-01-01', [])
        resp = self.client.get(f'/api/projects/{self.project.id}/time-machine/executive-overview/?versionIds={v1.id}')
        self.assertEqual(resp.status_code, 400)

    def test_includes_designated_contractual_milestones_only(self):
        v1 = _version(self.project, 'v1.xer', '2026-01-01', [
            _act('MS1', isMilestone=True, bFinish='2026-06-01'), _act('MS2', isMilestone=True, bFinish='2026-07-01'),
        ])
        v2 = _version(self.project, 'v2.xer', '2026-02-01', [
            _act('MS1', isMilestone=True, bFinish='2026-06-15'), _act('MS2', isMilestone=True, bFinish='2026-07-01'),
        ])
        MilestoneDefinition.objects.create(project=self.project, activity_id='MS1', activity_name='MS1', milestone_category='CONTRACTUAL_COMPLETION')
        resp = self.client.get(f'/api/projects/{self.project.id}/time-machine/executive-overview/?startVersion={v1.id}&endVersion={v2.id}')
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data['milestoneSummary']['contractualMilestoneCount'], 1)
        self.assertEqual(data['milestoneSummary']['milestones'][0]['activityId'], 'MS1')

    def test_period_reflects_endpoint_data_dates(self):
        v1 = _version(self.project, 'v1.xer', '2026-01-01', [_act('A1')])
        v2 = _version(self.project, 'v2.xer', '2026-05-01', [_act('A1')])
        resp = self.client.get(f'/api/projects/{self.project.id}/time-machine/executive-overview/?startVersion={v1.id}&endVersion={v2.id}')
        data = resp.json()
        self.assertEqual(data['historicalAnalysisPeriod']['startDataDate'], '2026-01-01')
        self.assertEqual(data['historicalAnalysisPeriod']['endDataDate'], '2026-05-01')
        self.assertEqual(data['historicalAnalysisPeriod']['versionsAnalyzedCount'], 2)


@override_settings(AUTO_AUTH_TEST_USER=False)
class ExecutiveOverviewPermissionTests(TestCase):
    def test_unauthenticated_refused(self):
        project = Project.objects.create(name='Exec Perm Project')
        v1 = _version(project, 'v1.xer', '2026-01-01', [])
        v2 = _version(project, 'v2.xer', '2026-02-01', [])
        resp = self.client.get(f'/api/projects/{project.id}/time-machine/executive-overview/?startVersion={v1.id}&endVersion={v2.id}')
        self.assertEqual(resp.status_code, 401)
