"""
Phase 3 items 6 & 10 — API tests for the unmodified control run endpoint
and the multi-scenario comparison endpoint.
"""
import json
from datetime import date

from django.test import TestCase, override_settings

from scheduler.models import Calendar, MilestoneDefinition, Project, RecoveryScenario, ScheduleUpload
from .fixtures import make_activity
from .test_calendar_engine_real_format import REAL_5_DAY_STANDARD_WORKWEEK


def _chain():
    a1 = make_activity('A1', dur=10.0, earlyStart='2026-01-01', earlyFinish='2026-01-11',
                        predecessors=[], successors=[{'actId': 'A2', 'relType': 'FS', 'lagDays': 0}])
    a2 = make_activity('A2', dur=10.0, earlyStart='2026-01-11', earlyFinish='2026-01-21',
                        predecessors=[{'actId': 'A1', 'relType': 'FS', 'lagDays': 0}], successors=[])
    return [a1, a2]


class ControlRunApiTests(TestCase):
    def setUp(self):
        self.project = Project.objects.create(name='Control Run API Test Project')
        self.version = ScheduleUpload.objects.create(
            project=self.project, original_filename='curr.xer', file_type='XER',
            data_date=date(2026, 1, 1), activities_json=_chain(),
        )

    def test_control_run_matches_imported_dates_for_a_clean_fixture(self):
        resp = self.client.get(f'/api/projects/{self.project.id}/recovery-scenarios/control-run/?scheduleUploadId={self.version.id}')
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data['available'])
        self.assertTrue(data['reliable'])
        self.assertEqual(data['activityDifferenceCount'], 0)

    def test_missing_schedule_upload_id_rejected(self):
        resp = self.client.get(f'/api/projects/{self.project.id}/recovery-scenarios/control-run/')
        self.assertEqual(resp.status_code, 400)

    def test_version_from_another_project_rejected(self):
        other = Project.objects.create(name='Other Control Run Project')
        other_version = ScheduleUpload.objects.create(
            project=other, original_filename='x.xer', file_type='XER', data_date=date(2026, 1, 1), activities_json=[],
        )
        resp = self.client.get(f'/api/projects/{self.project.id}/recovery-scenarios/control-run/?scheduleUploadId={other_version.id}')
        self.assertEqual(resp.status_code, 404)

    def test_contractual_completion_date_unavailable_when_no_milestone_designated(self):
        resp = self.client.get(f'/api/projects/{self.project.id}/recovery-scenarios/control-run/?scheduleUploadId={self.version.id}')
        data = resp.json()
        self.assertIsNone(data['contractualCompletionDate'])

    def test_contractual_completion_date_distinct_from_latest_network_finish(self):
        # Phase 3C item 3 — real Project Barn finding: the latest network
        # finish across every activity can legitimately differ from the
        # designated Contractual Completion milestone. A2 (the chain's
        # last activity) finishes 2026-01-21 — add an UNRELATED, later-
        # finishing activity so importedProjectFinish genuinely diverges
        # from the designated milestone's own date, then confirm the API
        # reports both, never conflating one with the other.
        ms = make_activity('MS1', dur=0.0, is_milestone=True, earlyFinish='2026-01-21')
        stray = make_activity('STRAY', dur=5.0, earlyStart='2026-02-01', earlyFinish='2026-02-06')
        version = ScheduleUpload.objects.create(
            project=self.project, original_filename='with-ms.xer', file_type='XER',
            data_date=date(2026, 1, 1), activities_json=_chain() + [ms, stray],
        )
        MilestoneDefinition.objects.create(project=self.project, activity_id='MS1', activity_name='MS1', milestone_category='CONTRACTUAL_COMPLETION')
        resp = self.client.get(f'/api/projects/{self.project.id}/recovery-scenarios/control-run/?scheduleUploadId={version.id}')
        data = resp.json()
        self.assertEqual(data['contractualCompletionDate'], '2026-01-21')
        self.assertEqual(data['importedProjectFinish'], '2026-02-06')
        self.assertNotEqual(data['contractualCompletionDate'], data['importedProjectFinish'])


class HistoricalCalendarCompatibilityApiTests(TestCase):
    """Phase 3C — proves the REAL control-run API endpoint benefits from
    the calendar decoder fix for a calendar row left exactly as every
    pre-fix import left it (has_detailed_definition=False, empty stored
    standard_workweek/exceptions, but a real raw_definition) — not just
    a direct, in-process call to CalendarDefinition/decode_calendar_data,
    which would prove the engine works but not that this app's own API
    path actually wires it in."""

    def setUp(self):
        self.project = Project.objects.create(name='Calendar Compatibility API Test Project')
        activities = [
            make_activity('A1', dur=5.0, calendarId='CAL1', successors=[{'actId': 'A2', 'relType': 'FS', 'lagDays': 0}]),
            make_activity('A2', dur=3.0, calendarId='CAL1', predecessors=[{'actId': 'A1', 'relType': 'FS', 'lagDays': 0}]),
        ]
        self.version = ScheduleUpload.objects.create(
            project=self.project, original_filename='legacy.xer', file_type='XER',
            data_date=date(2026, 1, 1), activities_json=activities,
        )
        # Exactly the pre-fix import state: has_detailed_definition=False,
        # empty stored fields, but a real, decodable raw_definition.
        Calendar.objects.create(
            schedule_upload=self.version, calendar_id='CAL1', name='Standard 5 Day Workweek',
            has_detailed_definition=False, standard_workweek={}, exceptions=[],
            raw_definition=REAL_5_DAY_STANDARD_WORKWEEK,
        )

    def test_control_run_api_resolves_calendar_coverage_for_a_pre_fix_stored_row(self):
        resp = self.client.get(f'/api/projects/{self.project.id}/recovery-scenarios/control-run/?scheduleUploadId={self.version.id}')
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        cc = data['calendarConfidence']
        self.assertEqual(cc['activitiesWithCalendar'], 2)        # actually used in the CPM shift
        self.assertEqual(cc['distinctCalendarIdsWithDecodedDefinition'], 1)

    def test_control_run_api_distinguishes_stored_metadata_from_effective_coverage(self):
        resp = self.client.get(f'/api/projects/{self.project.id}/recovery-scenarios/control-run/?scheduleUploadId={self.version.id}')
        data = resp.json()
        coverage = data['calendarRecordCoverage']
        self.assertEqual(coverage['storedDetailedDefinitionCount'], 0)      # the stored flag never changed
        self.assertEqual(coverage['effectiveDecodedDefinitionCount'], 1)    # but it IS now usable
        self.assertEqual(coverage['runtimeDecodedCount'], 1)                # specifically via the runtime fallback

    def test_calendar_row_itself_is_never_modified_by_the_api_call(self):
        self.client.get(f'/api/projects/{self.project.id}/recovery-scenarios/control-run/?scheduleUploadId={self.version.id}')
        cal = Calendar.objects.get(schedule_upload=self.version, calendar_id='CAL1')
        self.assertFalse(cal.has_detailed_definition)  # untouched — no backfill occurred
        self.assertEqual(cal.standard_workweek, {})
        self.assertEqual(cal.raw_definition, REAL_5_DAY_STANDARD_WORKWEEK)


class ScenarioComparisonApiTests(TestCase):
    def setUp(self):
        self.project = Project.objects.create(name='Scenario Compare API Test Project')
        self.version = ScheduleUpload.objects.create(
            project=self.project, original_filename='curr.xer', file_type='XER',
            data_date=date(2026, 1, 1), activities_json=_chain(),
        )
        self.other_version = ScheduleUpload.objects.create(
            project=self.project, original_filename='other.xer', file_type='XER',
            data_date=date(2026, 2, 1), activities_json=_chain(),
        )

    def _create_scenario(self, name, new_duration, version=None):
        resp = self.client.post(
            f'/api/projects/{self.project.id}/recovery-scenarios/',
            data=json.dumps({
                'name': name, 'scheduleUploadId': str((version or self.version).id),
                'assumptions': [{'type': 'reduce_duration', 'activityId': 'A1', 'newDuration': new_duration}],
            }),
            content_type='application/json',
        )
        return resp.json()['id']

    def test_compare_two_scenarios_from_the_same_version(self):
        s1 = self._create_scenario('Acceleration', 8.0)
        s2 = self._create_scenario('Resequencing', 3.0)
        resp = self.client.get(f'/api/projects/{self.project.id}/recovery-scenarios/compare/?scenarioIds={s1},{s2}')
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data['available'])
        self.assertEqual(data['scenarioCount'], 2)
        # s2 reduced more (3.0 vs 8.0 -> larger cut) -> more recovery -> best
        self.assertEqual(data['bestScenarioId'], s2)
        # Phase 4 item 2 — the real endpoint wires in the shared control
        # run's own confidence, never bare: this fixture's clean chain
        # reproduces its own imported dates exactly, so it's VALIDATED,
        # but the caveat must still be present regardless of level.
        self.assertFalse(data['recommendationsSuppressed'])
        self.assertIsNotNone(data['recommendationCaveat'])
        self.assertIn('never establishes a recommended scenario', data['recommendationCaveat'])

    def test_compare_scenarios_from_different_versions_rejected(self):
        s1 = self._create_scenario('A', 8.0, self.version)
        s2 = self._create_scenario('B', 8.0, self.other_version)
        resp = self.client.get(f'/api/projects/{self.project.id}/recovery-scenarios/compare/?scenarioIds={s1},{s2}')
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertFalse(data['available'])

    def test_missing_scenario_ids_rejected(self):
        resp = self.client.get(f'/api/projects/{self.project.id}/recovery-scenarios/compare/')
        self.assertEqual(resp.status_code, 400)

    def test_unknown_scenario_id_rejected(self):
        s1 = self._create_scenario('A', 8.0)
        resp = self.client.get(f'/api/projects/{self.project.id}/recovery-scenarios/compare/?scenarioIds={s1},00000000-0000-0000-0000-000000000000')
        self.assertEqual(resp.status_code, 404)

    def test_contractual_completion_resolved_from_designated_milestone(self):
        ms = make_activity('MS1', dur=0.0, is_milestone=True, earlyFinish='2026-01-25')
        version = ScheduleUpload.objects.create(
            project=self.project, original_filename='ms.xer', file_type='XER',
            data_date=date(2026, 1, 1), activities_json=_chain() + [ms],
        )
        MilestoneDefinition.objects.create(project=self.project, activity_id='MS1', activity_name='MS1', milestone_category='CONTRACTUAL_COMPLETION')
        s1 = self._create_scenario('A', 8.0, version)
        resp = self.client.get(f'/api/projects/{self.project.id}/recovery-scenarios/compare/?scenarioIds={s1}')
        data = resp.json()
        self.assertEqual(data['rows'][0]['contractualCompletionDate'], '2026-01-25')


@override_settings(AUTO_AUTH_TEST_USER=False)
class RecoveryControlRunAndComparisonPermissionTests(TestCase):
    def test_unauthenticated_refused(self):
        project = Project.objects.create(name='Recovery Perm Project')
        version = ScheduleUpload.objects.create(
            project=project, original_filename='v.xer', file_type='XER', data_date=date(2026, 1, 1), activities_json=[],
        )
        resp1 = self.client.get(f'/api/projects/{project.id}/recovery-scenarios/control-run/?scheduleUploadId={version.id}')
        self.assertEqual(resp1.status_code, 401)
        resp2 = self.client.get(f'/api/projects/{project.id}/recovery-scenarios/compare/?scenarioIds=x')
        self.assertEqual(resp2.status_code, 401)


class RecoveryScenarioExportApiTests(TestCase):
    """Phase 3B item 5 — Excel export endpoints, reusing the exact same
    persisted scenario.result/compare_recovery_scenarios() call the JSON
    endpoints already make."""

    def setUp(self):
        self.project = Project.objects.create(name='Export API Test Project')
        self.version = ScheduleUpload.objects.create(
            project=self.project, original_filename='curr.xer', file_type='XER',
            data_date=date(2026, 1, 1), activities_json=_chain(),
        )

    def _create_scenario(self, name, new_duration):
        resp = self.client.post(
            f'/api/projects/{self.project.id}/recovery-scenarios/',
            data=json.dumps({
                'name': name, 'scheduleUploadId': str(self.version.id),
                'assumptions': [{'type': 'reduce_duration', 'activityId': 'A1', 'newDuration': new_duration}],
            }),
            content_type='application/json',
        )
        return resp.json()['id']

    def test_scenario_export_returns_a_valid_xlsx(self):
        sid = self._create_scenario('Accelerate', 8.0)
        resp = self.client.get(f'/api/projects/{self.project.id}/recovery-scenarios/{sid}/export/')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp['Content-Type'], 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        self.assertTrue(resp.content.startswith(b'PK'))

    def test_scenario_export_unknown_id_404s(self):
        resp = self.client.get(f'/api/projects/{self.project.id}/recovery-scenarios/00000000-0000-0000-0000-000000000000/export/')
        self.assertEqual(resp.status_code, 404)

    def test_comparison_export_returns_a_valid_xlsx(self):
        s1 = self._create_scenario('Accelerate', 8.0)
        s2 = self._create_scenario('Resequence', 3.0)
        resp = self.client.get(f'/api/projects/{self.project.id}/recovery-scenarios/compare/export/?scenarioIds={s1},{s2}')
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.content.startswith(b'PK'))

    def test_comparison_export_missing_scenario_ids_rejected(self):
        resp = self.client.get(f'/api/projects/{self.project.id}/recovery-scenarios/compare/export/')
        self.assertEqual(resp.status_code, 400)


@override_settings(AUTO_AUTH_TEST_USER=False)
class RecoveryScenarioExportPermissionTests(TestCase):
    def test_unauthenticated_refused(self):
        project = Project.objects.create(name='Export Perm Project')
        version = ScheduleUpload.objects.create(
            project=project, original_filename='v.xer', file_type='XER', data_date=date(2026, 1, 1), activities_json=[],
        )
        scenario = RecoveryScenario.objects.create(project=project, schedule_upload=version, name='S', assumptions=[], result={'available': False, 'reason': 'x'})
        resp1 = self.client.get(f'/api/projects/{project.id}/recovery-scenarios/{scenario.id}/export/')
        self.assertEqual(resp1.status_code, 401)
        resp2 = self.client.get(f'/api/projects/{project.id}/recovery-scenarios/compare/export/?scenarioIds={scenario.id}')
        self.assertEqual(resp2.status_code, 401)
