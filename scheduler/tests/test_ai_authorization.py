"""
External AI authorization — ScheduleIQ 2.0 Phase 5A. Pins the fail-closed
contract: BOTH the app-level setting AND the project-level flag must be
true before external_ai.authorize_external_ai() allows a call. Never
contacts a real provider — these are pure gate-logic tests.
"""
from django.test import SimpleTestCase, TestCase, override_settings

from scheduler.ai_authorization import authorize_external_ai, is_external_ai_enabled_for_app
from scheduler.models import Project


class AppLevelSettingTests(SimpleTestCase):
    def test_defaults_to_disabled_when_setting_is_absent(self):
        self.assertFalse(is_external_ai_enabled_for_app())

    @override_settings(EXTERNAL_AI_PROCESSING_ENABLED=True)
    def test_enabled_when_explicitly_set_true(self):
        self.assertTrue(is_external_ai_enabled_for_app())

    @override_settings(EXTERNAL_AI_PROCESSING_ENABLED=False)
    def test_explicitly_false_stays_disabled(self):
        self.assertFalse(is_external_ai_enabled_for_app())


class AuthorizeExternalAiTests(TestCase):
    def setUp(self):
        self.project = Project.objects.create(name='AI Authorization Test Project')

    def test_denied_by_default_both_conditions_missing(self):
        result = authorize_external_ai(self.project)
        self.assertFalse(result.allowed)
        self.assertFalse(result.app_level_enabled)
        self.assertFalse(result.project_authorized)
        self.assertIn('not enabled for this application', result.reason)
        self.assertIn('not explicitly authorized', result.reason)

    @override_settings(EXTERNAL_AI_PROCESSING_ENABLED=True)
    def test_denied_when_app_enabled_but_project_not_authorized(self):
        result = authorize_external_ai(self.project)
        self.assertFalse(result.allowed)
        self.assertTrue(result.app_level_enabled)
        self.assertFalse(result.project_authorized)
        self.assertIn('This project is not explicitly authorized', result.reason)

    def test_denied_when_project_authorized_but_app_disabled(self):
        self.project.external_ai_authorized = True
        self.project.save(update_fields=['external_ai_authorized'])
        result = authorize_external_ai(self.project)
        self.assertFalse(result.allowed)
        self.assertFalse(result.app_level_enabled)
        self.assertTrue(result.project_authorized)
        self.assertEqual(result.reason, 'External AI processing is not enabled for this application.')

    @override_settings(EXTERNAL_AI_PROCESSING_ENABLED=True)
    def test_allowed_only_when_both_conditions_are_true(self):
        self.project.external_ai_authorized = True
        self.project.save(update_fields=['external_ai_authorized'])
        result = authorize_external_ai(self.project)
        self.assertTrue(result.allowed)
        self.assertIsNone(result.reason)

    def test_to_dict_never_leaks_more_than_the_four_documented_fields(self):
        result = authorize_external_ai(self.project)
        d = result.to_dict()
        self.assertEqual(set(d.keys()), {'allowed', 'appLevelEnabled', 'projectAuthorized', 'reason'})

    def test_external_ai_authorized_defaults_to_false_on_a_new_project(self):
        # Confirms the migration's own default — a project created with
        # no explicit value must never default to authorized.
        fresh = Project.objects.create(name='Fresh Project')
        self.assertFalse(fresh.external_ai_authorized)
