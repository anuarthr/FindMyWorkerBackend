"""
Who answers: the models of the gateway (Groq's by default) or the answers a
real model gave to the evaluation set.

complete(system, user) returns a Completion or raises ProviderError; the
service then falls back to the keyword rules.
"""
import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from django.conf import settings

from ai_gateway.client import ProviderError, message_json, post_chat, usage
from ai_gateway.gateway import ask
from ai_gateway.routes import get_route

from .prompts import PROMPT_VERSION
from .schema import JSON_SCHEMA, InvalidOutput, validate

RECORDINGS_DIR = Path(__file__).resolve().parent / 'eval' / 'recorded'


@dataclass
class Completion:
    data: object  # the decoded JSON, not validated yet
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    provider: str = ''  # who answered, when the gateway chose it


# Low: the same description should give the same request.
TEMPERATURE = 0.2
# Reasoning tokens count here too. An answer cut short is not valid JSON, and
# the next model or the rules answer.
MAX_COMPLETION_TOKENS = 1024


def request_body(system, user):
    """The chat completions body of a description, without the model: strict JSON, with the schema of the request."""
    return {
        'messages': [
            {'role': 'system', 'content': system},
            {'role': 'user', 'content': user},
        ],
        'response_format': {
            'type': 'json_schema',
            'json_schema': {'name': 'service_request', 'strict': True, 'schema': JSON_SCHEMA},
        },
        'temperature': TEMPERATURE,
        'max_completion_tokens': MAX_COMPLETION_TOKENS,
    }


def read_request(payload):
    """The request inside a model's answer; with one that is not valid, the gateway asks the next model."""
    try:
        return validate(message_json(payload))
    except InvalidOutput as error:
        raise ProviderError('invalid_output', str(error)) from None


class GatewayProvider:
    """
    The models of the intake route, through the gateway: quotas, pauses and
    fallbacks are its job (docs/AI_GATEWAY.md). When it raises, no model could answer.
    """

    name = 'gateway'
    model = ''

    def __init__(self, route):
        self.route = route

    def complete(self, system, user):
        answer = ask(self.route, request_body(system, user), read_request)
        return Completion(
            data=answer.value,
            model=answer.model,
            prompt_tokens=answer.input_tokens,
            completion_tokens=answer.output_tokens,
            provider=answer.deployment.provider,
        )


class OpenAICompatibleProvider:
    """
    One model alone, without fallbacks or quotas: what the evaluations measure.
    The app goes through GatewayProvider.
    """

    name = 'openai'
    temperature = TEMPERATURE
    max_completion_tokens = MAX_COMPLETION_TOKENS

    def __init__(self, base_url, api_key, model, timeout, reasoning_effort=''):
        self.base_url = base_url
        self.api_key = api_key
        self.model = model
        self.timeout = timeout
        self.reasoning_effort = reasoning_effort

    def body(self, system, user):
        body = {
            **request_body(system, user),
            'model': self.model,
            'temperature': self.temperature,
            'max_completion_tokens': self.max_completion_tokens,
        }
        if self.reasoning_effort:
            body['reasoning_effort'] = self.reasoning_effort
        return body

    def post(self, body):
        """The provider's answer to a chat completions body, decoded, or ProviderError."""
        return post_chat(self.base_url, self.api_key, body, self.timeout).payload

    def complete(self, system, user):
        payload = self.post(self.body(system, user))
        data = message_json(payload)
        prompt_tokens, completion_tokens = usage(payload)
        return Completion(data, payload.get('model') or self.model, prompt_tokens, completion_tokens)


class SimulatedProvider:
    """
    Replays what a real model answered to the evaluation set
    (intake/eval/recorded/<model>.json): the demo's examples work without a
    key, and CI checks the measured scores without network. Any other text
    raises ProviderError('not_recorded') and the rules answer.
    """

    name = 'simulated'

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
        route = get_route('intake')
        return (GatewayProvider(route), '') if route.deployments else (None, 'no_key')
    if kind == 'simulated':
        return SimulatedProvider.for_model(settings.LLM_MODEL), ''
    return None, 'disabled'
