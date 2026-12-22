"""
Cross-project security — ScheduleIQ 2.0 Phase 5D.

Every test here runs with PROJECT_ACCESS_CONTROL_ENFORCED=True in an
ISOLATED TEST DATABASE ONLY (never the real dev environment — see
project_access.py's own docstring: the real environment keeps
enforcement disabled until a separate, explicit decision). The point of
these tests is to prove the SINGLE centralized change in
permissions.require_role() actually protects endpoints that were NEVER
individually wired for project membership — not just the 2 endpoints
Phase 5B/5C explicitly touched.
"""
import json
from datetime import date

from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from scheduler.models import Project, ProjectMembership, RecoveryScenario, ScheduleUpload, ThresholdProfile, UserProfile
from .fixtures import make_activity


def _user_with_role(username, role):
    user = User.objects.create_user(username)
    UserProfile.objects.filter(user=user).update(role=role)
    user.refresh_from_db()
    return user


@override_settings(PROJECT_ACCESS_CONTROL_ENFORCED=True, AUTO_AUTH_TEST_USER=False)
class CrossProjectSecurityTests(TestCase):
    def setUp(self):
        self.project_a = Project.objects.create(name='Project A')
        self.project_b = Project.objects.create(name='Project B')
        self.version_a = ScheduleUpload.objects.create(
            project=self.project_a, original_filename='a.xer', file_type='XER', data_date=date(2026, 1, 1),
            activities_json=[make_activity('A1', dur=5.0, total_float=10.0)],
        )
        self.version_b = ScheduleUpload.objects.create(
            project=self.project_b, original_filename='b.xer', file_type='XER', data_date=date(2026, 1, 1),
            activities_json=[make_activity('B1', dur=5.0, total_float=10.0)],
        )
        self.scenario_b = RecoveryScenario.objects.create(
            project=self.project_b, schedule_upload=self.version_b, name='B Scenario', assumptions=[],
            result={'available': True, 'recoveryDays': 3},
        )

        self.user_a = _user_with_role('user_a', 'SCHEDULER')
        ProjectMembership.objects.create(user=self.user_a, project=self.project_a)
        self.user_b = _user_with_role('user_b', 'SCHEDULER')
        ProjectMembership.objects.create(user=self.user_b, project=self.project_b)
        self.admin = _user_with_role('platform_admin', 'ADMINISTRATOR')

    # --- Authorized / unauthorized access, direct ID substitution -------

    def test_authorized_user_can_access_their_own_project_version(self):
        self.client.force_login(self.user_a)
        resp = self.client.get(f'/api/projects/{self.project_a.id}/versions/')
        self.assertEqual(resp.status_code, 200)

    def test_unauthorized_user_cannot_access_an_unassigned_project_version_endpoint(self):
        # project_version_detail was NEVER individually wired for
        # membership in any of Phase 5B/5C/5D's own code -- this proves
        # the CENTRAL require_role() change alone protects it.
        self.client.force_login(self.user_a)
        resp = self.client.patch(
            f'/api/projects/{self.project_b.id}/versions/{self.version_b.id}/',
            data=json.dumps({'versionLabel': 'Hacked'}), content_type='application/json',
        )
        self.assertEqual(resp.status_code, 403)

    def test_direct_project_id_substitution_in_an_export_endpoint_is_refused(self):
        # project_baseline_progress_export -- also never individually wired.
        self.client.force_login(self.user_a)
        resp = self.client.get(f'/api/projects/{self.project_b.id}/baseline-progress/export/')
        self.assertEqual(resp.status_code, 403)

    def test_scenario_id_substitution_cannot_leak_another_projects_scenario(self):
        # User A is authorized for Project A, but requests Project A's
        # own URL while trying to reference Project B's scenario id --
        # must 404 (pre-existing project=project scoping), never leak it.
        self.client.force_login(self.user_a)
        resp = self.client.get(f'/api/projects/{self.project_a.id}/recovery-scenarios/{self.scenario_b.id}/')
        self.assertEqual(resp.status_code, 404)

    def test_risk_key_composite_identity_never_crosses_projects(self):
        # Reuses the same real risk-register PATCH endpoint; confirmed
        # structurally in test_project_ai_copilot_api.py's own
        # cross-project composite-key test -- re-verified here under
        # ACTUAL enforcement, not just the identity-string check.
        self.client.force_login(self.user_a)
        resp = self.client.patch(
            f'/api/projects/{self.project_b.id}/risk-register/A1/',
            data=json.dumps({'status': 'MONITORING'}), content_type='application/json',
        )
        self.assertEqual(resp.status_code, 403)

    # --- Unauthorized mutation/deletion ----------------------------------

    def test_unauthorized_user_cannot_delete_an_unassigned_projects_version(self):
        self.client.force_login(self.user_a)
        resp = self.client.delete(f'/api/projects/{self.project_b.id}/versions/{self.version_b.id}/')
        self.assertEqual(resp.status_code, 403)

    # --- AI evidence retrieval, legacy AI endpoints ----------------------

    def test_copilot_evidence_retrieval_refused_for_an_unassigned_project(self):
        self.client.force_login(self.user_a)
        resp = self.client.post(
            f'/api/projects/{self.project_b.id}/copilot/', data=json.dumps({'question': 'x'}), content_type='application/json',
        )
        self.assertEqual(resp.status_code, 403)

    def test_legacy_ai_review_also_refused_without_a_single_line_changed_in_that_view(self):
        # project_ai_review has NEVER been touched for project-membership
        # logic in Phase 5B/5C/5D -- only its external-AI authorization
        # gate was added in 5A/5B. This proves the central require_role()
        # change alone extends coverage to it too.
        self.client.force_login(self.user_a)
        resp = self.client.get(f'/api/projects/{self.project_b.id}/ai-review/')
        self.assertEqual(resp.status_code, 403)

    def test_legacy_ai_chat_also_refused(self):
        self.client.force_login(self.user_a)
        resp = self.client.post(
            f'/api/projects/{self.project_b.id}/ai-chat/', data=json.dumps({'question': 'x'}), content_type='application/json',
        )
        self.assertEqual(resp.status_code, 403)

    # --- Project listing filtering ---------------------------------------

    def test_project_listing_shows_only_the_users_own_authorized_projects(self):
        self.client.force_login(self.user_a)
        resp = self.client.get('/api/projects/')
        names = {p['name'] for p in resp.json()['projects']}
        self.assertEqual(names, {'Project A'})

    # --- Global administrator access --------------------------------------

    def test_global_administrator_reaches_every_project_regardless_of_membership(self):
        self.client.force_login(self.admin)
        for project in (self.project_a, self.project_b):
            resp = self.client.get(f'/api/projects/{project.id}/versions/')
            self.assertEqual(resp.status_code, 200)

    # --- Role restrictions after membership assignment ---------------------

    def test_membership_never_elevates_a_viewers_role_to_scheduler(self):
        viewer_member = _user_with_role('viewer_member', 'VIEWER')
        ProjectMembership.objects.create(user=viewer_member, project=self.project_a)
        self.client.force_login(viewer_member)
        # Membership grants ACCESS to Project A, but the role floor
        # (SCHEDULER for a version PATCH) is a SEPARATE, still-enforced check.
        resp = self.client.patch(
            f'/api/projects/{self.project_a.id}/versions/{self.version_a.id}/',
            data=json.dumps({'versionLabel': 'x'}), content_type='application/json',
        )
        self.assertEqual(resp.status_code, 403)
        # The SAME user CAN still reach a VIEWER-level endpoint on that project.
        read_resp = self.client.get(f'/api/projects/{self.project_a.id}/versions/')
        self.assertEqual(read_resp.status_code, 200)

    # --- Membership revocation ---------------------------------------------

    def test_revoked_membership_immediately_denies_further_access(self):
        self.client.force_login(self.user_a)
        ok = self.client.get(f'/api/projects/{self.project_a.id}/versions/')
        self.assertEqual(ok.status_code, 200)

        ProjectMembership.objects.filter(user=self.user_a, project=self.project_a).delete()

        denied = self.client.get(f'/api/projects/{self.project_a.id}/versions/')
        self.assertEqual(denied.status_code, 403)

    # --- Membership administration itself -----------------------------------

    def test_non_administrator_member_cannot_manage_their_own_projects_membership(self):
        self.client.force_login(self.user_a)
        resp = self.client.get(f'/api/projects/{self.project_a.id}/members/')
        self.assertEqual(resp.status_code, 403)

    def test_administrator_can_manage_membership_for_a_project_they_have_no_membership_row_for(self):
        # Administrators bypass the membership check entirely (see
        # user_can_access_project) -- confirmed even for the membership
        # ADMIN endpoint itself, on a project with zero ProjectMembership rows.
        self.client.force_login(self.admin)
        resp = self.client.get(f'/api/projects/{self.project_b.id}/members/')
        self.assertEqual(resp.status_code, 200)

    # --- Stale conversation context under enforcement -----------------------

    def test_stale_conversation_context_from_a_now_unauthorized_project_is_still_refused(self):
        self.client.force_login(self.user_a)
        stale_context = {
            'previousProjectId': str(self.project_b.id), 'previousVersionId': str(self.version_b.id),
            'previousIntent': 'priority_risks', 'previousEntityIds': ['B1'],
        }
        resp = self.client.post(
            f'/api/projects/{self.project_b.id}/copilot/',
            data=json.dumps({'question': 'Tell me more.', 'conversationContext': stale_context}), content_type='application/json',
        )
        self.assertEqual(resp.status_code, 403)

    # --- Unauthenticated requests are refused everywhere, not just the pk-matching ones ---

    def test_unauthenticated_request_refused_before_any_project_check(self):
        resp = self.client.get(f'/api/projects/{self.project_a.id}/versions/')
        self.assertEqual(resp.status_code, 401)

    # --- The membership gate fails CLOSED, never silently open, when a
    # project-scoped pk can't be resolved to a real Project ---------------

    def test_a_project_scoped_route_with_a_nonexistent_project_id_is_404_not_silently_allowed(self):
        self.client.force_login(self.user_a)
        fake_id = '00000000-0000-0000-0000-000000000000'
        resp = self.client.get(f'/api/projects/{fake_id}/versions/')
        self.assertEqual(resp.status_code, 404)

    def test_a_project_scoped_route_with_a_nonexistent_project_id_is_404_even_for_an_administrator(self):
        self.client.force_login(self.admin)
        fake_id = '00000000-0000-0000-0000-000000000000'
        resp = self.client.get(f'/api/projects/{fake_id}/versions/')
        self.assertEqual(resp.status_code, 404)

    def test_threshold_profile_pk_is_never_mistaken_for_a_project_id(self):
        """threshold_profile_detail's `pk` names a ThresholdProfile, not a
        Project — it must be explicitly opted OUT (project_pk_kwarg=None),
        never relying on an empty Project lookup to infer that."""
        profile = ThresholdProfile.objects.create(name='Test Profile', created_by='user_a')
        self.client.force_login(self.user_a)
        resp = self.client.get(f'/api/threshold-profiles/{profile.id}/')
        self.assertEqual(resp.status_code, 200)
