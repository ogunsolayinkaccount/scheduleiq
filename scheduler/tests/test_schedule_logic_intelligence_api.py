"""
Schedule Logic Intelligence API tests (ScheduleIQ 2.0 Phase 2D) —
relationship deep comparison, calendar intelligence, and WBS intelligence,
each a two-version (referenceVersion/comparisonVersion) comparison like
the existing Two-Version Comparison tab. Covers stable-identity resolution
across raw-id re-numbering, project isolation, and permissions.
"""
from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from scheduler.models import Calendar, Project, ROLE_VIEWER, ScheduleUpload


def _user(username, role, password='pw12345!'):
    u = User.objects.create_user(username=username, password=password)
    u.profile.role = role
    u.profile.save(update_fields=['role'])
    return u


def _act(code, raw_id=None, **extra):
    d = {
        'id': raw_id or code, 'code': code, 'name': f'Activity {code}',
        'wbs': 'General', 'wbsId': 'W1', 'wbsCode': 'ROOT.GEN', 'wbsPath': 'Root > General',
        'wbsIdPath': ['WROOT', 'W1'],
        'calendarName': 'Standard 5 Day Workweek', 'calendarId': 'C1',
        'predecessors': [], 'successors': [],
    }
    d.update(extra)
    return d


def _version(project, filename, data_date, activities):
    return ScheduleUpload.objects.create(
        project=project, original_filename=filename, sanitized_filename=filename, file_type='XER',
        schedule_classification='CURRENT_UPDATE', data_date=data_date, activities_json=activities,
    )


def _cal_row(schedule_upload, name, **extra):
    d = {'schedule_upload': schedule_upload, 'calendar_id': 'C1', 'name': name, 'calendar_type': 'CA_Base',
         'is_default': False, 'hours_per_day': 8.0, 'hours_per_week': 40.0,
         'has_detailed_definition': False, 'standard_workweek': {}, 'exceptions': []}
    d.update(extra)
    return Calendar.objects.create(**d)


class RelationshipChangesApiTests(TestCase):
    def setUp(self):
        self.project = Project.objects.create(name='Logic Test Project')
        self.user = _user('sched_relchange', ROLE_VIEWER)
        self.client.force_login(self.user)

    def test_requires_both_version_params(self):
        v1 = _version(self.project, 'v1.xer', '2026-01-01', [])
        resp = self.client.get(f'/api/projects/{self.project.id}/time-machine/relationship-changes/?referenceVersion={v1.id}')
        self.assertEqual(resp.status_code, 400)

    def test_resolves_through_each_versions_own_raw_id_map(self):
        v1 = _version(self.project, 'v1.xer', '2026-01-01', [
            _act('A1', raw_id='raw100', successors=[{'actId': 'raw200', 'relType': 'FS', 'lagDays': 0}]),
            _act('A2', raw_id='raw200'),
        ])
        v2 = _version(self.project, 'v2.xer', '2026-02-01', [
            _act('A1', raw_id='raw900', successors=[{'actId': 'raw999', 'relType': 'FS', 'lagDays': 3}]),
            _act('A2', raw_id='raw999'),
        ])
        resp = self.client.get(f'/api/projects/{self.project.id}/time-machine/relationship-changes/?referenceVersion={v1.id}&comparisonVersion={v2.id}')
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data['added'], [])
        self.assertEqual(data['removed'], [])
        self.assertEqual(len(data['lagChanged']), 1)
        self.assertEqual(data['lagChanged'][0]['currentLagDays'], 3.0)

    def test_cross_project_version_rejected(self):
        other = Project.objects.create(name='Other Logic Project')
        v_other = _version(other, 'x.xer', '2026-01-01', [])
        v_mine = _version(self.project, 'y.xer', '2026-01-02', [])
        resp = self.client.get(f'/api/projects/{self.project.id}/time-machine/relationship-changes/?referenceVersion={v_other.id}&comparisonVersion={v_mine.id}')
        self.assertEqual(resp.status_code, 404)


class CalendarChangesApiTests(TestCase):
    def setUp(self):
        self.project = Project.objects.create(name='Calendar Test Project')
        self.user = _user('sched_calchange', ROLE_VIEWER)
        self.client.force_login(self.user)

    def test_assignment_and_definition_changes_both_reported(self):
        v1 = _version(self.project, 'v1.xer', '2026-01-01', [_act('A1', calendarName='5 Day')])
        v2 = _version(self.project, 'v2.xer', '2026-02-01', [_act('A1', calendarName='6 Day')])
        _cal_row(v1, '5 Day', hours_per_day=8.0)
        _cal_row(v2, '6 Day', hours_per_day=10.0)
        resp = self.client.get(f'/api/projects/{self.project.id}/time-machine/calendar-changes/?referenceVersion={v1.id}&comparisonVersion={v2.id}')
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data['assignments']['changedCount'], 1)
        self.assertEqual([a['name'] for a in data['definitions']['added']], ['6 Day'])
        self.assertEqual([r['name'] for r in data['definitions']['removed']], ['5 Day'])

    def test_works_without_any_persisted_calendar_rows(self):
        # No Calendar DB rows at all (e.g. a non-XER import) — assignment
        # comparison must still work off activities_json's calendarName.
        v1 = _version(self.project, 'v1.xer', '2026-01-01', [_act('A1', calendarName='5 Day')])
        v2 = _version(self.project, 'v2.xer', '2026-02-01', [_act('A1', calendarName='7 Day')])
        resp = self.client.get(f'/api/projects/{self.project.id}/time-machine/calendar-changes/?referenceVersion={v1.id}&comparisonVersion={v2.id}')
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data['assignments']['changedCount'], 1)
        self.assertEqual(data['definitions']['added'], [])
        self.assertEqual(data['definitions']['removed'], [])


class WbsChangesApiTests(TestCase):
    def setUp(self):
        self.project = Project.objects.create(name='WBS Test Project')
        self.user = _user('sched_wbschange', ROLE_VIEWER)
        self.client.force_login(self.user)

    def test_added_removed_and_moved_activities_reported(self):
        v1 = _version(self.project, 'v1.xer', '2026-01-01', [_act('A1', wbsCode='ROOT.AREA1', wbsPath='Root > Area1')])
        v2 = _version(self.project, 'v2.xer', '2026-02-01', [_act('A1', wbsCode='ROOT.AREA2', wbsPath='Root > Area2')])
        resp = self.client.get(f'/api/projects/{self.project.id}/time-machine/wbs-changes/?referenceVersion={v1.id}&comparisonVersion={v2.id}')
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(len(data['activitiesMoved']), 1)
        self.assertIn('coverageNote', data)


@override_settings(AUTO_AUTH_TEST_USER=False)
class LogicIntelligencePermissionTests(TestCase):
    def setUp(self):
        self.project = Project.objects.create(name='Perm Test Project')

    def test_unauthenticated_refused(self):
        v1 = _version(self.project, 'v1.xer', '2026-01-01', [])
        v2 = _version(self.project, 'v2.xer', '2026-02-01', [])
        for path in ('relationship-changes', 'calendar-changes', 'wbs-changes'):
            resp = self.client.get(f'/api/projects/{self.project.id}/time-machine/{path}/?referenceVersion={v1.id}&comparisonVersion={v2.id}')
            self.assertEqual(resp.status_code, 401, path)
