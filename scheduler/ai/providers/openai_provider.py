"""
OpenAI-compatible chat-completions provider, implemented with the standard
library only (urllib) — no `openai`/`requests` dependency needed for a
single JSON POST. Works against OpenAI directly, or any OpenAI-compatible
gateway via OPENAI_BASE_URL.
"""

from __future__ import annotations

import json
import re
import socket
import time
import urllib.error
import urllib.request

from .base import AIProvider, AIResponse


def _sanitize(text: str) -> str:
    """Never let a key fragment echoed back by the provider reach a response/log."""
    return re.sub(r'sk-[A-Za-z0-9_\-\*\.]+', 'sk-***', text or '')


def _classify_http_error(code: int, detail: str) -> str:
    d = (detail or '').lower()
    if code in (401, 403):
        return 'authentication'
    if 'insufficient_quota' in d or 'credit_balance' in d or 'billing' in d:
        return 'billing_quota'
    if code == 429:
        return 'rate_limit'
    if code == 404 or 'model' in d and ('not found' in d or 'does not exist' in d or 'access' in d):
        return 'model'
    return 'provider'


class OpenAIProvider(AIProvider):
    """`api_mode='chat_completions'` (default) preserves the original
    POST /v1/chat/completions behavior exactly, unchanged, for every
    existing deployment that hasn't set OPENAI_API_MODE. `api_mode=
    'responses'` uses POST /v1/responses instead — needed for models that
    require it for some capabilities. The raw/output shapes of the two
    APIs are genuinely different (verified against OpenAI's own current
    API reference, not assumed): Responses does NOT guarantee a top-level
    `output_text` convenience field in the raw HTTP body (that's an
    SDK-only addition) — this provider always assembles text itself from
    `output[].content[].text` where that item's type is `output_text`."""

    name = 'openai'

    def __init__(
        self, api_key: str, model: str = 'gpt-4o-mini', base_url: str = 'https://api.openai.com/v1',
        api_mode: str = 'chat_completions', reasoning_effort: str = None, max_output_tokens: int = 1000,
    ):
        self.api_key = api_key
        self.model = model
        self.base_url = base_url.rstrip('/')
        self.api_mode = api_mode if api_mode in ('chat_completions', 'responses') else 'chat_completions'
        self.reasoning_effort = reasoning_effort or None
        self.max_output_tokens = max_output_tokens

    def is_configured(self) -> bool:
        return bool(self.api_key)

    def complete(self, system_prompt: str, user_prompt: str) -> AIResponse:
        if not self.is_configured():
            return AIResponse(ok=False, error='AI analysis is not configured.', error_type='not_configured')
        if self.api_mode == 'responses':
            return self._complete_responses_api(system_prompt, user_prompt)
        return self._complete_chat_completions(system_prompt, user_prompt)

    def _request(self, path: str, payload: dict, timeout: int = 45):
        req = urllib.request.Request(
            f'{self.base_url}/{path}',
            data=json.dumps(payload).encode('utf-8'),
            headers={'Content-Type': 'application/json', 'Authorization': f'Bearer {self.api_key}'},
            method='POST',
        )
        t0 = time.perf_counter()
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = json.loads(resp.read().decode('utf-8'))
            return body, (time.perf_counter() - t0) * 1000.0, None
        except urllib.error.HTTPError as exc:
            latency_ms = (time.perf_counter() - t0) * 1000.0
            detail = _sanitize(exc.read().decode('utf-8', errors='ignore')[:500])
            return None, latency_ms, AIResponse(ok=False, error=f'AI provider error ({exc.code}): {detail}',
                                                 error_type=_classify_http_error(exc.code, detail), latency_ms=latency_ms)
        except urllib.error.URLError as exc:
            latency_ms = (time.perf_counter() - t0) * 1000.0
            kind = 'timeout' if isinstance(exc.reason, (socket.timeout, TimeoutError)) else 'network'
            return None, latency_ms, AIResponse(ok=False, error=f'Could not reach AI provider: {exc.reason}', error_type=kind, latency_ms=latency_ms)
        except (socket.timeout, TimeoutError) as exc:
            latency_ms = (time.perf_counter() - t0) * 1000.0
            return None, latency_ms, AIResponse(ok=False, error=f'AI provider request timed out: {exc}', error_type='timeout', latency_ms=latency_ms)
        except Exception as exc:
            latency_ms = (time.perf_counter() - t0) * 1000.0
            return None, latency_ms, AIResponse(ok=False, error=f'AI provider request failed: {_sanitize(str(exc))}', error_type='provider', latency_ms=latency_ms)

    def _complete_chat_completions(self, system_prompt: str, user_prompt: str) -> AIResponse:
        payload = {
            'model': self.model,
            'messages': [
                {'role': 'system', 'content': system_prompt},
                {'role': 'user', 'content': user_prompt},
            ],
            'temperature': 0.2,
            'response_format': {'type': 'json_object'},
        }
        body, latency_ms, err = self._request('chat/completions', payload)
        if err is not None:
            return err

        try:
            text = body['choices'][0]['message']['content']
        except (KeyError, IndexError, TypeError):
            return AIResponse(ok=False, error='AI provider returned an unexpected response shape.', raw=body, error_type='bad_response', latency_ms=latency_ms)

        usage = body.get('usage') if isinstance(body.get('usage'), dict) else None
        return AIResponse(ok=True, text=text, raw=body, usage=usage, latency_ms=latency_ms)

    def _complete_responses_api(self, system_prompt: str, user_prompt: str) -> AIResponse:
        payload = {
            'model': self.model,
            'input': [
                {'role': 'system', 'content': system_prompt},
                {'role': 'user', 'content': user_prompt},
            ],
            'store': False,
            'max_output_tokens': self.max_output_tokens,
        }
        if self.reasoning_effort:
            payload['reasoning'] = {'effort': self.reasoning_effort}
        body, latency_ms, err = self._request('responses', payload)
        if err is not None:
            return err

        usage = body.get('usage') if isinstance(body.get('usage'), dict) else None
        status = body.get('status')

        output = body.get('output')
        if not isinstance(output, list):
            return AIResponse(ok=False, error='AI provider returned an unexpected response shape.', raw=body, error_type='bad_response', latency_ms=latency_ms)

        text_parts = []
        refusal_text = None
        for item in output:
            if not isinstance(item, dict) or item.get('type') != 'message':
                continue
            for part in item.get('content') or []:
                if not isinstance(part, dict):
                    continue
                if part.get('type') == 'output_text' and part.get('text'):
                    text_parts.append(part['text'])
                elif part.get('type') == 'refusal' and part.get('refusal'):
                    refusal_text = part['refusal']

        if refusal_text:
            return AIResponse(ok=False, error=f'AI provider refused the request: {_sanitize(refusal_text)}',
                               error_type='refusal', raw=body, usage=usage, latency_ms=latency_ms)

        if not text_parts:
            incomplete_reason = None
            if isinstance(body.get('incomplete_details'), dict):
                incomplete_reason = body['incomplete_details'].get('reason')
            if status == 'incomplete':
                return AIResponse(
                    ok=False, error=f'AI provider response was incomplete ({incomplete_reason or "unknown reason"}).',
                    error_type='incomplete', raw=body, usage=usage, latency_ms=latency_ms,
                )
            return AIResponse(ok=False, error='AI provider returned no message output.', raw=body, error_type='bad_response', latency_ms=latency_ms)

        return AIResponse(ok=True, text=''.join(text_parts), raw=body, usage=usage, latency_ms=latency_ms)
