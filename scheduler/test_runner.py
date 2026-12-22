"""
Independent outbound-network safeguard for the automated test suite —
ScheduleIQ 2.0 Phase 5B item 2.

Phase 5A disclosed one real, unintended OpenAI API request during test
development: a local re-import of get_provider() inside a new view
silently bypassed unittest.mock.patch, so a "mocked" test actually
called the real OpenAIProvider. The request contained only synthetic
test fixture data and failed (expired key), but fixing that ONE mock
was not enough — ANY future mock-bypass bug (new endpoint, new
provider, a refactor that moves an import) could do the same thing
again, silently, unless the test environment itself refuses outbound
network access regardless of whether application code remembered to
mock it.

This replaces socket.socket at the lowest level Python's networking
stack has (below urllib, below any future HTTP client) for the
DURATION of the test run only — real sockets are restored immediately
afterward. Verified safe for this codebase: no test uses a real HTTP
client (requests/urllib) outside scheduler/tests/test_ai.py, which
already mocks urllib.request.urlopen directly and never reaches a real
socket; no test uses LiveServerTestCase or any other mechanism needing
a real local socket; SQLite (the test database) does not use sockets.

Activated via TEST_RUNNER in settings.py — active for every `manage.py
test` run, not opt-in per test file, so a future test can't forget to
apply it.
"""
from __future__ import annotations

import socket

from django.test.runner import DiscoverRunner


class OutboundNetworkBlockedError(RuntimeError):
    """Raised instead of actually opening a socket during tests. If you
    are seeing this, a mock did not intercept a real provider/network
    call — fix the mock (see Phase 5A's own disclosed incident), do not
    remove or weaken this guard."""


def _blocked(*args, **kwargs):
    raise OutboundNetworkBlockedError(
        'Outbound network connection attempted during the automated test suite. Tests must never '
        'contact a real external service (see scheduler/test_runner.py). If this is unexpected, a '
        'provider call was not properly mocked.'
    )


class NetworkBlockingDiscoverRunner(DiscoverRunner):
    """Blocks socket.socket.connect/connect_ex for the lifetime of the
    test run. Django's own test Client is in-process WSGI (no real
    socket); SQLite is file/memory-based (no socket) — neither is
    affected. Restored in teardown even if setup partially failed, so a
    crashed test run never leaves the real socket.socket patched for
    whatever process runs next in this interpreter."""

    def setup_test_environment(self, **kwargs):
        super().setup_test_environment(**kwargs)
        self._real_connect = socket.socket.connect
        self._real_connect_ex = socket.socket.connect_ex
        socket.socket.connect = _blocked
        socket.socket.connect_ex = _blocked

    def teardown_test_environment(self, **kwargs):
        socket.socket.connect = self._real_connect
        socket.socket.connect_ex = self._real_connect_ex
        super().teardown_test_environment(**kwargs)
