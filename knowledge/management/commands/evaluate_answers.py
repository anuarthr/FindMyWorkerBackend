"""
Measures the written answers of the knowledge base.

    python manage.py evaluate_answers                 # the recorded answers to dev: no network, no database
    python manage.py evaluate_answers --retrieved     # what the search gives for each question (PostgreSQL)
    python manage.py evaluate_answers --ask           # asks the model; needs LLM_API_KEY

The last two take the dev questions, or others with --split: test, the other half, or more,
the ones of questions-more.json.

--ask makes one call for each question without a recorded answer, up to 30, and saves
each answer as soon as it arrives: run it again to go on where it stopped. It stops when
the provider says that only --leave requests are left for the day, or asks for a long
wait. It does not go through the gateway, whose ledger is in the database of the app.
"""
import json

from django.core.management.base import BaseCommand
from django.db import transaction

from ai_gateway.catalog import find
from ai_gateway.routes import KNOWLEDGE_MODEL
from knowledge.eval import recording
from knowledge.eval.answers import (
    ANSWER_SPLITS, answers_file, body_of, questions_of, questions_to_ask, replay, report, retrieved_file, write_json,
)
from knowledge.loading import load_corpus
from knowledge.retrieval import DEFAULT_LIMIT, rank
from knowledge.writing import PROMPT_VERSION


def retrieved_now(split='dev'):
    """{question id: {'answered', 'passages'}} with the words alone, on the current database."""
    with transaction.atomic():
        load_corpus()
        rankings = {question.id: rank(question.text) for question in questions_of(split)}
        transaction.set_rollback(True)
    return {
        key: {'answered': ranking.answered, 'passages': ranking.keys[:DEFAULT_LIMIT]}
        for key, ranking in rankings.items()
    }


class Command(BaseCommand):
    help = 'Measures the written answers of the knowledge base.'

    def add_arguments(self, parser):
        parser.add_argument('--split', choices=ANSWER_SPLITS, default='dev', help='the questions of --retrieved and --ask')
        parser.add_argument('--retrieved', action='store_true', help='write again what the search gives')
        parser.add_argument('--ask', action='store_true', help='ask the model what is not recorded yet')
        recording.add_arguments(parser)

    def handle(self, *args, **options):
        if options['retrieved']:
            file = retrieved_file(options['split'])
            write_json(file, retrieved_now(options['split']))
            self.stdout.write(file.read_text(encoding='utf-8'))
            return
        if options['ask']:
            self.ask(options)
            return
        self.stdout.write(json.dumps(report(), ensure_ascii=False, indent=1))

    def ask(self, options):
        questions = {question.id: question for question in questions_to_ask(options['split'])}
        deployment = find(KNOWLEDGE_MODEL)
        recording.record(
            answers_file(options['split']), {'model': deployment.model, 'prompt_version': PROMPT_VERSION},
            {key: body_of(question) for key, question in questions.items()}, deployment,
            lambda key, item: replay(questions[key], item)[0], options, self.stderr.write,
        )
