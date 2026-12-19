from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from scheduler.models import MilestoneDefinition, Project, ROLE_VIEWER, ScheduleUpload

_XLSX_CONTENT_TYPE = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'


def _user(username, role, password='pw12345!'):
    u = User.objects.create_user(username=username, password=password)
    u.profile.role = role
    u.profile.save(update_fields=['role'])
    return u


def _act(code, **extra):
    d = {'id': code, 'code': code, 'name': f'Activity {code}', 'wbs': 'General', 'wbsId': 'W1', 'wbsCode': 'ROOT.GEN',
         'totalFloat': 5.0, 'isMilestone': False, 'calendarName': '5 Day', 'calendarId': 'C1',
         'onLongestPath': False, 'onLongestPathVerified': False, 'predecessors': [], 'successors': []}
    d.update(extra)
    return d


def _version(project, filename, data_date, activities):
    return ScheduleUpload.objects.create(
        project=project, original_filename=filename, sanitized_filename=filename, file_type='XER',
        schedule_classification='CURRENT_UPDATE', data_date=data_date, activities_json=activities,
    )


class TimeMachineExportApiTests(TestCase):
    def setUp(self):
        self.project = Project.objects.create(name='Export Test Project')
        self.user = _user('sched_export', ROLE_VIEWER)
        self.client.force_login(self.user)
        self.v1 = _version(self.project, 'v1.xer', '2026-01-01', [
            _act('MS1', isMilestone=True, bFinish='2026-06-01'),
            _act('A1', wbsCode='ROOT.AREA1', successors=[{'actId': 'A2', 'relType': 'FS', 'lagDays': 0}]),
            _act('A2', wbsCode='ROOT.AREA1'),
        ])
        self.v2 = _version(self.project, 'v2.xer', '2026-02-01', [
            _act('MS1', isMilestone=True, bFinish='2026-06-10'),
            _act('A1', wbsCode='ROOT.AREA2'),
            _act('A2', wbsCode='ROOT.AREA1'),
        ])
        MilestoneDefinition.objects.create(project=self.project, activity_id='MS1', activity_name='MS1', milestone_category='CONTRACTUAL_COMPLETION')

    def test_milestone_evolution_export(self):
        resp = self.client.get(f'/api/projects/{self.project.id}/time-machine/export/milestone-evolution/?startVersion={self.v1.id}&endVersion={self.v2.id}&milestoneActivityIds=MS1')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp['Content-Type'], _XLSX_CONTENT_TYPE)
        self.assertIn('attachment', resp['Content-Disposition'])

    def test_criticality_trend_export(self):
        resp = self.client.get(f'/api/projects/{self.project.id}/time-machine/export/criticality-trend/?startVersion={self.v1.id}&endVersion={self.v2.id}')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp['Content-Type'], _XLSX_CONTENT_TYPE)

    def test_relationship_changes_export(self):
        resp = self.client.get(f'/api/projects/{self.project.id}/time-machine/export/relationship-changes/?referenceVersion={self.v1.id}&comparisonVersion={self.v2.id}')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp['Content-Type'], _XLSX_CONTENT_TYPE)

    def test_calendar_changes_export(self):
        resp = self.client.get(f'/api/projects/{self.project.id}/time-machine/export/calendar-changes/?referenceVersion={self.v1.id}&comparisonVersion={self.v2.id}')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp['Content-Type'], _XLSX_CONTENT_TYPE)

    def test_wbs_changes_export(self):
        resp = self.client.get(f'/api/projects/{self.project.id}/time-machine/export/wbs-changes/?referenceVersion={self.v1.id}&comparisonVersion={self.v2.id}')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp['Content-Type'], _XLSX_CONTENT_TYPE)

    def test_executive_summary_export(self):
        resp = self.client.get(f'/api/projects/{self.project.id}/time-machine/export/executive-summary/?startVersion={self.v1.id}&endVersion={self.v2.id}')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp['Content-Type'], _XLSX_CONTENT_TYPE)

    def test_activity_history_export(self):
        resp = self.client.get(f'/api/projects/{self.project.id}/time-machine/export/activity-history/?startVersion={self.v1.id}&endVersion={self.v2.id}&activityId=A1')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp['Content-Type'], _XLSX_CONTENT_TYPE)
        self.assertIn('attachment', resp['Content-Disposition'])

    def test_activity_history_export_missing_activity_id_rejected(self):
        resp = self.client.get(f'/api/projects/{self.project.id}/time-machine/export/activity-history/?startVersion={self.v1.id}&endVersion={self.v2.id}')
        self.assertEqual(resp.status_code, 400)

    def test_milestone_evolution_export_missing_ids_rejected(self):
        resp = self.client.get(f'/api/projects/{self.project.id}/time-machine/export/milestone-evolution/?startVersion={self.v1.id}&endVersion={self.v2.id}')
        self.assertEqual(resp.status_code, 400)


@override_settings(AUTO_AUTH_TEST_USER=False)
class TimeMachineExportPermissionTests(TestCase):
    def test_unauthenticated_refused(self):
        project = Project.objects.create(name='Export Perm Project')
        v1 = _version(project, 'v1.xer', '2026-01-01', [])
        v2 = _version(project, 'v2.xer', '2026-02-01', [])
        paths = [
            f'/api/projects/{project.id}/time-machine/export/criticality-trend/?startVersion={v1.id}&endVersion={v2.id}',
            f'/api/projects/{project.id}/time-machine/export/relationship-changes/?referenceVersion={v1.id}&comparisonVersion={v2.id}',
            f'/api/projects/{project.id}/time-machine/export/executive-summary/?startVersion={v1.id}&endVersion={v2.id}',
            f'/api/projects/{project.id}/time-machine/export/activity-history/?startVersion={v1.id}&endVersion={v2.id}&activityId=A1',
        ]
        for path in paths:
            resp = self.client.get(path)
            self.assertEqual(resp.status_code, 401, path)
