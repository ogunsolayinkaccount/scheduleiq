"""
Predictive Delay Radar API tests (ScheduleIQ 2.0 Phase 4, first
increment) — exercises the real GET /api/projects/<id>/delay-radar/
endpoint, not just the engine functions directly.
"""
import json
from datetime import date

from django.test import TestCase, override_settings

from scheduler.models import MilestoneDefinition, Project, ScheduleRisk, ScheduleUpload
from .fixtures import make_activity


def _upload(project, label, data_date, activities):
    return ScheduleUpload.objects.create(
        project=project, original_filename=f'{label}.xer', version_label=label,
        file_type='XER', data_date=data_date, activities_json=activities,
    )


class DelayRadarApiTests(TestCase):
    def setUp(self):
        self.project = Project.objects.create(name='Delay Radar API Test Project')
        self.v1 = _upload(self.project, 'Update 1', date(2026, 1, 1), [make_activity('A1', dur=5.0, total_float=10.0)])
        self.v2 = _upload(self.project, 'Update 2', date(2026, 1, 8), [make_activity('A1', dur=5.0, total_float=-5.0)])
        self.v3 = _upload(self.project, 'Update 3', date(2026, 1, 15), [make_activity('A1', dur=5.0, total_float=-8.0)])

    def test_delay_radar_returns_warnings_for_a_real_version_range(self):
        resp = self.client.get(
            f'/api/projects/{self.project.id}/delay-radar/?startVersion={self.v1.id}&endVersion={self.v3.id}'
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data['available'])
        self.assertGreater(data['warningCount'], 0)
        self.assertEqual(len(data['versionsAnalyzed']), 3)

    def test_fewer_than_two_versions_rejected(self):
        resp = self.client.get(f'/api/projects/{self.project.id}/delay-radar/?versionIds={self.v1.id}')
        self.assertEqual(resp.status_code, 400)

    def test_missing_version_selector_rejected(self):
        resp = self.client.get(f'/api/projects/{self.project.id}/delay-radar/')
        self.assertEqual(resp.status_code, 400)

    def test_version_from_another_project_rejected(self):
        other = Project.objects.create(name='Other Delay Radar Project')
        other_v = _upload(other, 'X', date(2026, 1, 1), [])
        resp = self.client.get(
            f'/api/projects/{self.project.id}/delay-radar/?startVersion={self.v1.id}&endVersion={other_v.id}'
        )
        self.assertEqual(resp.status_code, 404)

    def test_real_milestone_definition_feeds_milestone_history(self):
        v1 = _upload(self.project, 'MS Update 1', date(2026, 2, 1), [make_activity('MS1', dur=0.0, is_milestone=True, earlyFinish='2026-03-01')])
        v2 = _upload(self.project, 'MS Update 2', date(2026, 2, 8), [make_activity('MS1', dur=0.0, is_milestone=True, earlyFinish='2026-03-10')])
        v3 = _upload(self.project, 'MS Update 3', date(2026, 2, 15), [make_activity('MS1', dur=0.0, is_milestone=True, earlyFinish='2026-03-20')])
        v4 = _upload(self.project, 'MS Update 4', date(2026, 2, 22), [make_activity('MS1', dur=0.0, is_milestone=True, earlyFinish='2026-03-28')])
        MilestoneDefinition.objects.create(project=self.project, activity_id='MS1', activity_name='MS1', milestone_category='CONTRACTUAL_COMPLETION')
        resp = self.client.get(f'/api/projects/{self.project.id}/delay-radar/?startVersion={v1.id}&endVersion={v4.id}')
        data = resp.json()
        self.assertIn('MILESTONE_FORECAST_DETERIORATION', data['countsByCategory'])

    def test_no_milestone_definitions_never_crashes(self):
        resp = self.client.get(f'/api/projects/{self.project.id}/delay-radar/?startVersion={self.v1.id}&endVersion={self.v3.id}')
        self.assertEqual(resp.status_code, 200)
        self.assertIsNone(resp.json()['milestoneHistory'])

    def test_imported_milestone_detected_via_real_api_without_any_milestone_definition(self):
        # Phase 4B item 2 — the real fix, proven through the actual
        # endpoint: zero MilestoneDefinition rows exist on this project,
        # yet a real imported (isMilestone=True) milestone's
        # deterioration is still detected.
        v1 = _upload(self.project, 'MS Update 1', date(2026, 2, 1), [make_activity('MS1', dur=0.0, is_milestone=True, earlyFinish='2026-03-01')])
        v2 = _upload(self.project, 'MS Update 2', date(2026, 2, 8), [make_activity('MS1', dur=0.0, is_milestone=True, earlyFinish='2026-03-10')])
        v3 = _upload(self.project, 'MS Update 3', date(2026, 2, 15), [make_activity('MS1', dur=0.0, is_milestone=True, earlyFinish='2026-03-20')])
        v4 = _upload(self.project, 'MS Update 4', date(2026, 2, 22), [make_activity('MS1', dur=0.0, is_milestone=True, earlyFinish='2026-03-28')])
        self.assertEqual(MilestoneDefinition.objects.filter(project=self.project).count(), 0)
        resp = self.client.get(f'/api/projects/{self.project.id}/delay-radar/?startVersion={v1.id}&endVersion={v4.id}')
        data = resp.json()
        ms_warnings = [w for w in data['warnings'] if w['category'] == 'MILESTONE_FORECAST_DETERIORATION']
        self.assertEqual(len(ms_warnings), 1)
        self.assertEqual(ms_warnings[0]['milestoneSource'], 'IMPORTED_SCHEDULE_MILESTONE')
        self.assertFalse(ms_warnings[0]['isContractual'])

    def test_only_the_designated_contractual_milestone_is_labeled_contractual(self):
        v1 = _upload(self.project, 'MS Update 1', date(2026, 2, 1), [
            make_activity('MS1', dur=0.0, is_milestone=True, earlyFinish='2026-03-01'),
            make_activity('MS2', dur=0.0, is_milestone=True, earlyFinish='2026-04-01'),
        ])
        v2 = _upload(self.project, 'MS Update 2', date(2026, 2, 8), [
            make_activity('MS1', dur=0.0, is_milestone=True, earlyFinish='2026-03-10'),
            make_activity('MS2', dur=0.0, is_milestone=True, earlyFinish='2026-04-10'),
        ])
        v3 = _upload(self.project, 'MS Update 3', date(2026, 2, 15), [
            make_activity('MS1', dur=0.0, is_milestone=True, earlyFinish='2026-03-20'),
            make_activity('MS2', dur=0.0, is_milestone=True, earlyFinish='2026-04-20'),
        ])
        v4 = _upload(self.project, 'MS Update 4', date(2026, 2, 22), [
            make_activity('MS1', dur=0.0, is_milestone=True, earlyFinish='2026-03-28'),
            make_activity('MS2', dur=0.0, is_milestone=True, earlyFinish='2026-04-28'),
        ])
        MilestoneDefinition.objects.create(project=self.project, activity_id='MS1', activity_name='MS1', milestone_category='CONTRACTUAL_COMPLETION')
        resp = self.client.get(f'/api/projects/{self.project.id}/delay-radar/?startVersion={v1.id}&endVersion={v4.id}')
        data = resp.json()
        ms_warnings = {w['entityId']: w for w in data['warnings'] if w['category'] == 'MILESTONE_FORECAST_DETERIORATION'}
        self.assertTrue(ms_warnings['MS1']['isContractual'])
        self.assertFalse(ms_warnings['MS2']['isContractual'])  # imported, never inferred as contractual

    def test_same_day_revision_surfaced_but_does_not_double_count_commitments(self):
        # Explicit, deterministic upload_timestamp — version_chronology's
        # own tie-break for two versions sharing a Data Date falls through
        # to upload_timestamp, then id; relying on wall-clock creation
        # order alone is flaky when both rows are created within the same
        # datetime-storage tick.
        from django.utils import timezone
        dup = _upload(self.project, 'Duplicate Date Update', date(2026, 1, 8), [make_activity('A1', dur=5.0, total_float=-6.0)])
        dup.upload_timestamp = self.v2.upload_timestamp + timezone.timedelta(hours=1)
        dup.save(update_fields=['upload_timestamp'])
        resp = self.client.get(f'/api/projects/{self.project.id}/delay-radar/?startVersion={self.v1.id}&endVersion={dup.id}')
        data = resp.json()
        periods = data['observationPeriods']
        same_day = [p for p in periods if p['isSameDayRevision']]
        self.assertEqual(len(same_day), 1)
        self.assertIn(str(self.v2.id), same_day[0]['versionIds'])
        self.assertIn(str(dup.id), same_day[0]['versionIds'])

    def test_duplicate_data_dates_are_surfaced_not_crashed_on(self):
        from django.utils import timezone
        dup = _upload(self.project, 'Duplicate Date Update', date(2026, 1, 8), [make_activity('A1', dur=5.0, total_float=-6.0)])
        dup.upload_timestamp = self.v2.upload_timestamp + timezone.timedelta(hours=1)
        dup.save(update_fields=['upload_timestamp'])
        resp = self.client.get(f'/api/projects/{self.project.id}/delay-radar/?startVersion={self.v1.id}&endVersion={dup.id}')
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIn('2026-01-08', data['dataDateConflicts'])


class DelayRadarExportApiTests(TestCase):
    """Phase 4C item 5 — Excel export endpoint, reusing the EXACT same
    build_early_warnings() call the JSON endpoint already makes (never a
    second, divergent computation)."""

    def setUp(self):
        self.project = Project.objects.create(name='Delay Radar Export API Test Project')
        self.v1 = _upload(self.project, 'Update 1', date(2026, 1, 1), [make_activity('A1', dur=5.0, total_float=10.0)])
        self.v2 = _upload(self.project, 'Update 2', date(2026, 1, 8), [make_activity('A1', dur=5.0, total_float=-5.0)])
        self.v3 = _upload(self.project, 'Update 3', date(2026, 1, 15), [make_activity('A1', dur=5.0, total_float=-8.0)])

    def test_export_returns_a_valid_xlsx(self):
        resp = self.client.get(f'/api/projects/{self.project.id}/delay-radar/export/?startVersion={self.v1.id}&endVersion={self.v3.id}')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp['Content-Type'], 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        self.assertTrue(resp.content.startswith(b'PK'))

    def test_export_with_historical_trend_included(self):
        v4 = _upload(self.project, 'Update 4', date(2026, 1, 22), [make_activity('A1', dur=5.0, total_float=-10.0)])
        resp = self.client.get(
            f'/api/projects/{self.project.id}/delay-radar/export/?startVersion={self.v1.id}&endVersion={v4.id}&includeHistoricalTrend=true'
        )
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.content.startswith(b'PK'))

    def test_export_fewer_than_two_versions_rejected(self):
        resp = self.client.get(f'/api/projects/{self.project.id}/delay-radar/export/?versionIds={self.v1.id}')
        self.assertEqual(resp.status_code, 400)

    def test_export_unknown_project_404s(self):
        resp = self.client.get('/api/projects/00000000-0000-0000-0000-000000000000/delay-radar/export/')
        self.assertEqual(resp.status_code, 404)


class DelayRadarRiskRegisterIntegrationTests(TestCase):
    """Phase 4C item 2 — reuses the EXISTING ScheduleRisk register, but
    keyed by (category, entityId) via riskKey — a real Phase 4B
    identity bug (bare entityId alone) is fixed here, confirmed by a
    dedicated regression test below. Generated warnings stay read-only
    until an authorized PATCH to the existing
    /risk-register/<risk_key>/ endpoint, using the warning's own
    riskKey, never a reconstructed or bare Activity Code."""

    def setUp(self):
        self.project = Project.objects.create(name='Delay Radar Risk Register Test Project')
        self.v1 = _upload(self.project, 'Update 1', date(2026, 1, 1), [make_activity('A1', dur=5.0, total_float=10.0)])
        self.v2 = _upload(self.project, 'Update 2', date(2026, 1, 8), [make_activity('A1', dur=5.0, total_float=-5.0)])

    def test_warning_has_no_risk_register_status_before_any_acknowledgement(self):
        resp = self.client.get(f'/api/projects/{self.project.id}/delay-radar/?startVersion={self.v1.id}&endVersion={self.v2.id}')
        data = resp.json()
        a1_warning = next(w for w in data['warnings'] if w['entityId'] == 'A1')
        self.assertIsNone(a1_warning['riskRegisterStatus'])
        self.assertEqual(a1_warning['riskKey'], 'DELAY_RADAR:FLOAT_EROSION:A1')

    def test_acknowledging_via_the_existing_risk_register_endpoint_is_reflected_on_the_warning(self):
        # Reuses the EXISTING endpoint — never a new, Delay-Radar-
        # specific persistence path. Uses the warning's OWN riskKey, not
        # a bare Activity Code.
        resp0 = self.client.get(f'/api/projects/{self.project.id}/delay-radar/?startVersion={self.v1.id}&endVersion={self.v2.id}')
        risk_key = resp0.json()['warnings'][0]['riskKey']
        patch_resp = self.client.patch(
            f'/api/projects/{self.project.id}/risk-register/{risk_key}/',
            data=json.dumps({'status': 'MONITORING', 'owner': 'Jane PM'}),
            content_type='application/json',
        )
        self.assertEqual(patch_resp.status_code, 200)

        resp = self.client.get(f'/api/projects/{self.project.id}/delay-radar/?startVersion={self.v1.id}&endVersion={self.v2.id}')
        data = resp.json()
        a1_warning = next(w for w in data['warnings'] if w['entityId'] == 'A1')
        self.assertIsNotNone(a1_warning['riskRegisterStatus'])
        self.assertEqual(a1_warning['riskRegisterStatus']['status'], 'MONITORING')
        self.assertEqual(a1_warning['riskRegisterStatus']['owner'], 'Jane PM')

    def test_acknowledging_one_warning_category_never_acknowledges_another_on_the_same_activity(self):
        # The exact bug the user flagged: A1 carries BOTH a procurement
        # risk warning and (if it were plain, non-procurement) a float
        # erosion warning — here, a procurement-classified activity AND
        # a separate, unrelated plain activity sharing float erosion,
        # to prove two DIFFERENT categories on the SAME activity id
        # never share one acknowledgement.
        v1 = _upload(self.project, 'Cat Update 1', date(2026, 2, 1), [
            make_activity('P1', name='Deliver equipment to site', dur=5.0, total_float=10.0),
        ])
        v2 = _upload(self.project, 'Cat Update 2', date(2026, 2, 8), [
            make_activity('P1', name='Deliver equipment to site', dur=5.0, total_float=-5.0),
        ])
        resp0 = self.client.get(f'/api/projects/{self.project.id}/delay-radar/?startVersion={v1.id}&endVersion={v2.id}')
        data0 = resp0.json()
        procurement_warning = next(w for w in data0['warnings'] if w['entityId'] == 'P1' and w['category'] == 'PROCUREMENT_RISK')
        self.assertEqual(procurement_warning['riskKey'], 'DELAY_RADAR:PROCUREMENT_RISK:P1')

        # Acknowledge ONLY the procurement risk key.
        self.client.patch(
            f'/api/projects/{self.project.id}/risk-register/{procurement_warning["riskKey"]}/',
            data=json.dumps({'status': 'MONITORING'}), content_type='application/json',
        )
        # A DIFFERENT category key for the SAME activity id must remain unacknowledged.
        other_key = 'DELAY_RADAR:FLOAT_EROSION:P1'
        self.assertFalse(ScheduleRisk.objects.filter(project=self.project, risk_key=other_key).exists())
        self.assertTrue(ScheduleRisk.objects.filter(project=self.project, risk_key=procurement_warning['riskKey']).exists())

    def test_delay_radar_risk_key_never_collides_with_the_existing_risk_register_endpoint(self):
        # risk_register.py's OWN acknowledgements (via the SAME PATCH
        # endpoint, outside Delay Radar) use a bare Activity Code —
        # confirm that a Delay Radar acknowledgement never shows up
        # when looked up by that bare code.
        resp0 = self.client.get(f'/api/projects/{self.project.id}/delay-radar/?startVersion={self.v1.id}&endVersion={self.v2.id}')
        risk_key = resp0.json()['warnings'][0]['riskKey']
        self.client.patch(
            f'/api/projects/{self.project.id}/risk-register/{risk_key}/',
            data=json.dumps({'status': 'MONITORING'}), content_type='application/json',
        )
        self.assertFalse(ScheduleRisk.objects.filter(project=self.project, risk_key='A1').exists())

    def test_acknowledgement_is_idempotent_never_creates_a_second_row(self):
        # ScheduleRisk's own unique_together = [('project', 'risk_key')]
        # plus project_risk_detail's get_or_create already guarantee this
        # structurally — this regression test proves it end-to-end for a
        # Delay Radar composite key specifically, not just the bare-code
        # case the pre-existing risk register already relies on.
        resp0 = self.client.get(f'/api/projects/{self.project.id}/delay-radar/?startVersion={self.v1.id}&endVersion={self.v2.id}')
        risk_key = resp0.json()['warnings'][0]['riskKey']
        for status in ('MONITORING', 'MONITORING', 'MITIGATION_PLANNED'):
            resp = self.client.patch(
                f'/api/projects/{self.project.id}/risk-register/{risk_key}/',
                data=json.dumps({'status': status}), content_type='application/json',
            )
            self.assertEqual(resp.status_code, 200)
        self.assertEqual(ScheduleRisk.objects.filter(project=self.project, risk_key=risk_key).count(), 1)
        self.assertEqual(ScheduleRisk.objects.get(project=self.project, risk_key=risk_key).status, 'MITIGATION_PLANNED')

    def test_a_preexisting_manually_created_risk_is_never_touched_by_delay_radar(self):
        # A scheduler may have ALREADY created a bare-Activity-Code risk
        # (A1) via the pre-existing Risk Register workflow, entirely
        # independent of Delay Radar. Confirm Delay Radar's own GET/PATCH
        # traffic (composite DELAY_RADAR:category:entityId keys) never
        # reads, modifies, or reports status against that manually
        # created row.
        manual_risk = ScheduleRisk.objects.create(project=self.project, risk_key='A1', status='MITIGATION_IN_PROGRESS', owner='Manual Scheduler')
        resp = self.client.get(f'/api/projects/{self.project.id}/delay-radar/?startVersion={self.v1.id}&endVersion={self.v2.id}')
        a1_warning = next(w for w in resp.json()['warnings'] if w['entityId'] == 'A1')
        # The warning's own riskRegisterStatus must come from ITS composite
        # key only, never incorrectly reflect the pre-existing manual row.
        self.assertIsNone(a1_warning['riskRegisterStatus'])
        manual_risk.refresh_from_db()
        self.assertEqual(manual_risk.status, 'MITIGATION_IN_PROGRESS')
        self.assertEqual(manual_risk.owner, 'Manual Scheduler')
        # Acknowledging the Delay Radar warning must not alter the manual row.
        self.client.patch(
            f'/api/projects/{self.project.id}/risk-register/{a1_warning["riskKey"]}/',
            data=json.dumps({'status': 'MONITORING'}), content_type='application/json',
        )
        manual_risk.refresh_from_db()
        self.assertEqual(manual_risk.status, 'MITIGATION_IN_PROGRESS')
        self.assertEqual(manual_risk.owner, 'Manual Scheduler')

    def test_same_composite_risk_key_in_two_projects_never_cross_contaminates(self):
        # Two different projects can independently produce the exact
        # same composite key text (DELAY_RADAR:FLOAT_EROSION:A1, since
        # both use activity code "A1") — each project's own
        # get_or_create(project=..., risk_key=...) must scope strictly
        # by project, never leaking one project's acknowledgement into
        # the other's register.
        other_project = Project.objects.create(name='Delay Radar Risk Register Test Project 2')
        other_v1 = _upload(other_project, 'Update 1', date(2026, 1, 1), [make_activity('A1', dur=5.0, total_float=10.0)])
        other_v2 = _upload(other_project, 'Update 2', date(2026, 1, 8), [make_activity('A1', dur=5.0, total_float=-5.0)])

        resp0 = self.client.get(f'/api/projects/{self.project.id}/delay-radar/?startVersion={self.v1.id}&endVersion={self.v2.id}')
        risk_key = resp0.json()['warnings'][0]['riskKey']
        self.assertEqual(risk_key, 'DELAY_RADAR:FLOAT_EROSION:A1')

        self.client.patch(
            f'/api/projects/{self.project.id}/risk-register/{risk_key}/',
            data=json.dumps({'status': 'MONITORING'}), content_type='application/json',
        )

        other_resp = self.client.get(f'/api/projects/{other_project.id}/delay-radar/?startVersion={other_v1.id}&endVersion={other_v2.id}')
        other_warning = next(w for w in other_resp.json()['warnings'] if w['entityId'] == 'A1')
        self.assertEqual(other_warning['riskKey'], risk_key)  # same TEXT, different project scope
        self.assertIsNone(other_warning['riskRegisterStatus'])  # never contaminated by project 1's acknowledgement

    def test_generated_warnings_never_create_a_risk_register_row_on_their_own(self):
        # A GET must never silently create a ScheduleRisk row just by
        # computing warnings — only an explicit PATCH does.
        self.client.get(f'/api/projects/{self.project.id}/delay-radar/?startVersion={self.v1.id}&endVersion={self.v2.id}')
        self.assertEqual(ScheduleRisk.objects.filter(project=self.project).count(), 0)

    def test_viewer_role_cannot_acknowledge_a_warning(self):
        # VIEWER may see warnings (GET already works for them) but
        # cannot mutate the risk register — generated warnings remain
        # read-only to anyone below SCHEDULER.
        from django.contrib.auth.models import User
        viewer = User.objects.create_user('viewer_only')
        self.client.force_login(viewer)
        resp = self.client.patch(
            f'/api/projects/{self.project.id}/risk-register/DELAY_RADAR:FLOAT_EROSION:A1/',
            data=json.dumps({'status': 'MONITORING'}),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 403)


class DelayRadarHistoricalTrendApiTests(TestCase):
    def setUp(self):
        self.project = Project.objects.create(name='Delay Radar Trend Test Project')
        self.v1 = _upload(self.project, 'Update 1', date(2026, 1, 1), [make_activity('A1', dur=5.0, total_float=10.0)])
        self.v2 = _upload(self.project, 'Update 2', date(2026, 1, 8), [make_activity('A1', dur=5.0, total_float=-5.0)])
        self.v3 = _upload(self.project, 'Update 3', date(2026, 1, 15), [make_activity('A1', dur=5.0, total_float=-8.0)])

    def test_historical_trend_omitted_by_default(self):
        resp = self.client.get(f'/api/projects/{self.project.id}/delay-radar/?startVersion={self.v1.id}&endVersion={self.v3.id}')
        self.assertIsNone(resp.json()['historicalTrend'])

    def test_historical_trend_included_when_explicitly_requested(self):
        resp = self.client.get(f'/api/projects/{self.project.id}/delay-radar/?startVersion={self.v1.id}&endVersion={self.v3.id}&includeHistoricalTrend=true')
        data = resp.json()
        self.assertIsNotNone(data['historicalTrend'])
        self.assertTrue(data['historicalTrend']['available'])
        persistent_ids = {w['entityId'] for w in data['historicalTrend']['persistent']}
        self.assertIn('A1', persistent_ids)


@override_settings(AUTO_AUTH_TEST_USER=False)
class DelayRadarPermissionTests(TestCase):
    def test_unauthenticated_refused(self):
        project = Project.objects.create(name='Delay Radar Perm Project')
        v1 = _upload(project, 'A', date(2026, 1, 1), [])
        v2 = _upload(project, 'B', date(2026, 1, 8), [])
        resp = self.client.get(f'/api/projects/{project.id}/delay-radar/?startVersion={v1.id}&endVersion={v2.id}')
        self.assertEqual(resp.status_code, 401)

    def test_export_unauthenticated_refused(self):
        project = Project.objects.create(name='Delay Radar Export Perm Project')
        v1 = _upload(project, 'A', date(2026, 1, 1), [])
        v2 = _upload(project, 'B', date(2026, 1, 8), [])
        resp = self.client.get(f'/api/projects/{project.id}/delay-radar/export/?startVersion={v1.id}&endVersion={v2.id}')
        self.assertEqual(resp.status_code, 401)
