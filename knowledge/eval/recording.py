"""
Asks a real model one thing after another and keeps each answer as it arrives.

It does not go through the gateway, whose ledger is in the database of the app: it stops on
its own when the provider says that few requests are left for the day.
"""
import time
from datetime import date

from django.conf import settings
from django.core.management.base import CommandError

from ai_gateway.client import ProviderError, post_chat, usage

from .answers import fingerprint, read_json, write_json

LONGEST_WAIT = 120  # seconds; past it, it is the day's quota and not the minute's
TIMEOUT = 60


def add_arguments(parser):
    parser.add_argument('--pause', type=float, default=22, help='seconds between calls')
    parser.add_argument('--leave', type=int, default=30, help='requests of the day that are not touched')
    parser.add_argument('--limit', type=int, default=30, help='most calls of this run')


def record(file, header, bodies, deployment, outcome, options, log):
    """
    One call for each body of {id: body} without a recorded answer.

    header: what the answers are measured with, such as the version of the instructions; when
    it changes, the file starts again. outcome(id, item): one word for the log.
    """
    if not settings.LLM_API_KEY:
        raise CommandError('LLM_API_KEY is empty: --ask needs the key of the provider.')
    recorded = read_json(file)
    if {key: value for key, value in recorded.items() if key != 'items'} != header:
        recorded = {**header, 'items': {}}
    calls = 0
    for key, body in bodies.items():
        known = recorded['items'].get(key)
        if known and known['fingerprint'] == fingerprint(body):
            continue
        if calls >= options['limit']:
            break
        if calls:
            time.sleep(options['pause'])
        calls += 1
        sent = {**body, 'model': deployment.model, 'reasoning_effort': deployment.reasoning_effort}
        started = time.monotonic()
        try:
            reply = post_chat(deployment.base_url, settings.LLM_API_KEY, sent, TIMEOUT)
        except ProviderError as error:
            log(f'{key}: {error} (retry after {error.retry_after})')
            if error.reason != 'rate_limited' or (error.retry_after or 0) > LONGEST_WAIT:
                break
            time.sleep(error.retry_after or LONGEST_WAIT)
            continue  # the next run asks it again
        tokens = usage(reply.payload)
        item = {
            'fingerprint': fingerprint(body),
            'content': _content(reply.payload),
            'prompt_tokens': tokens[0], 'completion_tokens': tokens[1],
            'latency_ms': round((time.monotonic() - started) * 1000),
            'asked_on': date.today().isoformat(),
        }
        recorded['items'][key] = item
        write_json(file, recorded)
        log(f'{key}: {outcome(key, item)}, {sum(tokens)} tokens, {reply.remaining_requests} requests left')
        if reply.remaining_requests is not None and reply.remaining_requests <= options['leave']:
            log(f'Stopping: {options["leave"]} requests are kept for the app.')
            break
    log(f'{calls} calls; {len(recorded["items"])} answers recorded')


def _content(payload):
    try:
        return payload['choices'][0]['message']['content'] or ''
    except (KeyError, IndexError, TypeError):
        return ''
