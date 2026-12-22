"""
Tests the independent outbound-network safeguard itself (scheduler/
test_runner.py, Phase 5B item 2) — confirms a real socket connection
attempt is blocked during the test run, and that Django's own
in-process test Client (no real socket involved) is unaffected.
"""
import socket

from django.test import SimpleTestCase, TestCase

from scheduler.models import Project
from scheduler.test_runner import OutboundNetworkBlockedError


class NetworkGuardTests(SimpleTestCase):
    def test_a_real_outbound_socket_connection_is_blocked(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            with self.assertRaises(OutboundNetworkBlockedError):
                s.connect(('example.com', 80))
        finally:
            s.close()

    def test_connect_ex_is_also_blocked(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            with self.assertRaises(OutboundNetworkBlockedError):
                s.connect_ex(('example.com', 80))
        finally:
            s.close()


class NetworkGuardDoesNotAffectDjangoTestClientTests(TestCase):
    """Django's test Client makes in-process WSGI calls — no real
    socket involved — so ordinary API tests must keep working exactly
    as before with the guard active."""

    def test_ordinary_api_request_still_works(self):
        project = Project.objects.create(name='Network Guard Sanity Project')
        resp = self.client.get(f'/api/projects/{project.id}/')
        self.assertEqual(resp.status_code, 200)
