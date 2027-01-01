"""
Measures the reviewer of the written answers against who marked the same sentences.

    python manage.py evaluate_review                  # the recorded reviews of dev: no network, no database
    python manage.py evaluate_review --page page.html # the page where people mark the sentences
    python manage.py evaluate_review --marks a.txt --person 1  # adds what one of them copied from it
    python manage.py evaluate_review --ask            # asks the reviewer; needs LLM_API_KEY

--split test is for the figure that counts: only once the reviewer has been chosen with dev.
--readers says against whose marks: the ones of Claude or the ones of people. With people it
also says how far those who marked agree among themselves.
--ask makes one call for each answer without a recorded review and saves each one as it arrives.
With --model and --effort it tries another reviewer; --file keeps it apart from the chosen one.
"""
import json
from dataclasses import replace
from datetime import date
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from ai_gateway.catalog import CATALOG, find
from knowledge.eval import recording
from knowledge.eval.answers import read_json
from knowledge.eval.dataset import SPLITS
from knowledge.eval.review import CLAUDE, READERS, add_person, body_of, cases, report, reviews_file, verdicts
from knowledge.eval.sentences import marking_page, read_marks
from knowledge.review import REVIEW_VERSION


class Command(BaseCommand):
    help = 'Measures the reviewer of the written answers.'

    def add_arguments(self, parser):
        parser.add_argument('--split', choices=SPLITS, default='dev')
        parser.add_argument('--readers', choices=READERS, default=CLAUDE)
        parser.add_argument('--page', type=Path, help='write there the page where people mark the sentences')
        parser.add_argument('--marks', type=Path, help='the text a person copied from that page, to keep their marks')
        parser.add_argument('--person', type=int, help='which one they are: a number, never a name')
        parser.add_argument('--ask', action='store_true', help='ask the reviewer what is not recorded yet')
        parser.add_argument('--model', choices=[deployment.id for deployment in CATALOG], default='groq:gpt-oss-20b')
        parser.add_argument('--effort', choices=('low', 'medium', 'high'), default='low')
        parser.add_argument('--file', type=Path, help='instead of data/reviews-<split>.json')
        recording.add_arguments(parser)

    def handle(self, *args, **options):
        split, file = options['split'], options['file'] or reviews_file(options['split'])
        if options['page']:
            options['page'].write_text(marking_page(), encoding='utf-8', newline='\n')
            return
        if options['marks']:
            if not options['person']:
                raise CommandError('--marks needs --person: a number that is already there replaces the marks it had')
            marks, comments = read_marks(options['marks'].read_text(encoding='utf-8'))
            add_person(options['person'], date.today().isoformat(), marks)
            # The file is public: what they wrote in their own words is only for whoever runs this.
            for sentence_id, comment in comments.items():
                self.stdout.write(f'{sentence_id}: {comment}')
            return
        if options['ask']:
            deployment = replace(find(options['model']), reasoning_effort=options['effort'])
            answers = {case.id: case for case in cases(split)}
            recording.record(
                file, {'model': deployment.model, 'effort': options['effort'], 'review_version': REVIEW_VERSION},
                {key: body_of(case) for key, case in answers.items()}, deployment,
                lambda key, item: _in_a_word(verdicts(answers[key], item)), options, self.stderr.write,
            )
            return
        self.stdout.write(json.dumps(report(split, read_json(file), options['readers']), ensure_ascii=False, indent=1))


def _in_a_word(found):
    return found if isinstance(found, str) else ' '.join(verdict.support for verdict in found)
