"""
Project-level access authorization — ScheduleIQ 2.0 Phase 5B item 3.
Pins the fail-open-by-default contract and the "Administrator never
locked out" guarantee.
"""
from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from scheduler.models import Project, ProjectMembership, UserProfile
from scheduler.project_access import authorized_project_ids_for, is_project_access_control_enforced, user_can_access_project


def _user_with_role(username, role):
    user = User.objects.create_user(username)
    UserProfile.objects.filter(user=user).update(role=role)
    user.refresh_from_db()
    return user


class EnforcementDefaultTests(TestCase):
    def test_defaults_to_not_enforced(self):
        self.assertFalse(is_project_access_control_enforced())

    @override_settings(PROJECT_ACCESS_CONTROL_ENFORCED=True)
    def test_explicitly_enabled_via_setting(self):
        self.assertTrue(is_project_access_control_enforced())


class UserCanAccessProjectTests(TestCase):
    def setUp(self):
        self.project = Project.objects.create(name='Access Test Project')

    def test_every_role_passes_when_enforcement_is_off(self):
        viewer = _user_with_role('viewer1', 'VIEWER')
        self.assertTrue(user_can_access_project(viewer, self.project))

    @override_settings(PROJECT_ACCESS_CONTROL_ENFORCED=True)
    def test_administrator_always_passes_even_with_no_membership_row(self):
        admin = _user_with_role('admin1', 'ADMINISTRATOR')
        self.assertFalse(ProjectMembership.objects.filter(user=admin, project=self.project).exists())
        self.assertTrue(user_can_access_project(admin, self.project))

    @override_settings(PROJECT_ACCESS_CONTROL_ENFORCED=True)
    def test_viewer_without_membership_is_denied_once_enforced(self):
        viewer = _user_with_role('viewer2', 'VIEWER')
        self.assertFalse(user_can_access_project(viewer, self.project))

    @override_settings(PROJECT_ACCESS_CONTROL_ENFORCED=True)
    def test_scheduler_with_explicit_membership_is_allowed(self):
        scheduler_user = _user_with_role('scheduler1', 'SCHEDULER')
        ProjectMembership.objects.create(user=scheduler_user, project=self.project)
        self.assertTrue(user_can_access_project(scheduler_user, self.project))

    @override_settings(PROJECT_ACCESS_CONTROL_ENFORCED=True)
    def test_membership_on_a_different_project_does_not_grant_this_one(self):
        other_project = Project.objects.create(name='Other Access Project')
        scheduler_user = _user_with_role('scheduler2', 'SCHEDULER')
        ProjectMembership.objects.create(user=scheduler_user, project=other_project)
        self.assertFalse(user_can_access_project(scheduler_user, self.project))

    def test_accepts_a_bare_project_id_not_only_an_instance(self):
        viewer = _user_with_role('viewer3', 'VIEWER')
        self.assertTrue(user_can_access_project(viewer, str(self.project.id)))


class AuthorizedProjectIdsForTests(TestCase):
    def setUp(self):
        self.p1 = Project.objects.create(name='P1')
        self.p2 = Project.objects.create(name='P2')

    def test_returns_none_when_not_enforced_meaning_skip_filtering(self):
        viewer = _user_with_role('viewer4', 'VIEWER')
        self.assertIsNone(authorized_project_ids_for(viewer))

    @override_settings(PROJECT_ACCESS_CONTROL_ENFORCED=True)
    def test_returns_none_for_administrator_meaning_every_project(self):
        admin = _user_with_role('admin2', 'ADMINISTRATOR')
        self.assertIsNone(authorized_project_ids_for(admin))

    @override_settings(PROJECT_ACCESS_CONTROL_ENFORCED=True)
    def test_restricted_user_gets_only_their_own_memberships(self):
        viewer = _user_with_role('viewer5', 'VIEWER')
        ProjectMembership.objects.create(user=viewer, project=self.p1)
        ids = list(authorized_project_ids_for(viewer))
        self.assertEqual(ids, [self.p1.id])


class ProjectMembershipModelTests(TestCase):
    def test_migration_creates_no_rows(self):
        # The explicit "no silent mass-assignment" guarantee.
        self.assertEqual(ProjectMembership.objects.count(), 0)

    def test_unique_together_prevents_duplicate_membership_rows(self):
        project = Project.objects.create(name='Dup Test')
        user = User.objects.create_user('dup_user')
        ProjectMembership.objects.create(user=user, project=project)
        with self.assertRaises(Exception):
            ProjectMembership.objects.create(user=user, project=project)
