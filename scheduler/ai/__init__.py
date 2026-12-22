"""
AI provider abstraction — ScheduleIQ.

Provider selection is entirely environment-driven (never hardcoded, never a
secret in source):
  AI_PROVIDER      'openai' to enable; anything else (including unset) uses
                    the NullProvider, which keeps every AI endpoint usable
                    and returns a clear "not configured" response instead of
                    an application error.
  OPENAI_API_KEY    required when AI_PROVIDER=openai
  OPENAI_MODEL      optional, defaults to 'gpt-4o-mini'
  OPENAI_BASE_URL   optional, for OpenAI-compatible proxies/gateways
  OPENAI_API_MODE   optional, 'chat_completions' (default) or 'responses' —
                     which OpenAI API the provider calls. Any unrecognized
                     value is treated as 'chat_completions' by the provider
                     itself (never a hard error for an unconfigured deploy).
  OPENAI_REASONING_EFFORT   optional, only meaningful with
                     OPENAI_API_MODE=responses (e.g. 'minimal'/'low'/
                     'medium'/'high') — omitted from the request entirely
                     when unset, letting the provider's own default apply.
  OPENAI_MAX_OUTPUT_TOKENS   optional, only sent with OPENAI_API_MODE=
                     responses (chat_completions is left exactly as it
                     always was); defaults to 1000 when unset. Validated —
                     must be a positive integer no greater than 4000 (an
                     app-level ceiling well under the model's own much
                     larger limit, chosen to bound cost/latency for a
                     single Copilot answer); anything missing, malformed,
                     zero/negative, or above the ceiling silently falls
                     back to the 1000 default rather than erroring or
                     sending an unbounded/runaway request.
"""

import os

from .providers.base import AIProvider, AIResponse
from .providers.null_provider import NullProvider
from .providers.openai_provider import OpenAIProvider

_MAX_OUTPUT_TOKENS_DEFAULT = 1000
_MAX_OUTPUT_TOKENS_CEILING = 4000


def _parse_max_output_tokens(raw: str) -> int:
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return _MAX_OUTPUT_TOKENS_DEFAULT
    if value <= 0 or value > _MAX_OUTPUT_TOKENS_CEILING:
        return _MAX_OUTPUT_TOKENS_DEFAULT
    return value


def get_provider() -> AIProvider:
    provider_name = (os.environ.get('AI_PROVIDER') or '').strip().lower()
    if provider_name == 'openai':
        api_key = os.environ.get('OPENAI_API_KEY', '')
        if api_key:
            return OpenAIProvider(
                api_key=api_key,
                model=os.environ.get('OPENAI_MODEL', 'gpt-4o-mini'),
                base_url=os.environ.get('OPENAI_BASE_URL', 'https://api.openai.com/v1'),
                api_mode=os.environ.get('OPENAI_API_MODE', 'chat_completions'),
                reasoning_effort=os.environ.get('OPENAI_REASONING_EFFORT') or None,
                max_output_tokens=_parse_max_output_tokens(os.environ.get('OPENAI_MAX_OUTPUT_TOKENS', '')),
            )
    return NullProvider()


__all__ = ['AIProvider', 'AIResponse', 'NullProvider', 'OpenAIProvider', 'get_provider']
