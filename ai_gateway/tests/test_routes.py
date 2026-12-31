"""Qué modelos usa cada función: el de las variables LLM_* y sus respaldos, cada uno con su clave."""
from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase, override_settings

from ai_gateway.catalog import CATALOG, GROQ_FREE, GROQ_URL
from ai_gateway.routes import api_key, configured_deployments, daily_capacity, get_route, main_deployment
from ai_gateway.state import state_of

from .helpers import NOW, call

GROQ = {
    'LLM_BASE_URL': f'{GROQ_URL}/', 'LLM_MODEL': 'openai/gpt-oss-20b', 'LLM_API_KEY': 'clave-de-groq',
    'LLM_REASONING_EFFORT': 'medium', 'LLM_DAILY_REQUEST_LIMIT': 80, 'LLM_DAILY_TOKEN_QUOTA': 150_000,
    'LLM_FALLBACKS': ['groq:gpt-oss-120b', 'groq:qwen3.8-27b'], 'LLM_ROUTING': 'priority',
    'LLM_TIMEOUT_SECONDS': 9, 'LLM_DEADLINE_SECONDS': 15, 'HIRING_AGENT_DAILY_REQUEST_LIMIT': 40,
}


class CatalogTests(SimpleTestCase):

    def test_ids_are_unique_and_fit_in_the_ledger(self):
        self.assertEqual(len({deployment.id for deployment in CATALOG}), len(CATALOG))
        for deployment in CATALOG:
            with self.subTest(deployment=deployment.id):
                self.assertEqual(deployment.id.split(':')[0], deployment.provider)
                self.assertLessEqual(len(deployment.id), 60)
                self.assertLessEqual(len(deployment.provider), 20)


@override_settings(**GROQ)
class RouteTests(SimpleTestCase):

    def test_the_main_model_comes_from_the_settings(self):
        main = main_deployment()
        self.assertEqual((main.id, main.provider, main.reasoning_effort), ('groq:gpt-oss-20b', 'groq', 'medium'))
        self.assertEqual((main.limits.requests_per_day, main.limits.tokens_per_day), (80, 150_000))
        # Los límites por minuto son los del catálogo.
        self.assertEqual(main.limits.requests_per_minute, GROQ_FREE.requests_per_minute)

    def test_the_route(self):
        route = get_route('intake')
        self.assertEqual(
            [deployment.id for deployment in route.deployments],
            ['groq:gpt-oss-20b', 'groq:gpt-oss-120b', 'groq:qwen3.8-27b'],
        )
        self.assertEqual((route.strategy, route.attempt_timeout, route.deadline), ('priority', 9, 15))
        self.assertEqual(daily_capacity('intake'), (80 + 90 + 90, 150_000 + 200_000 + 200_000))

    def test_the_agent_has_a_part_of_the_main_model(self):
        [main] = get_route('agent').deployments  # los respaldos no se midieron con el agente
        self.assertEqual(main.id, 'groq:gpt-oss-20b')
        # Los tokens del día, en la misma proporción; el minuto es de los dos.
        self.assertEqual((main.limits.requests_per_day, main.limits.tokens_per_day), (40, 75_000))
        self.assertEqual(main.limits.tokens_per_minute, GROQ_FREE.tokens_per_minute)
        with self.settings(HIRING_AGENT_DAILY_REQUEST_LIMIT=500):
            self.assertEqual(get_route('agent').deployments, (main_deployment(),))

    def test_the_agent_stops_before_the_descriptions_run_out(self):
        """Cuentan las peticiones de los dos: gastadas las 40, las otras 40 son de «Cuéntame qué pasa»."""
        agent, intake = (get_route(name).deployments[0] for name in ('agent', 'intake'))
        for spent, states in ((39, ('ready', 'ready')), (40, ('daily_limit', 'ready')), (80, ('daily_limit', 'daily_limit'))):
            with self.subTest(spent=spent):
                calls = [call(agent.id, ago=3_600) for _ in range(spent)]
                self.assertEqual(tuple(state_of(model, calls, NOW).name for model in (agent, intake)), states)

    @override_settings(LLM_FALLBACKS=['groq:gpt-oss-20b', 'groq:gpt-oss-120b', 'groq:gpt-oss-120b'])
    def test_a_repeated_model_counts_once(self):
        self.assertEqual([deployment.id for deployment in configured_deployments()], ['groq:gpt-oss-20b', 'groq:gpt-oss-120b'])

    @override_settings(LLM_API_KEY='')
    def test_without_a_key_nobody_is_in_the_route(self):
        self.assertEqual((get_route('intake').deployments, get_route('agent').deployments), ((), ()))
        # El panel de calidad compara con el tope de siempre.
        self.assertEqual(daily_capacity('intake'), (80, 150_000))

    @override_settings(LLM_BASE_URL='http://127.0.0.1:20128/v1', LLM_MODEL='mi-combo', LLM_API_KEY='clave-local')
    def test_any_compatible_server_can_be_the_main_one(self):
        main, *fallbacks = configured_deployments()
        self.assertEqual((main.id, main.base_url), ('custom:mi-combo', 'http://127.0.0.1:20128/v1'))
        self.assertIsNone(main.limits.requests_per_minute)
        self.assertEqual(api_key(main), 'clave-local')
        # La clave de un servidor no viaja a otro: sin la suya, los de Groq quedan fuera.
        self.assertEqual([api_key(fallback) for fallback in fallbacks], ['', ''])
        self.assertEqual(get_route('intake').deployments, (main,))

    @override_settings(KNOWLEDGE_DAILY_REQUEST_LIMIT=40)
    def test_the_written_answers_stop_before_the_intake_does(self):
        """Solo el modelo medido, con topes más bajos que los que tiene para «Cuéntame qué pasa»"""
        deployment, = get_route('knowledge').deployments
        self.assertEqual(deployment.id, 'groq:gpt-oss-120b')
        self.assertEqual((deployment.limits.requests_per_day, deployment.limits.tokens_per_minute), (40, 5_200))
        for_the_intake = get_route('intake').deployments[1]
        self.assertEqual((for_the_intake.id, for_the_intake.limits), ('groq:gpt-oss-120b', GROQ_FREE))
        with self.settings(KNOWLEDGE_DAILY_REQUEST_LIMIT=500):
            self.assertEqual(get_route('knowledge').deployments[0].limits.requests_per_day, 90)
        with self.settings(LLM_API_KEY=''):
            self.assertEqual(get_route('knowledge').deployments, ())

    @override_settings(KNOWLEDGE_DAILY_REQUEST_LIMIT=40)
    def test_who_reads_the_written_answers_is_not_who_writes_them(self):
        """El modelo principal de «Cuéntame qué pasa», hasta el nivel de la ayuda"""
        (writer,), (reviewer,) = (get_route(name).deployments for name in ('knowledge', 'knowledge_review'))
        self.assertEqual((writer.id, reviewer.id), ('groq:gpt-oss-120b', 'groq:gpt-oss-20b'))
        self.assertEqual(reviewer.limits, writer.limits)

    @override_settings(CHAT_AGREEMENTS_DAILY_REQUEST_LIMIT=40)
    def test_the_agreements_of_a_chat_stop_before_the_intake_does(self):
        """El mismo modelo que la ayuda, hasta su propio nivel"""
        deployment, = get_route('agreements').deployments
        self.assertEqual(deployment.id, 'groq:gpt-oss-120b')
        self.assertEqual((deployment.limits.requests_per_day, deployment.limits.tokens_per_minute), (40, 5_200))
        for change, requests in (({'CHAT_AGREEMENTS_DAILY_REQUEST_LIMIT': 500}, 90), ({'KNOWLEDGE_DAILY_REQUEST_LIMIT': 5}, 40)):
            with self.subTest(change=change), self.settings(**change):
                self.assertEqual(get_route('agreements').deployments[0].limits.requests_per_day, requests)
        with self.settings(LLM_API_KEY=''):
            self.assertEqual(get_route('agreements').deployments, ())

    def test_a_wrong_name_says_what_to_write(self):
        with self.settings(LLM_FALLBACKS=['groq:gpt-oss-12b']), self.assertRaisesMessage(ImproperlyConfigured, 'groq:gpt-oss-120b'):
            get_route('intake')
        with self.settings(LLM_ROUTING='la-mejor'), self.assertRaisesMessage(ImproperlyConfigured, 'priority'):
            get_route('intake')
        with self.assertRaises(KeyError):
            get_route('otra')
