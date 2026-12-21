"""
Measures the trade classifier (IA-08, intake/classifier) against the word lists
and the recorded answers of a model.

    python manage.py evaluate_trade_classifier [--report informe.md] [--json informe.json]

It trains the baseline on intake/classifier/data/train.json, chooses its
configuration on the dev split and reports dev and test. No network and no
database: it takes a few seconds.
"""
import json
from pathlib import Path

from django.core.management.base import BaseCommand

from intake.classifier.dataset import load_evaluation, load_training
from intake.classifier.evaluate import closest_copies, markdown, run


class Command(BaseCommand):
    help = 'Measures the trade classifier (IA-08) on the evaluation sets.'

    def add_arguments(self, parser):
        parser.add_argument('--report', help='Also write the Markdown report to this file.')
        parser.add_argument('--json', help='Also write the raw numbers to this file.')

    def handle(self, *args, **options):
        report = run()
        near = closest_copies(load_training(), load_evaluation())
        text = markdown(report, near)
        self.stdout.write(text)
        if options['report']:
            Path(options['report']).write_text(text, encoding='utf-8')
        if options['json']:
            Path(options['json']).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
