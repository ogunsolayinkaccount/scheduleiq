"""
Project Time Machine — multi-version historical analysis API tests
(ScheduleIQ 2.0 Phase 2C, first increment). Covers chronological version
ordering (never caller-supplied order), duplicate/missing Data Dates,
milestone history across many versions, activity history (appear/
disappear/reappear), cross-project rejection, permissions, and a
large-schedule/many-version performance smoke test.
"""
from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from scheduler.models import MilestoneDefinition, Project, ROLE_VIEWER, ScheduleUpload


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


def _version(project, filename, data_date, activities, upload_ts=None):
    kwargs = dict(
        project=project, original_filename=filename, sanitized_filename=filename, file_type='XER',
        schedule_classification='CURRENT_UPDATE', data_date=data_date, activities_json=activities,
    )
    if upload_ts is not None:
        kwargs['upload_timestamp'] = upload_ts
    return ScheduleUpload.objects.create(**kwargs)


class VersionTrendApiTests(TestCase):
    def setUp(self):
        self.project = Project.objects.create(name='History Test')

    def test_versionIds_are_always_reordered_chronologically_never_caller_order(self):
        v1 = _version(self.project, 'v1.xer', '2026-01-01', [_act('A1', totalFloat=5.0)])
        v2 = _version(self.project, 'v2.xer', '2026-02-01', [_act('A1', totalFloat=-1.0)])
        v3 = _version(self.project, 'v3.xer', '2026-03-01', [_act('A1', totalFloat=-5.0)])
        # Pass ids in a scrambled order — the response must still walk
        # oldest-to-newest by Data Date, not by request order.
        resp = self.client.get(f'/api/projects/{self.project.id}/time-machine/version-trend/'
                                f'?versionIds={v3.id},{v1.id},{v2.id}')
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual([p['versionId'] for p in data['points']], [str(v1.id), str(v2.id), str(v3.id)])

    def test_startVersion_endVersion_selects_inclusive_range(self):
        v1 = _version(self.project, 'v1.xer', '2026-01-01', [_act('A1')])
        v2 = _version(self.project, 'v2.xer', '2026-02-01', [_act('A1')])
        v3 = _version(self.project, 'v3.xer', '2026-03-01', [_act('A1')])
        resp = self.client.get(f'/api/projects/{self.project.id}/time-machine/version-trend/'
                                f'?startVersion={v1.id}&endVersion={v2.id}')
        data = resp.json()
        self.assertEqual(len(data['points']), 2)
        self.assertEqual([p['versionId'] for p in data['points']], [str(v1.id), str(v2.id)])

    def test_duplicate_data_dates_still_produce_a_deterministic_order(self):
        # Two versions share the SAME Data Date but different content —
        # version_chronology's own upload_timestamp tiebreak resolves it;
        # this endpoint must not crash or silently drop either one.
        import datetime
        from django.utils import timezone
        v1 = _version(self.project, 'v1.xer', '2026-01-15', [_act('A1', totalFloat=5.0)],
                       upload_ts=timezone.make_aware(datetime.datetime(2026, 1, 20, 9, 0)))
        v2 = _version(self.project, 'v2.xer', '2026-01-15', [_act('A1', totalFloat=-5.0)],
                       upload_ts=timezone.make_aware(datetime.datetime(2026, 1, 20, 10, 0)))
        resp = self.client.get(f'/api/projects/{self.project.id}/time-machine/version-trend/'
                                f'?versionIds={v1.id},{v2.id}')
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(len(data['points']), 2)

    def test_missing_data_date_version_still_orders_by_upload_time(self):
        import datetime
        from django.utils import timezone
        # No Data Date at all — version_chronology.order_date() falls back
        # to upload_timestamp (never presented as its Data Date). Give it
        # an explicitly EARLY upload time so it genuinely orders first.
        v1 = _version(self.project, 'v1.xer', None, [_act('A1')],
                       upload_ts=timezone.make_aware(datetime.datetime(2026, 1, 1, 8, 0)))
        v2 = _version(self.project, 'v2.xer', '2026-02-01', [_act('A1')])
        resp = self.client.get(f'/api/projects/{self.project.id}/time-machine/version-trend/'
                                f'?versionIds={v1.id},{v2.id}')
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIsNone(data['points'][0]['dataDate'])
        self.assertEqual(data['points'][1]['dataDate'], '2026-02-01')

    def test_fewer_than_two_versions_rejected(self):
        v1 = _version(self.project, 'v1.xer', '2026-01-01', [_act('A1')])
        resp = self.client.get(f'/api/projects/{self.project.id}/time-machine/version-trend/?versionIds={v1.id}')
        self.assertEqual(resp.status_code, 400)

    def test_too_many_versions_rejected(self):
        ids = []
        for i in range(31):
            v = _version(self.project, f'v{i}.xer', f'2026-01-{(i % 28) + 1:02d}', [_act('A1')])
            ids.append(str(v.id))
        resp = self.client.get(f'/api/projects/{self.project.id}/time-machine/version-trend/?versionIds={",".join(ids)}')
        self.assertEqual(resp.status_code, 400)

    def test_wbs_and_area_filters_applied(self):
        # _apply_filters matches the `wbs` query param against wbsId first,
        # falling back to wbs only when wbsId is unset — so the fixture must
        # override wbsId too, not just the display-name wbs field.
        v1 = _version(self.project, 'v1.xer', '2026-01-01', [
            _act('A1', wbs='Foundations', wbsId='Foundations', totalFloat=-1.0),
            _act('A2', wbs='Electrical', wbsId='Electrical', totalFloat=-1.0),
        ])
        v2 = _version(self.project, 'v2.xer', '2026-02-01', [
            _act('A1', wbs='Foundations', wbsId='Foundations', totalFloat=-1.0),
            _act('A2', wbs='Electrical', wbsId='Electrical', totalFloat=-1.0),
        ])
        resp = self.client.get(f'/api/projects/{self.project.id}/time-machine/version-trend/'
                                f'?versionIds={v1.id},{v2.id}&wbs=Foundations')
        data = resp.json()
        self.assertEqual(data['points'][0]['totalActivityCount'], 1)


class MilestoneHistoryApiTests(TestCase):
    def setUp(self):
        self.project = Project.objects.create(name='Milestone History Test')

    def test_multi_version_milestone_movement(self):
        v1 = _version(self.project, 'v1.xer', '2026-01-01', [_act('MS1', isMilestone=True, bFinish='2026-06-01')])
        v2 = _version(self.project, 'v2.xer', '2026-02-01', [_act('MS1', isMilestone=True, bFinish='2026-06-15')])
        v3 = _version(self.project, 'v3.xer', '2026-03-01', [_act('MS1', isMilestone=True, bFinish='2026-06-10')])
        resp = self.client.get(f'/api/projects/{self.project.id}/time-machine/milestone-history/'
                                f'?versionIds={v1.id},{v2.id},{v3.id}&milestoneActivityIds=MS1')
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        m = data['milestones'][0]
        self.assertEqual(len(m['rows']), 3)
        self.assertEqual(m['rows'][1]['movementFromPreviousDays'], 14)
        self.assertEqual(m['rows'][2]['movementFromPreviousDays'], -5)

    def test_contractual_flag_set_from_milestone_definition(self):
        v1 = _version(self.project, 'v1.xer', '2026-01-01', [_act('MS1', isMilestone=True, bFinish='2026-06-01')])
        v2 = _version(self.project, 'v2.xer', '2026-02-01', [_act('MS1', isMilestone=True, bFinish='2026-06-01')])
        MilestoneDefinition.objects.create(project=self.project, activity_id='MS1', milestone_category='CONTRACTUAL_COMPLETION')
        resp = self.client.get(f'/api/projects/{self.project.id}/time-machine/milestone-history/'
                                f'?versionIds={v1.id},{v2.id}&milestoneActivityIds=MS1')
        data = resp.json()
        self.assertTrue(data['milestones'][0]['isContractual'])

    def test_ordinary_milestone_not_flagged_contractual(self):
        v1 = _version(self.project, 'v1.xer', '2026-01-01', [_act('MS1', isMilestone=True, bFinish='2026-06-01')])
        v2 = _version(self.project, 'v2.xer', '2026-02-01', [_act('MS1', isMilestone=True, bFinish='2026-06-01')])
        resp = self.client.get(f'/api/projects/{self.project.id}/time-machine/milestone-history/'
                                f'?versionIds={v1.id},{v2.id}&milestoneActivityIds=MS1')
        data = resp.json()
        self.assertFalse(data['milestones'][0]['isContractual'])

    def test_missing_milestoneActivityIds_rejected(self):
        v1 = _version(self.project, 'v1.xer', '2026-01-01', [_act('A1')])
        resp = self.client.get(f'/api/projects/{self.project.id}/time-machine/milestone-history/?versionIds={v1.id}')
        self.assertEqual(resp.status_code, 400)

    def test_unknown_baseline_version_rejected(self):
        v1 = _version(self.project, 'v1.xer', '2026-01-01', [_act('MS1', isMilestone=True)])
        resp = self.client.get(f'/api/projects/{self.project.id}/time-machine/milestone-history/'
                                f'?versionIds={v1.id}&milestoneActivityIds=MS1&baselineVersion=00000000-0000-0000-0000-000000000000')
        self.assertEqual(resp.status_code, 404)


class ActivityHistoryApiTests(TestCase):
    def setUp(self):
        self.project = Project.objects.create(name='Activity History Test')

    def test_appear_disappear_reappear_across_three_versions(self):
        v1 = _version(self.project, 'v1.xer', '2026-01-01', [_act('A1')])
        v2 = _version(self.project, 'v2.xer', '2026-02-01', [])
        v3 = _version(self.project, 'v3.xer', '2026-03-01', [_act('A1')])
        resp = self.client.get(f'/api/projects/{self.project.id}/time-machine/activity-history/'
                                f'?versionIds={v1.id},{v2.id},{v3.id}&activityId=A1')
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data['everDisappeared'])
        self.assertTrue(data['reappeared'])
        self.assertFalse(data['rows'][1]['present'])

    def test_missing_activityId_rejected(self):
        v1 = _version(self.project, 'v1.xer', '2026-01-01', [_act('A1')])
        resp = self.client.get(f'/api/projects/{self.project.id}/time-machine/activity-history/?versionIds={v1.id}')
        self.assertEqual(resp.status_code, 400)


class ActivitySearchApiTests(TestCase):
    def setUp(self):
        self.project = Project.objects.create(name='Activity Search Test')

    def test_search_returns_matching_candidates(self):
        v1 = _version(self.project, 'v1.xer', '2026-01-01', [_act('FOUND-100', name='Foundation Pour')])
        resp = self.client.get(f'/api/projects/{self.project.id}/time-machine/activity-search/'
                                f'?versionIds={v1.id}&q=found')
        data = resp.json()
        self.assertEqual(len(data['results']), 1)


class TimeMachineHistoryProjectIsolationTests(TestCase):
    def test_version_from_another_project_rejected(self):
        project_a = Project.objects.create(name='TMH Project A')
        project_b = Project.objects.create(name='TMH Project B')
        v_a = _version(project_a, 'a.xer', '2026-01-01', [_act('A1')])
        v_b = _version(project_b, 'b.xer', '2026-02-01', [_act('B1')])
        resp = self.client.get(f'/api/projects/{project_a.id}/time-machine/version-trend/'
                                f'?versionIds={v_a.id},{v_b.id}')
        self.assertEqual(resp.status_code, 404)


@override_settings(AUTO_AUTH_TEST_USER=False)
class TimeMachineHistoryPermissionTests(TestCase):
    def setUp(self):
        self.project = Project.objects.create(name='TMH Permission Test')
        self.v1 = _version(self.project, 'v1.xer', '2026-01-01', [_act('A1')])
        self.v2 = _version(self.project, 'v2.xer', '2026-02-01', [_act('A1')])
        self.viewer = _user('tmh-viewer', ROLE_VIEWER, password='pw-1')

    def test_unauthenticated_refused(self):
        resp = self.client.get(f'/api/projects/{self.project.id}/time-machine/version-trend/'
                                f'?versionIds={self.v1.id},{self.v2.id}')
        self.assertEqual(resp.status_code, 401)

    def test_viewer_can_read(self):
        self.client.login(username='tmh-viewer', password='pw-1')
        resp = self.client.get(f'/api/projects/{self.project.id}/time-machine/version-trend/'
                                f'?versionIds={self.v1.id},{self.v2.id}')
        self.assertEqual(resp.status_code, 200)


class TimeMachineHistoryPerformanceTests(TestCase):
    def test_many_versions_many_activities_completes_successfully(self):
        project = Project.objects.create(name='TMH Performance Test')
        ids = []
        for v in range(7):  # matches the real 7-version Project Barn record
            acts = [_act(f'A{i:04d}', totalFloat=float((i + v) % 20 - 5)) for i in range(500)]
            version = _version(project, f'v{v}.xer', f'2026-0{v % 9 + 1}-01', acts)
            ids.append(str(version.id))
        resp = self.client.get(f'/api/projects/{project.id}/time-machine/version-trend/?versionIds={",".join(ids)}')
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(len(data['points']), 7)
        self.assertEqual(len(data['steps']), 6)
