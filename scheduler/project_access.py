"""
Project-level access authorization — ScheduleIQ 2.0 Phase 5B item 3.

Separate concern from, and never a substitute for:
  - permissions.py's global role floor (VIEWER/SCHEDULER/ADMINISTRATOR)
    — a user still needs the endpoint's own required role REGARDLESS of
    project membership; membership only narrows WHICH projects a
    non-Administrator may reach, never grants a role they don't have.
  - ai_authorization.py's external-AI authorization — completely
    independent; a user with project access still cannot trigger an
    external AI call unless that SEPARATE gate also allows it.

Fail-OPEN by design, on purpose, for now: settings.PROJECT_ACCESS_
CONTROL_ENFORCED defaults False, meaning every authenticated user who
meets an endpoint's role requirement can reach every project — IDENTICAL
to ScheduleIQ's behavior before this phase. This is a deliberate,
disclosed choice (see the Phase 5B report's own "unresolved ownership
decision" section): this is currently a single-company development
environment with no existing concept of "which user already legitimately
owns which project," and enabling restrictive behavior by default here
could silently lock out the existing project administrator. Turning
enforcement on is a SEPARATE, deliberate operational decision — this
module only builds the mechanism.

When enforcement IS later turned on:
  - ADMINISTRATOR-role users always pass (the same role that already
    manages users/whole-project deletion elsewhere in this app) — never
    locked out by the mere existence of this table.
  - Every other user needs an explicit ProjectMembership row for that
    specific project — never inferred, never defaulted to "all".
"""
from __future__ import annotations

from django.conf import settings

from .permissions import ROLE_ADMINISTRATOR, user_role


def is_project_access_control_enforced() -> bool:
    return bool(getattr(settings, 'PROJECT_ACCESS_CONTROL_ENFORCED', False))


def user_can_access_project(user, project) -> bool:
    """`project` may be a Project instance OR a project id (str/UUID) —
    accepting either avoids an extra DB fetch at every call site that
    already only has the id."""
    if not is_project_access_control_enforced():
        return True
    if user_role(user) == ROLE_ADMINISTRATOR:
        return True
    from .models import ProjectMembership
    project_id = getattr(project, 'id', project)
    return ProjectMembership.objects.filter(user=user, project_id=project_id).exists()


def authorized_project_ids_for(user):
    """Returns None when access control is not enforced OR the user is
    an Administrator — meaning "every project", so callers should skip
    filtering entirely rather than build a (slower, redundant) IN-list
    of every id. Returns an actual queryset of ids otherwise."""
    if not is_project_access_control_enforced() or user_role(user) == ROLE_ADMINISTRATOR:
        return None
    from .models import ProjectMembership
    return ProjectMembership.objects.filter(user=user).values_list('project_id', flat=True)
