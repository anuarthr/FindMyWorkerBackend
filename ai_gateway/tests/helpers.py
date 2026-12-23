"""Respuestas HTTP de mentira, un reloj que se mueve a mano y modelos con guion: sin red ni base."""
import json
import urllib.error
from datetime import datetime, timedelta, timezone
from email.message import Message
from unittest import mock

from ai_gateway.catalog import Deployment, Limits
from ai_gateway.client import ProviderError, Reply
from ai_gateway.routes import Route
from ai_gateway.state import OK, Call

NOW = datetime(2026, 12, 23, 15, 0, tzinfo=timezone.utc)
BODY = {'messages': [{'role': 'user', 'content': 'Se me tapó el lavaplatos'}], 'max_completion_tokens': 100}


def _headers(values):
    message = Message()
    for name, value in values.items():
        message[name] = value
    return message


def http_response(body, headers=None):
    response = mock.MagicMock()
    response.read.return_value = body if isinstance(body, bytes) else json.dumps(body).encode('utf-8')
    response.headers = _headers(headers or {})
    response.__enter__.return_value = response
    return response


def http_error(code, retry_after=None):
    values = {} if retry_after is None else {'Retry-After': retry_after}
    return urllib.error.HTTPError('https://llm.invalid', code, 'error', _headers(values), None)


def deployment(name, context_window=None, list_price=None, **limits):
    return Deployment(
        id=name, provider='prueba', model=f'modelo-{name}', base_url='https://llm.invalid/v1',
        limits=Limits(**limits), context_window=context_window, list_price=list_price,
    )


def route(*deployments, **options):
    return Route(name='intake', deployments=deployments, **options)


def call(name='a', ago=0, outcome=OK, now=NOW, **fields):
    """Una llamada hecha hace `ago` segundos."""
    return Call(name, now - timedelta(seconds=ago), outcome, **fields)


def chat(value='ok', tokens=(90, 10), model=None):
    payload = {'value': value, 'usage': {'prompt_tokens': tokens[0], 'completion_tokens': tokens[1]}}
    return {**payload, 'model': model} if model else payload


class Clock:
    def __init__(self, now=NOW):
        self.now = now

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += timedelta(seconds=seconds)


class FakeModels:
    """
    Hace de proveedor: cada modelo da la siguiente respuesta de su guion (la última se
    repite). Un resultado es un JSON o un ProviderError, solo o con los segundos que tarda.
    """

    def __init__(self, clock, **scripts):
        self.clock = clock
        self.scripts = scripts
        self.asked = []
        self.timeouts = []

    def __call__(self, deployment, body, timeout):
        script = self.scripts[deployment.id]
        outcome = script[min(self.asked.count(deployment.id), len(script) - 1)]
        self.asked.append(deployment.id)
        self.timeouts.append(timeout)
        outcome, seconds = outcome if isinstance(outcome, tuple) else (outcome, 0.5)
        self.clock.advance(min(seconds, timeout))
        if isinstance(outcome, ProviderError):
            raise outcome
        return Reply(outcome)


def read(payload):
    """Lo que hace una función con la respuesta: «mala» no le sirve."""
    if payload['value'] == 'mala':
        raise ProviderError('invalid_output', 'no sirve')
    return payload['value']
