"""
Measures «¿qué acordamos?» on the invented chats of agreements/eval.

    python manage.py evaluate_agreements                # the table of dev: no network, no database
    python manage.py evaluate_agreements --differences  # what each reader says that is not marked
    python manage.py evaluate_agreements --save         # writes the table as the published one
    python manage.py evaluate_agreements --ask          # asks the model; needs LLM_API_KEY

--split test is only for the last figures: whoever tunes the rules or the instructions looks at dev.

--ask makes one call for each chat without a recorded answer, up to --limit, and saves each
answer as soon as it arrives: run it again to go on where it stopped. It stops when the
provider says that only --leave requests are left for the day, or asks for a long wait. With
--only d03 d05 it asks about those chats, to try a change without spending a whole round. It
does not go through the gateway, whose ledger is in the database of the app.
"""
import json
import time
from datetime import date

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from agreements.eval.dataset import SPLITS, load_chats
from agreements.eval.measure import (
    ANSWERS_FILE, baseline_file, conversation_of, differences, figures, fingerprint, read_json, write_json,
)
from agreements.reading import request_body
from ai_gateway.catalog import find
from ai_gateway.client import ProviderError, post_chat, usage
from ai_gateway.routes import AGREEMENTS_MODEL

LONGEST_WAIT = 120  # seconds; past it, it is the day's quota and not the minute's
TIMEOUT = 60


class Command(BaseCommand):
    help = 'Measures what the rules and the model read in the invented chats.'

    def add_arguments(self, parser):
        parser.add_argument('--split', choices=SPLITS, default='dev', help='test is only for the last figures')
        parser.add_argument('--differences', action='store_true', help='list what does not match the marks')
        parser.add_argument('--save', action='store_true', help='write agreements/eval/baseline-<split>.json')
        parser.add_argument('--ask', action='store_true', help='ask the model what is not recorded yet')
        parser.add_argument('--pause', type=float, default=22, help='seconds between calls')
        parser.add_argument('--leave', type=int, default=30, help='requests of the day that are not touched')
        parser.add_argument('--limit', type=int, default=20, help='most calls of this run')
        parser.add_argument('--only', nargs='+', metavar='CHAT', help='ask only about these chats')

    def handle(self, *args, **options):
        if options['ask']:
            self.ask(options)
        elif options['differences']:
            self.stdout.write('\n'.join(differences(options['split'])))
        else:
            table = figures(options['split'])
            if options['save']:
                write_json(baseline_file(options['split']), table)
            self.stdout.write(json.dumps(table, ensure_ascii=False, indent=1))

    def ask(self, options):
        if not settings.LLM_API_KEY:
            raise CommandError('LLM_API_KEY is empty: --ask needs the key of the provider.')
        deployment = find(AGREEMENTS_MODEL)
        recorded = read_json(ANSWERS_FILE)
        if recorded.get('model') != deployment.model:
            recorded = {'model': deployment.model, 'items': {}}
        calls = 0
        for chat in load_chats(options['split']):
            if options['only'] and chat.id not in options['only']:
                continue
            body = request_body(conversation_of(chat))
            if recorded['items'].get(chat.id, {}).get('fingerprint') == fingerprint(body):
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
                self.stderr.write(f'{chat.id}: {error} (retry after {error.retry_after})')
                if error.reason != 'rate_limited' or (error.retry_after or 0) > LONGEST_WAIT:
                    break
                time.sleep(error.retry_after or LONGEST_WAIT)
                continue  # the next run asks it again
            tokens = usage(reply.payload)
            recorded['items'][chat.id] = {
                'fingerprint': fingerprint(body), 'content': _content(reply.payload),
                'prompt_tokens': tokens[0], 'completion_tokens': tokens[1],
                'latency_ms': round((time.monotonic() - started) * 1000), 'asked_on': date.today().isoformat(),
            }
            write_json(ANSWERS_FILE, recorded)
            self.stderr.write(f'{chat.id}: {sum(tokens)} tokens, {reply.remaining_requests} requests left')
            if reply.remaining_requests is not None and reply.remaining_requests <= options['leave']:
                self.stderr.write(f'Stopping: {options["leave"]} requests are kept for the app.')
                break
        self.stderr.write(f'{calls} calls; {len(recorded["items"])} answers recorded')


def _content(payload):
    try:
        return payload['choices'][0]['message']['content'] or ''
    except (KeyError, IndexError, TypeError):
        return ''
