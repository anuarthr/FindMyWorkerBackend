"""
Measures the hiring agent (IA-04) on its scenarios.

    python manage.py evaluate_agent [--mode rules|model] [--split dev|test]
                                    [--report informe.md] [--json informe.json [--resume]]

rules  the baseline without a model: no network, a second.
model  the provider in the settings (LLM_PROVIDER=openai). It spends the
       provider's quota: every scenario is a conversation of several calls. It
       says how each one went and, with --json, saves it before the next. If the
       daily limit is reached it stops, and --resume goes on another time.

The workers are invented (hiring_agent/eval/data/world.json): no database.
"""
import json
from datetime import date
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from hiring_agent.deciders import RulesModel, ToolCallingModel
from hiring_agent.eval.runner import PatientModel, QuotaSpent, load_scenarios, markdown, run
from hiring_agent.prompts import AGENT_PROMPT_VERSION


class Command(BaseCommand):
    help = 'Measures the hiring agent (IA-04) on its scenarios.'

    def add_arguments(self, parser):
        parser.add_argument('--mode', choices=('rules', 'model'), default='rules')
        parser.add_argument('--split', choices=('dev', 'test'))
        parser.add_argument('--pause', type=float, default=2.5, help='Seconds before each live request.')
        parser.add_argument('--report', help='Also write the Markdown report to this file.')
        parser.add_argument('--json', help='Also write every conversation to this file, as they finish.')
        parser.add_argument('--resume', action='store_true', help='Go on with the scenarios missing in --json.')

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
        path = Path(options['json']) if options['json'] else None
        about = {'model': name, 'prompt': AGENT_PROMPT_VERSION, 'split': options['split']}
        results = self._earlier(path, about, options)
        self._save(path, about, results)  # before the first call: a path that does not work costs nothing
        try:
            for result in run(model, options['split'], done={result['id'] for result in results}):
                results.append(result)
                self._save(path, about, results)
                if options['mode'] == 'model':
                    self.stderr.write(f"{result['id']}: {'; '.join(result['failures']) or 'completo'}")
        except QuotaSpent as spent:
            total = len(load_scenarios(options['split']))
            raise CommandError(
                f'The provider asks to wait {spent.seconds / 60:.0f} minutes: it looks like its daily limit. '
                f'{len(results)} of {total} scenarios are done'
                + (f' and saved in {path}: go on later with --resume.' if path else ', and lost without --json.')
            ) from None
        text = markdown(
            results, f'Agente (IA-04): {name}, prompt {AGENT_PROMPT_VERSION}, medido el {date.today().isoformat()}',
        )
        self.stdout.write(text)
        if options['report']:
            Path(options['report']).write_text(text, encoding='utf-8')

    @staticmethod
    def _earlier(path, about, options):
        """The results --resume keeps, or none. A file that cost quota is never overwritten."""
        exists = bool(path) and path.exists()
        if not options['resume']:
            if exists and options['mode'] == 'model':
                raise CommandError(f'{path} already exists: add --resume to go on, or use another name.')
            return []
        if not exists:
            raise CommandError('--resume needs --json with the file of the run that stopped.')
        earlier = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(earlier, dict) or {key: earlier.get(key) for key in about} != about:
            raise CommandError(f'{path} is not a run with this model, prompt and split.')
        return earlier['results']

    @staticmethod
    def _save(path, about, results):
        """Through another file: a cut in the middle must not lose what was there."""
        if path:
            draft = path.with_name(f'{path.name}.tmp')
            draft.write_text(json.dumps({**about, 'results': results}, ensure_ascii=False, indent=1), encoding='utf-8')
            draft.replace(path)
