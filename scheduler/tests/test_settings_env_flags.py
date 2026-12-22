"""
Confirms EXTERNAL_AI_PROCESSING_ENABLED and PROJECT_ACCESS_CONTROL_ENFORCED
are genuinely DEFINED Django settings (not silently missing and only
appearing to work via a getattr(..., False) default elsewhere) and that
their real, un-overridden value in this test environment is the fail-
closed default — settings.py itself is only ever loaded once per process,
so this cannot re-exercise the env-var-parsing line directly, but it does
pin the contract every call site (ai_authorization.py, project_access.py)
actually depends on.
"""
from django.conf import settings
from django.test import SimpleTestCase


class ExternalAiAndProjectAccessSettingsAreRealTests(SimpleTestCase):
    def test_external_ai_processing_enabled_is_a_real_defined_setting(self):
        self.assertTrue(hasattr(settings, 'EXTERNAL_AI_PROCESSING_ENABLED'))
        self.assertIsInstance(settings.EXTERNAL_AI_PROCESSING_ENABLED, bool)

    def test_project_access_control_enforced_is_a_real_defined_setting(self):
        self.assertTrue(hasattr(settings, 'PROJECT_ACCESS_CONTROL_ENFORCED'))
        self.assertIsInstance(settings.PROJECT_ACCESS_CONTROL_ENFORCED, bool)

    def test_both_default_to_disabled_without_an_override(self):
        # No EXTERNAL_AI_PROCESSING_ENABLED/PROJECT_ACCESS_CONTROL_ENFORCED
        # env var is set in this test process, so both must be False here —
        # exactly the real dev environment's current, deliberate state.
        self.assertFalse(settings.EXTERNAL_AI_PROCESSING_ENABLED)
        self.assertFalse(settings.PROJECT_ACCESS_CONTROL_ENFORCED)
