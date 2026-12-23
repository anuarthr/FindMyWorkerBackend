"""
Measures the written answers of the knowledge base on the dev questions.

    python manage.py evaluate_answers                 # the recorded answers: no network, no database
    python manage.py evaluate_answers --retrieved     # what the search gives for each question (PostgreSQL)
    python manage.py evaluate_answers --ask           # asks the model; needs LLM_API_KEY

--ask makes one call for each question without a recorded answer, up to 30, and saves
each answer as soon as it arrives: run it again to go on where it stopped. It stops when
the provider says that only --leave requests are left for the day, or asks for a long
wait. It does not go through the gateway, whose ledger is in the database of the app.
"""
import json
import time
from datetime import date

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from ai_gateway.catalog import find
from ai_gateway.client import ProviderError, post_chat, usage
from ai_gateway.routes import KNOWLEDGE_MODEL
from knowledge.eval.answers import (
    ANSWERS_FILE, RETRIEVED_FILE, body_of, dev_questions, fingerprint, questions_to_ask, read_json, replay, report,
    write_json,
)
from knowledge.loading import load_corpus
from knowledge.retrieval import DEFAULT_LIMIT, rank
from knowledge.writing import PROMPT_VERSION

LONGEST_WAIT = 120  # seconds; past it, it is the day's quota and not the minute's
TIMEOUT = 60


def retrieved_now():
    """{question id: {'answered', 'passages'}} with the words alone, on the current database."""
    with transaction.atomic():
        load_corpus()
        rankings = {question.id: rank(question.text) for question in dev_questions()}
        transaction.set_rollback(True)
    return {
        key: {'answered': ranking.answered, 'passages': ranking.keys[:DEFAULT_LIMIT]}
        for key, ranking in rankings.items()
    }


class Command(BaseCommand):
    help = 'Measures the written answers of the knowledge base on the dev questions.'

    def add_arguments(self, parser):
        parser.add_argument('--retrieved', action='store_true', help=f'write {RETRIEVED_FILE.name} again')
        parser.add_argument('--ask', action='store_true', help='ask the model what is not recorded yet')
        parser.add_argument('--pause', type=float, default=22, help='seconds between calls')
        parser.add_argument('--leave', type=int, default=30, help='requests of the day that are not touched')
        parser.add_argument('--limit', type=int, default=30, help='most calls of this run')

    def handle(self, *args, **options):
        if options['retrieved']:
            write_json(RETRIEVED_FILE, retrieved_now())
            self.stdout.write(RETRIEVED_FILE.read_text(encoding='utf-8'))
            return
        if options['ask']:
            self.ask(options)
            return
        self.stdout.write(json.dumps(report(), ensure_ascii=False, indent=1))

    def ask(self, options):
        if not settings.LLM_API_KEY:
            raise CommandError('LLM_API_KEY is empty: --ask needs the key of the provider.')
        deployment = find(KNOWLEDGE_MODEL)
        recorded = read_json(ANSWERS_FILE)
        if recorded.get('prompt_version') != PROMPT_VERSION:
            recorded = {'model': deployment.model, 'prompt_version': PROMPT_VERSION, 'items': {}}
        calls = 0
        for question in questions_to_ask():
            body = body_of(question)
            known = recorded['items'].get(question.id)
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
                self.stderr.write(f'{question.id}: {error} (retry after {error.retry_after})')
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
            recorded['items'][question.id] = item
            write_json(ANSWERS_FILE, recorded)
            self.stderr.write(
                f'{question.id}: {replay(question, item)[0]}, {sum(tokens)} tokens, '
                f'{reply.remaining_requests} requests left'
            )
            if reply.remaining_requests is not None and reply.remaining_requests <= options['leave']:
                self.stderr.write(f'Stopping: {options["leave"]} requests are kept for the app.')
                break
        self.stderr.write(f'{calls} calls; {len(recorded["items"])} answers recorded')


def _content(payload):
    try:
        return payload['choices'][0]['message']['content'] or ''
    except (KeyError, IndexError, TypeError):
        return ''
