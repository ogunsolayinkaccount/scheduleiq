"""
Project membership administrative workflow + enforcement wiring —
ScheduleIQ 2.0 Phase 5B item 3.
"""
import json

from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from scheduler.models import AuditLog, Project, ProjectMembership, ScheduleUpload, UserProfile
from .fixtures import make_activity


def _user_with_role(username, role):
    user = User.objects.create_user(username)
    UserProfile.objects.filter(user=user).update(role=role)
    user.refresh_from_db()
    return user


class ProjectMembersApiTests(TestCase):
    def setUp(self):
        self.project = Project.objects.create(name='Members API Test Project')

    def test_administrator_can_grant_membership(self):
        target = User.objects.create_user('grantee1')
        resp = self.client.post(
            f'/api/projects/{self.project.id}/members/', data=json.dumps({'username': 'grantee1'}), content_type='application/json',
        )
        self.assertEqual(resp.status_code, 201)
        self.assertTrue(ProjectMembership.objects.filter(user=target, project=self.project).exists())

    def test_granting_twice_is_idempotent_not_a_duplicate(self):
        User.objects.create_user('grantee2')
        self.client.post(f'/api/projects/{self.project.id}/members/', data=json.dumps({'username': 'grantee2'}), content_type='application/json')
        resp2 = self.client.post(f'/api/projects/{self.project.id}/members/', data=json.dumps({'username': 'grantee2'}), content_type='application/json')
        self.assertEqual(resp2.status_code, 200)
        self.assertEqual(ProjectMembership.objects.filter(project=self.project).count(), 1)

    def test_granting_to_an_unknown_username_404s(self):
        resp = self.client.post(f'/api/projects/{self.project.id}/members/', data=json.dumps({'username': 'does_not_exist'}), content_type='application/json')
        self.assertEqual(resp.status_code, 404)

    def test_list_and_revoke(self):
        User.objects.create_user('grantee3')
        post_resp = self.client.post(f'/api/projects/{self.project.id}/members/', data=json.dumps({'username': 'grantee3'}), content_type='application/json')
        membership_id = post_resp.json()['id']

        list_resp = self.client.get(f'/api/projects/{self.project.id}/members/')
        self.assertEqual(len(list_resp.json()['members']), 1)

        del_resp = self.client.delete(f'/api/projects/{self.project.id}/members/{membership_id}/')
        self.assertEqual(del_resp.status_code, 200)
        self.assertEqual(ProjectMembership.objects.filter(project=self.project).count(), 0)

    def test_grant_and_revoke_are_both_recorded_in_the_existing_audit_log(self):
        User.objects.create_user('grantee_audit')
        post_resp = self.client.post(f'/api/projects/{self.project.id}/members/', data=json.dumps({'username': 'grantee_audit'}), content_type='application/json')
        membership_id = post_resp.json()['id']
        self.assertTrue(AuditLog.objects.filter(action='PROJECT_MEMBERSHIP_GRANTED', object_id=str(self.project.id)).exists())

        self.client.delete(f'/api/projects/{self.project.id}/members/{membership_id}/')
        self.assertTrue(AuditLog.objects.filter(action='PROJECT_MEMBERSHIP_REVOKED', object_id=str(self.project.id)).exists())

    @override_settings(AUTO_AUTH_TEST_USER=False)
    def test_scheduler_role_cannot_manage_membership(self):
        scheduler_user = _user_with_role('sched_mgmt', 'SCHEDULER')
        self.client.force_login(scheduler_user)
        User.objects.create_user('grantee4')
        resp = self.client.post(f'/api/projects/{self.project.id}/members/', data=json.dumps({'username': 'grantee4'}), content_type='application/json')
        self.assertEqual(resp.status_code, 403)

    @override_settings(AUTO_AUTH_TEST_USER=False)
    def test_unauthenticated_refused(self):
        resp = self.client.get(f'/api/projects/{self.project.id}/members/')
        self.assertEqual(resp.status_code, 401)


@override_settings(PROJECT_ACCESS_CONTROL_ENFORCED=True, AUTO_AUTH_TEST_USER=False)
class ProjectListingEnforcementTests(TestCase):
    def setUp(self):
        self.p1 = Project.objects.create(name='Enforced P1')
        self.p2 = Project.objects.create(name='Enforced P2')

    def test_restricted_viewer_sees_only_authorized_projects(self):
        viewer = _user_with_role('listing_viewer', 'VIEWER')
        ProjectMembership.objects.create(user=viewer, project=self.p1)
        self.client.force_login(viewer)
        resp = self.client.get('/api/projects/')
        names = {p['name'] for p in resp.json()['projects']}
        self.assertEqual(names, {'Enforced P1'})

    def test_administrator_sees_every_project_regardless_of_membership(self):
        admin = _user_with_role('listing_admin', 'ADMINISTRATOR')
        self.client.force_login(admin)
        resp = self.client.get('/api/projects/')
        names = {p['name'] for p in resp.json()['projects']}
        self.assertEqual(names, {'Enforced P1', 'Enforced P2'})


@override_settings(PROJECT_ACCESS_CONTROL_ENFORCED=True, AUTO_AUTH_TEST_USER=False)
class CopilotEnforcementTests(TestCase):
    def setUp(self):
        self.project = Project.objects.create(name='Copilot Enforcement Project')
        ScheduleUpload.objects.create(
            project=self.project, original_filename='v.xer', file_type='XER',
            activities_json=[make_activity('A1', dur=5.0, total_float=10.0)],
        )

    def test_scheduler_without_membership_is_refused_before_evidence_retrieval(self):
        scheduler_user = _user_with_role('copilot_sched', 'SCHEDULER')
        self.client.force_login(scheduler_user)
        resp = self.client.post(
            f'/api/projects/{self.project.id}/copilot/', data=json.dumps({'question': 'What is the risk?'}), content_type='application/json',
        )
        self.assertEqual(resp.status_code, 403)

    def test_scheduler_with_explicit_membership_is_allowed(self):
        scheduler_user = _user_with_role('copilot_sched2', 'SCHEDULER')
        ProjectMembership.objects.create(user=scheduler_user, project=self.project)
        self.client.force_login(scheduler_user)
        resp = self.client.post(
            f'/api/projects/{self.project.id}/copilot/', data=json.dumps({'question': 'What is the risk?'}), content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200)
