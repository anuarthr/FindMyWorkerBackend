"""
Who answers: an OpenAI-compatible API (Groq by default) or the answers a real
model gave to the evaluation set.

complete(system, user) returns a Completion or raises ProviderError; the
service then falls back to the keyword rules. The HTTP client is the standard
library's: one POST per call does not justify a new dependency in the image.
"""
import http.client
import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from django.conf import settings

from .prompts import PROMPT_VERSION
from .schema import JSON_SCHEMA

RECORDINGS_DIR = Path(__file__).resolve().parent / 'eval' / 'recorded'


class ProviderError(Exception):
    """The provider did not answer; reason goes to the intake log."""

    def __init__(self, reason, detail='', retry_after=None):
        super().__init__(f'{reason}: {detail}' if detail else reason)
        self.reason = reason
        self.retry_after = retry_after


@dataclass
class Completion:
    data: object  # the decoded JSON, not validated yet
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0


class OpenAICompatibleProvider:
    """Chat completions with a strict JSON schema: Groq, OpenAI or any compatible API."""

    name = 'openai'
    counts_against_budget = True
    # Low: the same description should give the same request.
    temperature = 0.2
    # Reasoning tokens count here too. An answer cut short is not valid JSON,
    # and the service falls back to the rules.
    max_completion_tokens = 1024

    def __init__(self, base_url, api_key, model, timeout, reasoning_effort=''):
        self.url = f'{base_url.rstrip("/")}/chat/completions'
        self.api_key = api_key
        self.model = model
        self.timeout = timeout
        self.reasoning_effort = reasoning_effort

    def body(self, system, user):
        body = {
            'model': self.model,
            'messages': [
                {'role': 'system', 'content': system},
                {'role': 'user', 'content': user},
            ],
            'response_format': {
                'type': 'json_schema',
                'json_schema': {'name': 'service_request', 'strict': True, 'schema': JSON_SCHEMA},
            },
            'temperature': self.temperature,
            'max_completion_tokens': self.max_completion_tokens,
        }
        if self.reasoning_effort:
            body['reasoning_effort'] = self.reasoning_effort
        return body

    def post(self, body):
        """The provider's answer to a chat completions body, decoded, or ProviderError."""
        request = urllib.request.Request(
            self.url,
            data=json.dumps(body).encode('utf-8'),
            headers={
                'Authorization': f'Bearer {self.api_key}',
                'Content-Type': 'application/json',
                'User-Agent': 'FindMyWorker-intake/1.0',
            },
            method='POST',
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return json.loads(response.read().decode('utf-8'))
        except urllib.error.HTTPError as error:
            if error.code == 429:
                retry_after = _seconds(error.headers.get('retry-after') if error.headers else None)
                raise ProviderError('rate_limited', retry_after=retry_after) from None
            raise ProviderError('http_error', str(error.code)) from None
        except TimeoutError:
            raise ProviderError('timeout') from None
        except urllib.error.URLError as error:
            if isinstance(error.reason, TimeoutError):
                raise ProviderError('timeout') from None
            raise ProviderError('unreachable', str(error.reason)) from None
        except (OSError, http.client.HTTPException) as error:
            raise ProviderError('unreachable', str(error)) from None
        except (ValueError, UnicodeDecodeError):
            raise ProviderError('bad_response', 'the body is not JSON') from None

    def complete(self, system, user):
        payload = self.post(self.body(system, user))
        try:
            data = json.loads(payload['choices'][0]['message']['content'])
        except (KeyError, IndexError, TypeError, ValueError):
            raise ProviderError('bad_response', 'no JSON answer in the message') from None
        usage = payload.get('usage') or {}
        return Completion(
            data=data,
            model=payload.get('model') or self.model,
            prompt_tokens=int(usage.get('prompt_tokens') or 0),
            completion_tokens=int(usage.get('completion_tokens') or 0),
        )


class SimulatedProvider:
    """
    Replays what a real model answered to the evaluation set
    (intake/eval/recorded/<model>.json): the demo's examples work without a
    key, and CI checks the measured scores without network. Any other text
    raises ProviderError('not_recorded') and the rules answer.
    """

    name = 'simulated'
    counts_against_budget = False

    def __init__(self, recording):
        self.model = recording.get('model', '')
        self.prompt_version = recording.get('prompt_version', '')
        self.answers = {item['sent']: item for item in recording.get('items', [])}

    @classmethod
    def for_model(cls, model):
        """The recording of a model, or an empty one if it is missing or from another prompt."""
        return cls(load_recording(model))

    def complete(self, system, user):
        item = self.answers.get(user)
        if item is None:
            raise ProviderError('not_recorded')
        if item.get('error'):
            raise ProviderError(item['error'])
        return Completion(
            data=item['data'],
            model=self.model,
            prompt_tokens=item.get('prompt_tokens', 0),
            completion_tokens=item.get('completion_tokens', 0),
        )


def recording_path(model):
    return RECORDINGS_DIR / f'{model.replace("/", "__")}.json'


@lru_cache(maxsize=4)
def load_recording(model):
    """Read once per process: the evaluation clears it after writing a new one."""
    path = recording_path(model)
    if not path.exists():
        return {'model': model}
    recording = json.loads(path.read_text(encoding='utf-8'))
    # Answers to another prompt are not what this prompt would get.
    if recording.get('prompt_version') != PROMPT_VERSION:
        return {'model': model}
    return recording


def get_provider():
    """The provider the settings ask for and, when there is none, why."""
    kind = settings.LLM_PROVIDER
    if kind == 'openai':
        if not settings.LLM_API_KEY:
            return None, 'no_key'
        return OpenAICompatibleProvider(
            base_url=settings.LLM_BASE_URL,
            api_key=settings.LLM_API_KEY,
            model=settings.LLM_MODEL,
            timeout=settings.LLM_TIMEOUT_SECONDS,
            reasoning_effort=settings.LLM_REASONING_EFFORT,
        ), ''
    if kind == 'simulated':
        return SimulatedProvider.for_model(settings.LLM_MODEL), ''
    return None, 'disabled'


def _seconds(value):
    try:
        return max(1, int(float(value)))
    except (TypeError, ValueError):
        return None
