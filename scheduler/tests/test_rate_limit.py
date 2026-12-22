"""
Rate limiting — ScheduleIQ 2.0 Phase 5C item 13.
"""
from django.core.cache import cache
from django.test import SimpleTestCase

from scheduler.rate_limit import check_rate_limit


class CheckRateLimitTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def test_requests_within_the_limit_are_allowed(self):
        for _ in range(5):
            result = check_rate_limit('test_scope_a', limit=5, window_seconds=60)
        self.assertTrue(result['allowed'])
        self.assertEqual(result['currentCount'], 5)

    def test_the_request_that_exceeds_the_limit_is_refused(self):
        for _ in range(5):
            check_rate_limit('test_scope_b', limit=5, window_seconds=60)
        result = check_rate_limit('test_scope_b', limit=5, window_seconds=60)
        self.assertFalse(result['allowed'])
        self.assertEqual(result['remaining'], 0)

    def test_different_scopes_never_share_a_counter(self):
        for _ in range(5):
            check_rate_limit('scope_user1_project1', limit=5, window_seconds=60)
        # A DIFFERENT (user, project) scope starts fresh, never
        # inheriting another scope's count.
        result = check_rate_limit('scope_user2_project1', limit=5, window_seconds=60)
        self.assertTrue(result['allowed'])
        self.assertEqual(result['currentCount'], 1)
