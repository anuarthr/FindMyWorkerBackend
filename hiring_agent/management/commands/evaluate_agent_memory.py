"""
Compares what the model can be sent of a long conversation with the hiring agent (IA-14).

    python manage.py evaluate_agent_memory [--report informe.md]
    python manage.py evaluate_agent_memory --mode summaries --pause 15
    python manage.py evaluate_agent_memory --mode answers --strategies todo,notas --json respuestas.json --pause 15

context    tokens of the next call and facts that are still in it. No network, a second.
summaries  asks the model in the settings to summarize the old turns and records it: 8 requests.
answers    asks it the last message of each conversation: some 2 requests for each
           conversation and strategy.

Both live modes save after each answer: when the quota of the day runs out, the same
command goes on later where it stopped.
"""
import json
import time
from datetime import date
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from hiring_agent.deciders import ToolCallingModel
from hiring_agent.eval import memory
from hiring_agent.eval.runner import PatientModel, RunStopped
from hiring_agent.eval.world import World
from intake.providers import ProviderError

# A longer wait is the quota of the day, not the one of the minute.
MAX_WAIT_SECONDS = 120


class Metered(ToolCallingModel):
    """Keeps what the provider says that each call weighed, and how much of it was already in its cache."""

    def __init__(self, *args):
        super().__init__(*args)
        self.usages = []

    def post(self, body):
        payload = super().post(body)
        self.usages.append(payload.get('usage') or {})
        return payload


class Command(BaseCommand):
    help = 'Compares what the model can be sent of a long conversation with the agent (IA-14).'

    def add_arguments(self, parser):
        parser.add_argument('--mode', choices=('context', 'summaries', 'answers'), default='context')
        parser.add_argument('--strategies', default=','.join(memory.STRATEGIES))
        parser.add_argument('--pause', type=float, default=15, help='Seconds before each live request.')
        parser.add_argument('--report', help='Also write the Markdown report to this file.')
        parser.add_argument('--json', help='File of the answers, to go on with it.')

    def handle(self, *args, **options):
        strategies = options['strategies'].split(',')
        if unknown := set(strategies) - set(memory.STRATEGIES):
            raise CommandError(f"Unknown strategies: {', '.join(sorted(unknown))}.")
        if options['mode'] == 'context':
            text = memory.context_report(memory.compare(strategies), date.today(), memory.growth())
        elif options['mode'] == 'summaries':
            text = self._summaries(options)
        else:
            text = self._answers(options, strategies)
        self.stdout.write(text)
        if options['report']:
            Path(options['report']).write_text(text, encoding='utf-8')

    def _live(self):
        if settings.LLM_PROVIDER != 'openai' or not settings.LLM_API_KEY:
            raise CommandError('This mode needs LLM_PROVIDER=openai and LLM_API_KEY.')
        return Metered(
            settings.LLM_BASE_URL, settings.LLM_API_KEY, settings.LLM_MODEL,
            settings.LLM_TIMEOUT_SECONDS, settings.LLM_REASONING_EFFORT,
        )

    @staticmethod
    def _sleep(seconds):
        if seconds > MAX_WAIT_SECONDS:
            raise CommandError(f'The provider asks to wait {seconds:.0f} s: run the same command later.')
        time.sleep(seconds)

    def _summaries(self, options):
        live, world, recorded = self._live(), World(), memory.load_summaries()
        if (recorded.get('model'), recorded.get('prompt')) != (settings.LLM_MODEL, memory.SUMMARY_PROMPT):
            recorded = {
                'about': 'Resúmenes de los turnos viejos de long_conversations.json escritos por un modelo real, para '
                         'compararlos sin red con las notas del código (hiring_agent/eval/memory.py).',
                'model': settings.LLM_MODEL, 'recorded_on': date.today().isoformat(),
                'prompt': memory.SUMMARY_PROMPT, 'summaries': {},
            }
        for item in memory.load():
            if item['id'] not in recorded['summaries']:
                recorded['summaries'][item['id']] = self._summary(item, live, world, options['pause'])
                memory.SUMMARIES_FILE.write_text(
                    json.dumps(recorded, ensure_ascii=False, indent=1) + '\n', encoding='utf-8',
                )
        return memory.context_report(memory.compare(('resumen', 'notas')), date.today())

    def _summary(self, item, live, world, pause):
        for attempt in range(PatientModel.max_retries + 1):
            self._sleep(pause)
            try:
                return memory.summarize(item, live, world)
            except ProviderError as error:
                if error.reason != 'rate_limited' or attempt == PatientModel.max_retries:
                    raise CommandError(f"{item['id']}: {error}") from None
                self._sleep(error.retry_after or 30)

    def _answers(self, options, strategies):
        if not options['json']:
            raise CommandError('--mode answers needs --json, to save each answer.')
        file = Path(options['json'])
        done = json.loads(file.read_text(encoding='utf-8')) if file.exists() else []
        live, world = self._live(), World()
        model = PatientModel(live, options['pause'])
        summaries = memory.load_summaries().get('summaries', {})
        for item in memory.load():
            for strategy in strategies:
                if any((row['id'], row['strategy']) == (item['id'], strategy) for row in done):
                    continue
                live.usages = []
                try:
                    row = memory.run_last(item, strategy, model, world, summaries.get(item['id'], ''))
                except RunStopped as reason:
                    raise CommandError(f'{reason}. The rest is saved: run the same command later.') from None
                row['usage'] = live.usages
                if row['stop_reason']:
                    self.stderr.write(f"{item['id']} {strategy}: {row['stop_reason']} {row['provider_errors']}")
                done.append(row)
                file.write_text(json.dumps(done, ensure_ascii=False, indent=1), encoding='utf-8')
                self.stderr.write(f"{item['id']} {strategy}: {'; '.join(row['failures']) or 'bien'}")
        return memory.answers_report(done, settings.LLM_MODEL, date.today())
