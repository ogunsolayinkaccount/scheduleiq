"""
Standalone OpenAIProvider smoke tests — synthetic data only.

These tests mock urllib.request.urlopen directly, so no real network call is
ever made (the independent NetworkBlockingDiscoverRunner would fail the test
anyway if one slipped through). No real API key, model identifier, or
project data is used anywhere in this file.

Scope: prove the EXISTING chat/completions-based OpenAIProvider implementation
parses a well-formed synthetic response correctly, classifies provider errors
correctly, times out correctly, and never leaks the API key into an error
message. This does NOT assert compatibility with any specific model name —
model selection is environment-driven (OPENAI_MODEL) and untouched by this
provider's code.
"""

import json
import socket
import urllib.error
from unittest import TestCase
from unittest.mock import patch, MagicMock

from scheduler.ai.providers.openai_provider import OpenAIProvider


def _fake_http_response(body: dict):
    cm = MagicMock()
    cm.__enter__.return_value.read.return_value = json.dumps(body).encode('utf-8')
    cm.__exit__.return_value = False
    return cm


class OpenAIProviderSmokeTests(TestCase):
    def setUp(self):
        self.provider = OpenAIProvider(api_key='sk-synthetic-test-key-not-real', model='gpt-4o-mini')

    def test_not_configured_without_api_key(self):
        provider = OpenAIProvider(api_key='', model='gpt-4o-mini')
        result = provider.complete('system', 'user')
        self.assertFalse(result.ok)
        self.assertEqual(result.error_type, 'not_configured')

    def test_successful_completion_parses_content_usage_and_latency(self):
        body = {
            'choices': [{'message': {'content': '{"summary": "synthetic"}'}}],
            'usage': {'prompt_tokens': 12, 'completion_tokens': 8, 'total_tokens': 20},
        }
        with patch('urllib.request.urlopen', return_value=_fake_http_response(body)):
            result = self.provider.complete('system prompt', 'user prompt')
        self.assertTrue(result.ok)
        self.assertEqual(result.text, '{"summary": "synthetic"}')
        self.assertEqual(result.usage, body['usage'])
        self.assertIsNotNone(result.latency_ms)

    def test_request_payload_matches_chat_completions_shape(self):
        body = {'choices': [{'message': {'content': 'ok'}}]}
        captured = {}

        def fake_urlopen(req, timeout=None):
            captured['url'] = req.full_url
            captured['payload'] = json.loads(req.data.decode('utf-8'))
            captured['auth_header'] = req.headers.get('Authorization')
            return _fake_http_response(body)

        with patch('urllib.request.urlopen', side_effect=fake_urlopen):
            self.provider.complete('system prompt', 'user prompt')

        self.assertEqual(captured['url'], 'https://api.openai.com/v1/chat/completions')
        self.assertEqual(captured['payload']['model'], 'gpt-4o-mini')
        self.assertEqual(
            captured['payload']['messages'],
            [
                {'role': 'system', 'content': 'system prompt'},
                {'role': 'user', 'content': 'user prompt'},
            ],
        )
        self.assertIn('Bearer sk-synthetic-test-key-not-real', captured['auth_header'])

    def test_malformed_response_shape_is_reported_not_crashed_on(self):
        body = {'unexpected': 'shape'}
        with patch('urllib.request.urlopen', return_value=_fake_http_response(body)):
            result = self.provider.complete('system', 'user')
        self.assertFalse(result.ok)
        self.assertEqual(result.error_type, 'bad_response')

    def test_authentication_error_is_classified_and_key_never_echoed(self):
        exc = urllib.error.HTTPError(
            url='https://api.openai.com/v1/chat/completions', code=401, msg='Unauthorized',
            hdrs=None, fp=None,
        )
        exc.read = lambda: b'{"error": {"message": "Incorrect API key provided: sk-synthetic-test-key-not-real"}}'
        with patch('urllib.request.urlopen', side_effect=exc):
            result = self.provider.complete('system', 'user')
        self.assertFalse(result.ok)
        self.assertEqual(result.error_type, 'authentication')
        self.assertNotIn('sk-synthetic-test-key-not-real', result.error)
        self.assertIn('sk-***', result.error)

    def test_rate_limit_error_is_classified(self):
        exc = urllib.error.HTTPError(
            url='https://api.openai.com/v1/chat/completions', code=429, msg='Too Many Requests',
            hdrs=None, fp=None,
        )
        exc.read = lambda: b'{"error": {"message": "Rate limit exceeded"}}'
        with patch('urllib.request.urlopen', side_effect=exc):
            result = self.provider.complete('system', 'user')
        self.assertEqual(result.error_type, 'rate_limit')

    def test_unknown_model_error_is_classified(self):
        exc = urllib.error.HTTPError(
            url='https://api.openai.com/v1/chat/completions', code=404, msg='Not Found',
            hdrs=None, fp=None,
        )
        exc.read = lambda: b'{"error": {"message": "The model does not exist"}}'
        with patch('urllib.request.urlopen', side_effect=exc):
            result = self.provider.complete('system', 'user')
        self.assertEqual(result.error_type, 'model')

    def test_timeout_is_classified_and_reported(self):
        with patch('urllib.request.urlopen', side_effect=socket.timeout('timed out')):
            result = self.provider.complete('system', 'user')
        self.assertFalse(result.ok)
        self.assertEqual(result.error_type, 'timeout')
        self.assertIsNotNone(result.latency_ms)

    def test_network_unreachable_is_classified(self):
        exc = urllib.error.URLError(reason=OSError('Network is unreachable'))
        with patch('urllib.request.urlopen', side_effect=exc):
            result = self.provider.complete('system', 'user')
        self.assertEqual(result.error_type, 'network')

    def test_model_is_purely_environment_driven_not_hardcoded(self):
        provider = OpenAIProvider(api_key='sk-synthetic-test-key-not-real', model='some-other-model-id')
        body = {'choices': [{'message': {'content': 'ok'}}]}
        captured = {}

        def fake_urlopen(req, timeout=None):
            captured['payload'] = json.loads(req.data.decode('utf-8'))
            return _fake_http_response(body)

        with patch('urllib.request.urlopen', side_effect=fake_urlopen):
            provider.complete('system', 'user')
        self.assertEqual(captured['payload']['model'], 'some-other-model-id')

    def test_unrecognized_api_mode_falls_back_to_chat_completions(self):
        provider = OpenAIProvider(api_key='sk-synthetic-test-key-not-real', api_mode='not-a-real-mode')
        self.assertEqual(provider.api_mode, 'chat_completions')


class OpenAIProviderResponsesApiSmokeTests(TestCase):
    """Mocked tests for api_mode='responses' — verified against OpenAI's
    own current API reference (fetched directly, not assumed): the raw
    HTTP body has no guaranteed top-level `output_text` field, output
    items can be `reasoning` before a `message` item, message content
    parts are `output_text`/`refusal`, and usage uses input_tokens/
    output_tokens/output_tokens_details.reasoning_tokens — never the
    chat/completions field names. No real network call is ever made."""

    def setUp(self):
        self.provider = OpenAIProvider(
            api_key='sk-synthetic-test-key-not-real', model='gpt-6.2-sol',
            api_mode='responses', reasoning_effort='medium',
        )

    def test_request_hits_the_responses_endpoint_with_input_and_store_false(self):
        body = {'status': 'completed', 'output': [{'type': 'message', 'content': [{'type': 'output_text', 'text': 'ok'}]}]}
        captured = {}

        def fake_urlopen(req, timeout=None):
            captured['url'] = req.full_url
            captured['payload'] = json.loads(req.data.decode('utf-8'))
            return _fake_http_response(body)

        with patch('urllib.request.urlopen', side_effect=fake_urlopen):
            self.provider.complete('system prompt', 'user prompt')

        self.assertEqual(captured['url'], 'https://api.openai.com/v1/responses')
        self.assertEqual(captured['payload']['model'], 'gpt-6.2-sol')
        self.assertEqual(captured['payload']['store'], False)
        self.assertEqual(captured['payload']['reasoning'], {'effort': 'medium'})
        self.assertEqual(
            captured['payload']['input'],
            [{'role': 'system', 'content': 'system prompt'}, {'role': 'user', 'content': 'user prompt'}],
        )
        self.assertNotIn('temperature', captured['payload'])
        self.assertNotIn('top_p', captured['payload'])

    def test_reasoning_effort_omitted_entirely_when_not_configured(self):
        provider = OpenAIProvider(api_key='sk-synthetic-test-key-not-real', model='gpt-6.2-sol', api_mode='responses')
        body = {'status': 'completed', 'output': [{'type': 'message', 'content': [{'type': 'output_text', 'text': 'ok'}]}]}
        captured = {}

        def fake_urlopen(req, timeout=None):
            captured['payload'] = json.loads(req.data.decode('utf-8'))
            return _fake_http_response(body)

        with patch('urllib.request.urlopen', side_effect=fake_urlopen):
            provider.complete('system', 'user')
        self.assertNotIn('reasoning', captured['payload'])

    def test_text_is_assembled_from_output_array_not_a_top_level_output_text_field(self):
        body = {
            'status': 'completed',
            'output_text': 'THIS MUST NEVER BE USED -- not guaranteed in the raw HTTP body',
            'output': [{'type': 'message', 'content': [{'type': 'output_text', 'text': 'real assembled text'}]}],
        }
        with patch('urllib.request.urlopen', return_value=_fake_http_response(body)):
            result = self.provider.complete('system', 'user')
        self.assertTrue(result.ok)
        self.assertEqual(result.text, 'real assembled text')

    def test_reasoning_item_before_message_item_is_handled_correctly(self):
        body = {
            'status': 'completed',
            'output': [
                {'type': 'reasoning', 'summary': []},
                {'type': 'message', 'content': [{'type': 'output_text', 'text': 'final answer'}]},
            ],
        }
        with patch('urllib.request.urlopen', return_value=_fake_http_response(body)):
            result = self.provider.complete('system', 'user')
        self.assertTrue(result.ok)
        self.assertEqual(result.text, 'final answer')

    def test_multiple_output_text_parts_are_concatenated(self):
        body = {
            'status': 'completed',
            'output': [{'type': 'message', 'content': [
                {'type': 'output_text', 'text': 'part one. '},
                {'type': 'output_text', 'text': 'part two.'},
            ]}],
        }
        with patch('urllib.request.urlopen', return_value=_fake_http_response(body)):
            result = self.provider.complete('system', 'user')
        self.assertTrue(result.ok)
        self.assertEqual(result.text, 'part one. part two.')

    def test_usage_uses_responses_api_field_names_not_chat_completions_names(self):
        body = {
            'status': 'completed',
            'output': [{'type': 'message', 'content': [{'type': 'output_text', 'text': 'ok'}]}],
            'usage': {
                'input_tokens': 50, 'output_tokens': 30, 'total_tokens': 80,
                'input_tokens_details': {'cached_tokens': 0},
                'output_tokens_details': {'reasoning_tokens': 12},
            },
        }
        with patch('urllib.request.urlopen', return_value=_fake_http_response(body)):
            result = self.provider.complete('system', 'user')
        self.assertEqual(result.usage['input_tokens'], 50)
        self.assertEqual(result.usage['output_tokens_details']['reasoning_tokens'], 12)

    def test_incomplete_response_is_not_ok_and_reports_the_reason(self):
        body = {'status': 'incomplete', 'incomplete_details': {'reason': 'max_output_tokens'}, 'output': []}
        with patch('urllib.request.urlopen', return_value=_fake_http_response(body)):
            result = self.provider.complete('system', 'user')
        self.assertFalse(result.ok)
        self.assertEqual(result.error_type, 'incomplete')
        self.assertIn('max_output_tokens', result.error)

    def test_refusal_is_reported_not_silently_treated_as_empty_success(self):
        body = {
            'status': 'completed',
            'output': [{'type': 'message', 'content': [{'type': 'refusal', 'refusal': 'I cannot help with that.'}]}],
        }
        with patch('urllib.request.urlopen', return_value=_fake_http_response(body)):
            result = self.provider.complete('system', 'user')
        self.assertFalse(result.ok)
        self.assertEqual(result.error_type, 'refusal')

    def test_authentication_error_is_classified_and_key_never_echoed(self):
        exc = urllib.error.HTTPError(
            url='https://api.openai.com/v1/responses', code=401, msg='Unauthorized', hdrs=None, fp=None,
        )
        exc.read = lambda: b'{"error": {"message": "Incorrect API key provided: sk-synthetic-test-key-not-real"}}'
        with patch('urllib.request.urlopen', side_effect=exc):
            result = self.provider.complete('system', 'user')
        self.assertEqual(result.error_type, 'authentication')
        self.assertNotIn('sk-synthetic-test-key-not-real', result.error)

    def test_rate_limit_error_is_classified(self):
        exc = urllib.error.HTTPError(
            url='https://api.openai.com/v1/responses', code=429, msg='Too Many Requests', hdrs=None, fp=None,
        )
        exc.read = lambda: b'{"error": {"message": "Rate limit exceeded"}}'
        with patch('urllib.request.urlopen', side_effect=exc):
            result = self.provider.complete('system', 'user')
        self.assertEqual(result.error_type, 'rate_limit')

    def test_invalid_model_error_is_classified(self):
        exc = urllib.error.HTTPError(
            url='https://api.openai.com/v1/responses', code=404, msg='Not Found', hdrs=None, fp=None,
        )
        exc.read = lambda: b'{"error": {"message": "The model does not exist"}}'
        with patch('urllib.request.urlopen', side_effect=exc):
            result = self.provider.complete('system', 'user')
        self.assertEqual(result.error_type, 'model')

    def test_timeout_is_classified(self):
        with patch('urllib.request.urlopen', side_effect=socket.timeout('timed out')):
            result = self.provider.complete('system', 'user')
        self.assertEqual(result.error_type, 'timeout')

    def test_network_failure_is_classified(self):
        exc = urllib.error.URLError(reason=OSError('Network is unreachable'))
        with patch('urllib.request.urlopen', side_effect=exc):
            result = self.provider.complete('system', 'user')
        self.assertEqual(result.error_type, 'network')

    def test_malformed_response_missing_output_array_is_reported_not_crashed_on(self):
        body = {'status': 'completed'}
        with patch('urllib.request.urlopen', return_value=_fake_http_response(body)):
            result = self.provider.complete('system', 'user')
        self.assertFalse(result.ok)
        self.assertEqual(result.error_type, 'bad_response')

    def test_not_configured_without_api_key(self):
        provider = OpenAIProvider(api_key='', model='gpt-6.2-sol', api_mode='responses')
        result = provider.complete('system', 'user')
        self.assertFalse(result.ok)
        self.assertEqual(result.error_type, 'not_configured')

    def test_deterministic_fallback_is_unaffected_by_api_mode(self):
        """get_provider()/NullProvider — the deterministic-summary fallback
        path — never depends on which api_mode a configured OpenAIProvider
        uses; a provider failure of any kind still leaves AIResponse.ok
        False, which is all the view layer's fallback logic checks."""
        exc = urllib.error.URLError(reason=OSError('Network is unreachable'))
        with patch('urllib.request.urlopen', side_effect=exc):
            result = self.provider.complete('system', 'user')
        self.assertFalse(result.ok)
