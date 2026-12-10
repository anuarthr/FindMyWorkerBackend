"""
Measures «Cuéntame qué pasa» on its evaluation set (intake/eval).

    python manage.py evaluate_intake --mode rules
    python manage.py evaluate_intake --mode recorded
    python manage.py evaluate_intake --mode model --split dev [--record] [--report informe.md]

rules     the keyword rules alone. No network.
recorded  the answers a real model gave, saved in intake/eval/recorded. No network.
model     the live provider of the settings (LLM_BASE_URL, LLM_API_KEY): one
          request per description, paced, waiting out 429s. It spends the
          provider's free quota, about 60 requests for the whole set.

It never touches the database. The summary goes to stdout and the progress
to stderr.
"""
from pathlib import Path
from urllib.parse import urlparse

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from intake.eval.dataset import load_descriptions
from intake.eval.report import markdown, summarize, write_report
from intake.eval.runner import PatientProvider, run, save_recording
from intake.prompts import PROMPT_VERSION
from intake.providers import OpenAICompatibleProvider, SimulatedProvider


class Command(BaseCommand):
    help = 'Measures the problem intake (IA-02) on its evaluation set.'

    def add_arguments(self, parser):
        parser.add_argument('--mode', choices=('rules', 'recorded', 'model'), default='rules')
        parser.add_argument('--model', help='Default: LLM_MODEL.')
        parser.add_argument('--split', choices=('all', 'dev', 'test'), default='all')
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
        items = [item for item in load_descriptions() if options['split'] in ('all', item.split)]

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

        results = run(items, provider, progress=self._progress)
        report = summarize(items, results)
        title = f'Cuéntame qué pasa: {title} (prompt {PROMPT_VERSION}, {options["split"]})'
        self.stdout.write(markdown(report, title))
        if options['report']:
            write_report(Path(options['report']), report, title)
            self.stderr.write(f'Report written to {options["report"]}')
        if live is not None:
            self.stderr.write(f'Retries after a 429: {provider.retries}')
        if options['record']:
            run_settings = {
                'host': urlparse(live.url).hostname,
                'temperature': live.temperature,
                'reasoning_effort': live.reasoning_effort,
                'max_completion_tokens': live.max_completion_tokens,
            }
            path = save_recording(model, items, results, provider.answers, run_settings)
            self.stderr.write(f'Answers recorded in {path}')

    def _progress(self, number, total, item, result):
        reason = f' ({result.fallback_reason})' if result.fallback_reason else ''
        self.stderr.write(f'{number:>3}/{total} {item.id:<7} {result.source}{reason} {result.latency_ms:.0f} ms')
