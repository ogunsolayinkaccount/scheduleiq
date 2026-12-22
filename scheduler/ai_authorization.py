"""
External AI provider authorization — ScheduleIQ 2.0 Phase 5A.

A FAIL-CLOSED gate, deliberately SEPARATE from scheduler/ai/__init__.py's
own get_provider() selection. get_provider() only answers "which provider
CLASS is available" from AI_PROVIDER/OPENAI_API_KEY environment variables
— an existing AI_PROVIDER=openai configuration with a real API key is
NEVER, by itself, authorization to transmit a real project's evidence to
that provider. Three independent conditions must ALL be true before any
external call is made:

  1. App-level: settings.EXTERNAL_AI_PROCESSING_ENABLED is True. This is
     a SEPARATE Django setting from AI_PROVIDER — an operator must
     explicitly turn external processing on for the whole application,
     not merely configure a provider. Defaults to False (never set True
     by this phase's own code — enabling it is a separate, deliberate
     operational decision outside this change).
  2. Project-level: project.external_ai_authorized is True (see
     models.py) — explicit, per-project authorization, defaulting False.
  3. User-level: the request is authenticated and meets the endpoint's
     own @require_role floor (enforced by the view's decorator BEFORE
     this function is ever called) — this module does not re-implement
     that check, only documents it as the third required condition.

Any missing condition denies the request BEFORE a provider.complete()
call is made — callers must call authorize_external_ai() and skip the
provider entirely when `allowed` is False, falling back to the
deterministic summary instead (see copilot_evidence.py).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from django.conf import settings


@dataclass
class ExternalAIAuthorization:
    allowed: bool
    app_level_enabled: bool
    project_authorized: bool
    reason: Optional[str]

    def to_dict(self) -> dict:
        return {
            'allowed': self.allowed,
            'appLevelEnabled': self.app_level_enabled,
            'projectAuthorized': self.project_authorized,
            'reason': self.reason,
        }


def is_external_ai_enabled_for_app() -> bool:
    """Reads the app-level switch. Fail-closed: absent/unset/anything
    other than a real truthy setting means disabled — never defaults to
    enabled."""
    return bool(getattr(settings, 'EXTERNAL_AI_PROCESSING_ENABLED', False))


def authorize_external_ai(project) -> ExternalAIAuthorization:
    """`project` is a real Project row (external_ai_authorized already
    read from the database — never a caller-supplied boolean, which
    would let a request body claim authorization it doesn't have)."""
    app_level_enabled = is_external_ai_enabled_for_app()
    project_authorized = bool(getattr(project, 'external_ai_authorized', False))

    if not app_level_enabled and not project_authorized:
        reason = (
            'External AI processing is not enabled for this application, and this project is not '
            'explicitly authorized for external AI processing.'
        )
    elif not app_level_enabled:
        reason = 'External AI processing is not enabled for this application.'
    elif not project_authorized:
        reason = 'This project is not explicitly authorized for external AI processing.'
    else:
        reason = None

    return ExternalAIAuthorization(
        allowed=app_level_enabled and project_authorized,
        app_level_enabled=app_level_enabled,
        project_authorized=project_authorized,
        reason=reason,
    )
