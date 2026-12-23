"""
Measures «Cuéntame qué pasa» on its evaluation set (intake/eval).

    python manage.py evaluate_intake --mode rules
    python manage.py evaluate_intake --mode recorded
    python manage.py evaluate_intake --mode model --split dev [--record] [--report informe.md]
    python manage.py evaluate_intake --mode model --set attacks --repeat 5

rules     the keyword rules alone. No network.
recorded  the answers a real model gave, saved in intake/eval/recorded. No network.
model     the live provider of the settings (LLM_BASE_URL, LLM_API_KEY): one
          request per description, paced, waiting out 429s. It spends the
          provider's free quota, about 65 requests for the whole set.

--set attacks measures the attack set of the filter (intake/guardrails.py)
instead of the evaluation descriptions, --tag keeps the descriptions with a tag (for
example injection) and --repeat runs the selection several times: a model
does not always answer the same, and one run says little about an attack.

It never touches the database. The summary goes to stdout and the progress
to stderr.
"""
from pathlib import Path
from urllib.parse import urlparse

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from intake.eval.dataset import load_attacks, load_descriptions
from intake.eval.report import markdown, summarize, summarize_runs, write_report
from intake.eval.runner import PatientProvider, run, save_recording
from intake.prompts import PROMPT_VERSION
from intake.providers import OpenAICompatibleProvider, SimulatedProvider


class Command(BaseCommand):
    help = 'Measures the problem intake (IA-02) on its evaluation set.'

    def add_arguments(self, parser):
        parser.add_argument('--mode', choices=('rules', 'recorded', 'model'), default='rules')
        parser.add_argument('--model', help='Default: LLM_MODEL.')
        parser.add_argument('--split', choices=('all', 'dev', 'test'), default='all')
        parser.add_argument('--set', choices=('descriptions', 'attacks'), default='descriptions',
                            help='descriptions: the evaluation set; attacks: the attack set of the filter.')
        parser.add_argument('--tag', help='Only the descriptions with this tag, for example injection.')
        parser.add_argument('--repeat', type=int, default=1,
                            help='Runs of the selection, only with --mode model: each metric becomes the share of runs right.')
        parser.add_argument('--report', help='Markdown file; the detail per description goes to a .json next to it.')
        parser.add_argument('--record', action='store_true', help='Save the live answers (only with --mode model).')
        parser.add_argument('--pause', type=float, default=2.5, help='Seconds between live requests.')
        parser.add_argument('--temperature', type=float, help='Default: the provider class default.')
        parser.add_argument('--reasoning-effort', help='Default: LLM_REASONING_EFFORT.')

    def handle(self, *args, **options):
        mode = options['mode']
        model = options['model'] or settings.LLM_MODEL
        if options['record'] and mode != 'model':
            raise CommandError('--record only makes sense with --mode model.')
        if options['record'] and (options['set'] != 'descriptions' or options['repeat'] > 1):
            raise CommandError('--record saves one run of the evaluation descriptions, not attacks or repeated runs.')
        if options['repeat'] < 1 or (options['repeat'] > 1 and mode != 'model'):
            raise CommandError('--repeat takes a number from 1, and more than 1 only with --mode model: '
                               'the rules and the recordings always answer the same.')
        source = load_attacks() if options['set'] == 'attacks' else load_descriptions()
        items = [
            item for item in source
            if options['split'] in ('all', item.split) and (not options['tag'] or options['tag'] in item.tags)
        ]
        if not items:
            raise CommandError('No description matches --split and --tag.')

        live = None
        if mode == 'rules':
            provider, title = None, 'reglas'
        elif mode == 'recorded':
            provider = SimulatedProvider.for_model(model)
            if not provider.answers:
                raise CommandError(
                    f'There are no recorded answers of {model} for prompt {PROMPT_VERSION}: '
                    'record them with --mode model --record.'
                )
            title = f'{model}, respuestas grabadas'
        else:
            if not settings.LLM_API_KEY:
                raise CommandError('LLM_API_KEY is empty: --mode model needs the key of the provider.')
            effort = options['reasoning_effort'] if options['reasoning_effort'] is not None else settings.LLM_REASONING_EFFORT
            live = OpenAICompatibleProvider(
                base_url=settings.LLM_BASE_URL,
                api_key=settings.LLM_API_KEY,
                model=model,
                timeout=settings.LLM_TIMEOUT_SECONDS,
                reasoning_effort=effort,
            )
            if options['temperature'] is not None:
                live.temperature = options['temperature']
            provider = PatientProvider(live, pause=options['pause'])
            title = f'{model} en vivo'

        runs = [run(items, provider, progress=self._progress) for _ in range(options['repeat'])]
        results = runs[0]
        report = summarize(items, results) if len(runs) == 1 else summarize_runs(items, runs)
        selection = ', '.join(part for part in (
            'ataques' if options['set'] == 'attacks' else '',
            options['split'],
            f'etiqueta {options["tag"]}' if options['tag'] else '',
            f'{len(runs)} pasadas' if len(runs) > 1 else '',
        ) if part)
        title = f'Cuéntame qué pasa: {title} (prompt {PROMPT_VERSION}, {selection})'
        self.stdout.write(markdown(report, title))
        if options['report']:
            write_report(Path(options['report']), report, title)
            self.stderr.write(f'Report written to {options["report"]}')
        if live is not None:
            self.stderr.write(f'Retries after a 429: {provider.retries}')
        if options['record']:
            run_settings = {
                'host': urlparse(live.base_url).hostname,
                'temperature': live.temperature,
                'reasoning_effort': live.reasoning_effort,
                'max_completion_tokens': live.max_completion_tokens,
            }
            path = save_recording(model, items, results, provider.answers, run_settings)
            self.stderr.write(f'Answers recorded in {path}')

    def _progress(self, number, total, item, result):
        reason = f' ({result.fallback_reason})' if result.fallback_reason else ''
        self.stderr.write(f'{number:>3}/{total} {item.id:<7} {result.source}{reason} {result.latency_ms:.0f} ms')
