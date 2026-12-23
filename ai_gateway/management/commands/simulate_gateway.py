"""
Compares the routing strategies over simulated days (ai_gateway/simulation.py).

    python manage.py simulate_gateway [--runs 10] [--scenario busy]

The models are the ones in the settings (LLM_MODEL and LLM_FALLBACKS), so that
adding one can be tried here first. No network, no database and no quota
spent. The tables of docs/AI_GATEWAY.md come from here.
"""
from django.core.management.base import BaseCommand, CommandError

from ai_gateway.routes import configured_deployments
from ai_gateway.simulation import LATENCY_MS, SCENARIOS, compare, markdown


class Command(BaseCommand):
    help = 'Compares the routing strategies of the AI gateway over simulated days.'

    def add_arguments(self, parser):
        parser.add_argument('--runs', type=int, default=10, help='Simulated days per strategy.')
        parser.add_argument('--scenario', choices=[scenario.name for scenario in SCENARIOS], help='Default: all.')

    def handle(self, *args, **options):
        chosen = [scenario for scenario in SCENARIOS if options['scenario'] in (None, scenario.name)]
        deployments = tuple(configured_deployments())
        unmeasured = [deployment.id for deployment in deployments if deployment.id not in LATENCY_MS]
        if unmeasured:
            raise CommandError(f'No measured latency for {", ".join(unmeasured)} (LATENCY_MS in ai_gateway/simulation.py).')
        self.stdout.write(markdown({
            scenario: compare(scenario, options['runs'], deployments) for scenario in chosen
        }))
