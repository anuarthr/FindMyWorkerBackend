"""
Measures what reads a review by aspects (IA-06, orders/review_aspects): the
trained model against the word lists.

    python manage.py evaluate_review_aspects [--dev] [--report informe.md] [--json informe.json]

It trains the model on data/train.json, chooses its configuration on dev and
reports dev and test. --dev leaves test out: to try changes without looking at
it. No network and no database: it takes a few seconds.
"""
import json
from pathlib import Path

from django.core.management.base import BaseCommand

from orders.review_aspects.dataset import load
from orders.review_aspects.evaluate import markdown, near_copies, run


class Command(BaseCommand):
    help = 'Measures the reader of reviews by aspects (IA-06) on its evaluation reviews.'

    def add_arguments(self, parser):
        parser.add_argument('--dev', action='store_true', help='Only dev: to try changes without looking at test.')
        parser.add_argument('--report', help='Also write the Markdown report to this file.')
        parser.add_argument('--json', help='Also write the raw numbers to this file.')

    def handle(self, *args, **options):
        splits = ('dev',) if options['dev'] else ('dev', 'test')
        report = run(splits)
        evaluation = [example for split in splits for example in load(split)]
        text = markdown(report, near_copies(load('train'), evaluation, threshold=0.5)[:5])
        self.stdout.write(text)
        if options['report']:
            Path(options['report']).write_text(text, encoding='utf-8')
        if options['json']:
            Path(options['json']).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
