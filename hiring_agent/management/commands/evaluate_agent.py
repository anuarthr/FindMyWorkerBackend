"""
Measures the hiring agent (IA-04) on its twenty scenarios.

    python manage.py evaluate_agent [--mode rules|model] [--split dev|test]
                                    [--report informe.md] [--json informe.json]

rules  the baseline without a model: no network, a second.
model  the provider in the settings (LLM_PROVIDER=openai). It spends the
       provider's quota: every scenario is a conversation of several calls.

The workers are invented (hiring_agent/eval/data/world.json): no database.
"""
import json
from datetime import date
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from hiring_agent.deciders import RulesModel, ToolCallingModel
from hiring_agent.eval.runner import PatientModel, markdown, run
from hiring_agent.prompts import AGENT_PROMPT_VERSION


class Command(BaseCommand):
    help = 'Measures the hiring agent (IA-04) on its scenarios.'

    def add_arguments(self, parser):
        parser.add_argument('--mode', choices=('rules', 'model'), default='rules')
        parser.add_argument('--split', choices=('dev', 'test'))
        parser.add_argument('--pause', type=float, default=2.5, help='Seconds before each live request.')
        parser.add_argument('--report', help='Also write the Markdown report to this file.')
        parser.add_argument('--json', help='Also write every conversation to this file.')

    def handle(self, *args, **options):
        if options['mode'] == 'rules':
            model, name = RulesModel(), 'reglas'
        else:
            if settings.LLM_PROVIDER != 'openai' or not settings.LLM_API_KEY:
                raise CommandError('--mode model needs LLM_PROVIDER=openai and LLM_API_KEY.')
            live = ToolCallingModel(
                settings.LLM_BASE_URL, settings.LLM_API_KEY, settings.LLM_MODEL,
                settings.LLM_TIMEOUT_SECONDS, settings.LLM_REASONING_EFFORT,
            )
            model, name = PatientModel(live, options['pause']), settings.LLM_MODEL
        results = run(model, options['split'])
        text = markdown(
            results, f'Agente (IA-04): {name}, prompt {AGENT_PROMPT_VERSION}, medido el {date.today().isoformat()}',
        )
        self.stdout.write(text)
        if options['report']:
            Path(options['report']).write_text(text, encoding='utf-8')
        if options['json']:
            Path(options['json']).write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding='utf-8')
