"""
GET /api/admin/metrics/ai-evaluations/: lo que se midió de cada función de IA.

Aquí se mira que la respuesta diga lo mismo que los ficheros, la portada, los documentos y la guía
de la web, qué queda si falta un fichero y qué sale «en uso» con cada configuración. Que los
ficheros digan la verdad lo miran las pruebas de cada evaluación.
"""
import json
import re
import shutil
import subprocess
import sys
from fnmatch import fnmatchcase
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import SimpleTestCase, override_settings
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import AccessToken

from core import ai_evaluations
from core.ai_evaluations import evaluations, stored, versus
from core.test_rate_limits_doc import GUIDE
from core.test_readme import BASE, load, read, recorded
from hiring_agent.toolbox import DatabaseToolbox

URL = '/api/admin/metrics/ai-evaluations/'
User = get_user_model()

KEYS = [
    'worker_search', 'problem_intake', 'hiring_agent', 'help_retrieval', 'help_answers', 'help_review',
    'chat_agreements', 'trade_classifier', 'review_aspects', 'model_gateway', 'agent_memory',
]
# Lo que trae cada medida, la principal y las demás.
PART = ['metric', 'cases', 'unit', 'held_out', 'graded_by', 'measured_on', 'repeated_in_ci', 'results', 'comparisons']

# Sin clave contestan las reglas. Con ella y todo encendido, el modelo de cada función.
WITHOUT_KEY = {
    'LLM_PROVIDER': 'simulated', 'LLM_API_KEY': '', 'CLOUDFLARE_ACCOUNT_ID': '', 'CLOUDFLARE_API_TOKEN': '',
    'HIRING_AGENT_ENABLED': False, 'KNOWLEDGE_ANSWERS': False, 'CHAT_AGREEMENTS': False,
}
WITH_KEY = {
    **WITHOUT_KEY, 'LLM_PROVIDER': 'openai', 'LLM_API_KEY': 'clave-falsa',
    'LLM_BASE_URL': 'https://api.groq.com/openai/v1', 'LLM_MODEL': 'openai/gpt-oss-20b',
    'LLM_FALLBACKS': ['groq:gpt-oss-120b'], 'LLM_ROUTING': 'priority',
    'HIRING_AGENT_ENABLED': True, 'HIRING_AGENT_DAILY_REQUEST_LIMIT': 40,
    'KNOWLEDGE_ANSWERS': True, 'KNOWLEDGE_REVIEW': True, 'KNOWLEDGE_DAILY_REQUEST_LIMIT': 40,
    'CHAT_AGREEMENTS': True, 'CHAT_AGREEMENTS_DAILY_REQUEST_LIMIT': 40,
}

# Cómo se llama en su fichero cada resultado.
SEARCHES = {
    'tfidf': 'tfidf', 'hybrid': 'hybrid', 'vectors': 'vectors', 'tfidf_vectors': 'tfidf+vectors',
    'hybrid_vectors': 'hybrid+vectors', 'hybrid_trade_vectors': 'hybrid+trade+vectors',
}
UNDERSTOOD = {'rules': 'rules', 'gpt-oss-20b': 'recorded', 'gpt-oss-120b': 'fallbacks/0'}
COMPLETED = {'rules': 'rules', 'gpt-oss-20b': 'runs'}
SCORES = {'words': 'words', 'vectors': 'vectors'}
LISTS = {**SCORES, 'hybrid': 'hybrid'}
WRITTEN = {'search_then_model': 'search, then model', 'model': 'model'}
DECIDED = {'search': 'search', **WRITTEN}
TOLD_APART = {'common_words': 'without a model', 'model': 'sentences'}
STOPPED = {'no_review': 'nothing', 'model': 'partly or no'}
READERS = {
    'rules': 'rules', 'model': 'model', 'model_without_rules': 'model without the rules',
    'model_without_checks': 'model without the checks',
}
CLASSIFIED = {'rules': 'rules_macro_f1', 'classifier': 'macro_f1'}
REVIEWED = {'rules': 'reglas', 'trained_model': 'modelo', 'both': 'juntos'}
ROUTED = {name: name for name in ('no_fallback', 'priority', 'round_robin', 'most_quota_left', 'lowest_latency')}
SENT = {'whole_log': 'todo', 'without_results': 'sin_resultados', 'app': 'app'}
REMEMBERED = {'whole_log': 'todo', 'without_results': 'sin_resultados', 'notes': 'notas', 'last_two_turns': 'ventana'}

# De cada medida, en el orden en que sale: su clave, cuántos casos son, de cuántos es la cuenta (None
# si el fichero no guarda una cuenta) y dónde está cada resultado. En {} va su nombre en el fichero.
# Con « + », la suma de dos números.
MEASURED = {
    'worker_search': [('ndcg_at_5', 'queries/test', None, 'ndcg@5/test/{}', SEARCHES)],
    'problem_intake': [
        ('trade_accuracy', 'test/in_scope', 'test/in_scope', '{}/test_right/profession', UNDERSTOOD),
        ('urgency_accuracy', 'test/in_scope', 'test/in_scope', '{}/test_right/urgency', UNDERSTOOD),
        ('scope_accuracy', 'test/descriptions', 'test/descriptions', '{}/test_right/in_scope', UNDERSTOOD),
    ],
    'hiring_agent': [
        ('scenarios_completed', 'runs/dev/scenarios', '{}/dev/scenarios', '{}/dev/complete', COMPLETED),
        ('verdicts_right', 'runs/dev/verdicts', '{}/dev/verdicts', '{}/dev/verdicts_right', COMPLETED),
        ('scenarios_completed', 'runs/test/scenarios', '{}/test/scenarios', '{}/test/complete', COMPLETED),
    ],
    'help_retrieval': [
        ('recall_at_5', 'questions/answerable', None, 'test/systems/{}/recall@5', LISTS),
        ('ndcg_at_5', 'questions/answerable', None, 'test/systems/{}/ndcg@5', LISTS),
        ('answered', 'questions/answerable', None, 'test/abstention/{}/answered', SCORES),
        ('silent_without_answer', 'questions/unanswerable', None, 'test/abstention/{}/abstained', SCORES),
    ],
    'help_answers': [
        ('answers_right', 'policies/model/answerable', 'policies/{}/answerable', 'policies/{}/right', WRITTEN),
        ('answers_fully_supported', 'policies/model/answerable', 'policies/{}/answerable',
         'policies/{}/all_supported', WRITTEN),
        ('answered', 'policies/model/answerable', 'policies/{}/answerable', 'policies/{}/answered', DECIDED),
        ('silent_without_answer', 'policies/model/unanswerable', 'policies/{}/unanswerable', 'policies/{}/silent',
         DECIDED),
    ],
    'help_review': [
        ('wrong_sentences_found', 'test/sentences/found/of', 'test/{}/found/of', 'test/{}/found/hits', TOLD_APART),
        ('good_sentences_accused', 'test/sentences/accused/of', 'test/{}/accused/of', 'test/{}/accused/hits',
         TOLD_APART),
        ('answers_shown_with_an_error', 'test/answers/nothing/shown/bad + test/answers/nothing/shown/good',
         'test/answers/{0}/shown/bad + test/answers/{0}/shown/good', 'test/answers/{}/shown/bad', STOPPED),
        ('good_answers_shown', 'test/answers/nothing/shown/good',
         'test/answers/{0}/shown/good + test/answers/{0}/stopped/good', 'test/answers/{}/shown/good', STOPPED),
    ],
    'chat_agreements': [
        ('agreements_right', 'chats', 'readers/{0}/agreed/right + readers/{0}/agreed/missed',
         'readers/{}/agreed/right', READERS),
        ('agreements_made_up', 'chats', None, 'readers/{}/agreed/made_up', READERS),
        ('chats_without_errors', 'chats', 'readers/{}/chats', 'readers/{}/chats_all_right', READERS),
    ],
    'trade_classifier': [('macro_f1', 'texts/test', None, '{}/test', CLASSIFIED)],
    'review_aspects': [
        ('macro_f1', 'reviews/test', None, 'macro_f1/test/{}', REVIEWED),
        ('complaints_read_as_praise', 'complaints/test', 'complaints/test', 'complaints_read_as_praise/test/{}',
         REVIEWED),
    ],
    'model_gateway': [('answered_by_a_model', 'requests', None, 'answered/{}', ROUTED)],
    'agent_memory': [
        ('prompt_tokens', 'turns', None, 'tokens/{}', SENT),
        ('facts_kept', 'turns', 'facts', 'kept/{}', SENT),
        ('last_answers_right', 'last_answer/conversations', 'last_answer/conversations', 'last_answer/right/{}',
         REMEMBERED),
    ],
}

# Las comparaciones de cada medida, por su lugar, y dónde está su valor p o su intervalo.
AGAINST_THE_RULES = [('gpt-oss-20b', 'rules'), ('gpt-oss-120b', 'rules')]
COMPARED = {
    ('worker_search', 0): ('test_differences/{} - {}', [
        ('hybrid', 'tfidf'), ('vectors', 'tfidf'), ('tfidf_vectors', 'tfidf'), ('vectors', 'hybrid'),
        ('hybrid_vectors', 'hybrid'), ('hybrid_trade_vectors', 'hybrid'),
    ]),
    ('problem_intake', 0): ('{}/test_p_against_rules/profession', AGAINST_THE_RULES),
    ('problem_intake', 1): ('{}/test_p_against_rules/urgency', AGAINST_THE_RULES),
    ('problem_intake', 2): ('{}/test_p_against_rules/in_scope', AGAINST_THE_RULES),
    ('hiring_agent', 0): ('{}/dev/p_against_rules/complete', AGAINST_THE_RULES[:1]),
    ('hiring_agent', 1): ('{}/dev/p_against_rules/verdicts_right', AGAINST_THE_RULES[:1]),
    ('hiring_agent', 2): ('{}/test/p_against_rules/complete', AGAINST_THE_RULES[:1]),
    ('help_retrieval', 1): ('test/differences/{} - {}', [
        ('vectors', 'words'), ('hybrid', 'words'), ('hybrid', 'vectors'),
    ]),
    ('help_review', 0): ('test/against no model/found/p', [('model', 'common_words')]),
    ('help_review', 1): ('test/against no model/accused/p', [('model', 'common_words')]),
    ('chat_agreements', 0): ('model_against_rules/agreed/p', [('model', 'rules')]),
    ('chat_agreements', 2): ('model_against_rules/chats_all_right/p', [('model', 'rules')]),
    ('trade_classifier', 0): ('classifier_minus_rules/test', [('classifier', 'rules')]),
    ('review_aspects', 0): ('minus_rules/macro_f1/test/{}', [('trained_model', 'rules'), ('both', 'rules')]),
    ('review_aspects', 1): (
        'minus_rules/complaints_read_as_praise/test/{}', [('trained_model', 'rules'), ('both', 'rules')],
    ),
    # Sin número: que puede ser suerte lo dice el documento (hiring_agent/tests/test_memory_eval.py).
    ('agent_memory', 2): (None, [('notes', 'whole_log')]),
}

# Los resultados que salen de los vectores guardados.
OF_THE_VECTORS = {
    'worker_search': {'vectors', 'tfidf_vectors', 'hybrid_vectors', 'hybrid_trade_vectors'},
    'help_retrieval': {'vectors', 'hybrid'},
}

# Quién escribió los casos, con las palabras del documento de cada evaluación. Los de las otras no lo dicen.
WROTE_THEM = {
    'worker_search': ('rule_author', 'los escribió la misma persona que diseñó la regla de relevancia'),
    'hiring_agent': ('language_model', 'los escribió Claude (un modelo de lenguaje de Anthropic)'),
    'help_retrieval': ('language_model', 'Las escribió Claude el 2026-12-23'),
    'help_answers': ('language_model', 'Claude escribió las preguntas y leyó las respuestas.'),
    'help_review': ('language_model', 'Claude escribió las preguntas y leyó las respuestas.'),
    'chat_agreements': ('language_model', 'Los inventó y los marcó Claude (un modelo de lenguaje de Anthropic)'),
    'review_aspects': ('language_model', 'Las escribió Claude (un modelo de lenguaje de Anthropic)'),
}


def at(file, path):
    for step in path.split('/'):
        file = file[int(step)] if isinstance(file, list) else file[step]
    return file


def parts(evaluation):
    """La medida principal y las demás."""
    return [{name: evaluation[name] for name in PART}, *evaluation['also_measured']]


def every_part():
    """[(función, su fichero, lugar de la medida, la medida), ...]"""
    return [
        (each['key'], load(each['source']), place, part)
        for each in evaluations() for place, part in enumerate(parts(each))
    ]


def in_use():
    """{función: [los resultados en uso de cada medida]}"""
    return {
        each['key']: [[row['name'] for row in part['results'] if row['in_use']] for part in parts(each)]
        for each in evaluations()
    }


def runs(file):
    """Las veces que contestó un modelo, estén donde estén en el fichero: {(modelo, instrucciones, fecha)}"""
    if isinstance(file, list):
        return set().union(*map(runs, file))
    if not isinstance(file, dict):
        return set()
    found = set().union(*map(runs, file.values()))
    if isinstance(file.get('model'), str):
        version = file.get('prompt_version') or file.get('review_version')
        found.add((file['model'], version, file.get('measured_on') or file['asked_on']))
    return found


class AIEvaluationsViewTests(APITestCase):

    @classmethod
    def setUpTestData(cls):
        cls.admin, cls.customer, cls.worker = (
            User.objects.create_user(
                email=f'{role.lower()}@evaluaciones.test', password='ClaveSegura123', role=role,
                is_staff=role == 'ADMIN',
            )
            for role in ('ADMIN', 'CLIENT', 'WORKER')
        )

    def setUp(self):
        cache.clear()  # el límite de peticiones vive en la caché
        self.addCleanup(cache.clear)

    def test_only_administrators(self):
        for user, status in ((None, 401), (self.customer, 403), (self.worker, 403), (self.admin, 200)):
            with self.subTest(user=user):
                self.client.force_authenticate(user)
                response = self.client.get(URL)
                self.assertEqual(response.status_code, status)
                self.assertEqual('evaluations' in response.data, status == 200)

    def test_it_only_reads(self):
        self.client.force_authenticate(self.admin)
        for method in ('post', 'put', 'patch', 'delete'):
            with self.subTest(method=method):
                self.assertEqual(getattr(self.client, method)(URL).status_code, 405)

    def test_the_only_query_is_the_one_of_the_session(self):
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {AccessToken.for_user(self.admin)}')
        with self.assertNumQueries(1):  # de quién es la sesión
            response = self.client.get(URL)
        self.assertEqual(response.json(), {'evaluations': evaluations()})


class FiguresTests(SimpleTestCase):

    def setUp(self):
        self.maxDiff = None

    def test_every_figure_is_the_one_of_its_file(self):
        found = every_part()
        self.assertEqual(
            [(key, part['metric']['key']) for key, _, _, part in found],
            [(key, metric) for key, measured in MEASURED.items() for metric, *_ in measured],
        )
        for key, file, place, part in found:
            _, cases, of, path, names = MEASURED[key][place]
            with self.subTest(key=key, place=place):
                self.assertEqual(part['cases'], sum(at(file, step) for step in cases.split(' + ')))
                self.assertEqual([row['name'] for row in part['results']], list(names))
                for row in part['results']:
                    name = names[row['name']]
                    self.assertEqual(row['count' if of else 'value'], at(file, path.format(name)))
                    if of:
                        self.assertEqual(row['of'], sum(at(file, step.format(name)) for step in of.split(' + ')))
                    if row['of'] is not None:
                        self.assertEqual(row['value'], round(row['count'] / row['of'], 4))
        # La abstención de la ayuda se guarda como proporción: la cuenta es sobre sus preguntas.
        for key, _, place, part in found:
            if (key, place) in {('help_retrieval', 2), ('help_retrieval', 3)}:
                self.assertEqual({row['of'] for row in part['results']}, {part['cases']})

    def test_every_comparison_is_the_one_of_its_file(self):
        for key, file, place, part in every_part():
            path, pairs = COMPARED.get((key, place), (None, []))
            names = MEASURED[key][place][-1]
            with self.subTest(key=key, place=place):
                self.assertEqual([(row['name'], row['against']) for row in part['comparisons']], pairs)
                for row in part['comparisons']:
                    known = at(file, path.format(names[row['name']], names[row['against']])) if path else None
                    if isinstance(known, dict):
                        known = [known['low'], known['high']]
                    p, interval = (None, known) if isinstance(known, list) else (known, None)
                    self.assertEqual((row['p_value'], row['interval_95']), (p, interval))
                    if known is None:
                        self.assertIs(row['significant'], False)
                    else:
                        self.assertIs(row['significant'], versus('una', 'otra', interval, p)['significant'])

    def test_when_a_difference_is_more_than_chance(self):
        for difference, significant in (
            ({'p': 0.049}, True), ({'p': 0.05}, False), ({'interval': [0.001, 0.2]}, True),
            ({'interval': [-0.2, -0.001]}, True), ({'interval': [0.0, 0.2]}, False), ({'interval': [-0.2, 0.0]}, False),
            ({'interval': [-0.1, 0.1]}, False), ({'significant': False}, False),
        ):
            with self.subTest(**difference):
                self.assertIs(versus('una', 'otra', **difference)['significant'], significant)

    def test_who_answered_and_when(self):
        """El modelo, las instrucciones y la fecha de una respuesta van juntos, como en el fichero"""
        for key, file, place, part in every_part():
            with self.subTest(key=key, place=place):
                for row in part['results']:
                    if row['evidence'] in ('recorded', 'live'):
                        self.assertIn((row['model'], row['prompt_version'], row['measured_on']), runs(file))
                        if row['name'].startswith('gpt-'):
                            self.assertEqual(row['name'], row['model'].split('/')[1])
                        continue
                    self.assertEqual(row['evidence'], 'simulated' if key == 'model_gateway' else 'computed')
                    model = file['vectors_model'] if row['name'] in OF_THE_VECTORS.get(key, ()) else None
                    day = file.get('measured_on') or file.get('rules', {}).get('measured_on')
                    self.assertEqual((row['model'], row['prompt_version'], row['measured_on']), (model, None, day))
                self.assertEqual(part['measured_on'], max(row['measured_on'] or '' for row in part['results']))

    def test_the_shape(self):
        found = evaluations()
        self.assertEqual([each['key'] for each in found], KEYS)
        for each in found:
            with self.subTest(key=each['key']):
                self.assertEqual(
                    list(each), ['key', *PART, 'also_measured', 'written_by', 'human_reviewed', 'source', 'docs'],
                )
                self.assertTrue((BASE / each['docs']).is_file())
        for key, _, place, part in every_part():
            metric, rows = part['metric'], part['results']
            with self.subTest(key=key, place=place):
                self.assertEqual(list(part), PART)
                self.assertEqual(list(metric), ['key', 'min', 'max', 'higher_is_better'])
                for row in rows:
                    self.assertEqual(list(row), [
                        'name', 'value', 'count', 'of', 'baseline', 'in_use', 'model', 'prompt_version', 'evidence',
                        'measured_on',
                    ])
                    self.assertGreaterEqual(row['value'], metric['min'])
                    if metric['max'] is not None:
                        self.assertLessEqual(row['value'], metric['max'])
                # La línea base va primero. De lo que redacta un modelo no la hay: la búsqueda no redacta.
                written = (key, place) in {('help_answers', 0), ('help_answers', 1)}
                self.assertEqual([row['baseline'] for row in rows], [not written] + [False] * (len(rows) - 1))

    def test_what_the_figures_do_not_prove(self):
        """Cuáles son de los casos del ajuste, cuáles corrigió un modelo y cuáles nadie puede repetir igual"""
        found = {}
        for key, _, _, part in every_part():
            metric = part['metric']
            for name in ('held_out', 'graded_by', 'repeated_in_ci'):
                found.setdefault((name, part[name]), []).append(f"{key}/{metric['key']}")
            found.setdefault((metric['higher_is_better'], metric['max']), []).append(metric['key'])
        self.assertEqual(found['held_out', False], [
            'hiring_agent/scenarios_completed', 'hiring_agent/verdicts_right', 'help_answers/answers_right',
            'help_answers/answers_fully_supported', 'help_answers/answered', 'help_answers/silent_without_answer',
            'agent_memory/prompt_tokens', 'agent_memory/facts_kept', 'agent_memory/last_answers_right',
        ])
        self.assertEqual(found['held_out', None], ['model_gateway/answered_by_a_model'])
        self.assertEqual(found['graded_by', 'language_model'], [
            'help_answers/answers_right', 'help_answers/answers_fully_supported',
            'help_review/wrong_sentences_found', 'help_review/good_sentences_accused',
            'help_review/answers_shown_with_an_error', 'help_review/good_answers_shown',
        ])
        self.assertEqual(found['repeated_in_ci', False], [
            'hiring_agent/scenarios_completed', 'hiring_agent/verdicts_right', 'hiring_agent/scenarios_completed',
            'agent_memory/last_answers_right',
        ])
        # Y las que se leen al revés, con tope y sin él.
        self.assertEqual(
            found[False, 1], ['good_sentences_accused', 'answers_shown_with_an_error', 'complaints_read_as_praise'],
        )
        self.assertEqual(found[False, None], ['agreements_made_up', 'prompt_tokens'])

    def test_who_wrote_the_cases(self):
        """Lo que diga el documento de cada evaluación y, de las de un modelo de lenguaje, también la portada"""
        for each in evaluations():
            author, words = WROTE_THEM.get(each['key'], (None, ''))
            with self.subTest(key=each['key']):
                self.assertEqual(each['written_by'], author)
                self.assertIn(words, ' '.join(read(each['docs']).replace('**', '').split()))
                self.assertIs(each['human_reviewed'], False if author == 'language_model' else None)
        self.assertIn('Claude, un modelo de lenguaje, sin que después los revisara una persona', read('README.es.md'))

    def test_the_front_page_gives_the_same_figures(self):
        """Las filas de la portada que también salen aquí, con sus cifras en el mismo orden (core/test_readme.py)"""
        found = {(key, place): part for key, _, place, part in every_part()}

        def row(key, place, name):
            return next(row for row in found[key, place]['results'] if row['name'] == name)

        def cases(key, place=0):
            return found[key, place]['cases']

        def count(*where):
            return row(*where)['count']

        def value(*where):
            return f"{row(*where)['value']:.3f}"

        def percent(*where):
            return round(100 * row(*where)['value'])

        def about(step, *where):
            return step * round(row(*where)['value'] / step)

        model, search, help_center, written = 'gpt-oss-20b', 'worker_search', 'help_retrieval', 'help_answers'
        review, chats, memory = 'help_review', 'chat_agreements', 'agent_memory'
        page = {
            'Search': [value(search, 0, 'hybrid'), cases(search), value(search, 0, 'tfidf')],
            "Tell me what's wrong": [
                count('problem_intake', 0, model), cases('problem_intake'), count('problem_intake', 1, model),
                count('problem_intake', 0, 'rules'), count('problem_intake', 1, 'rules'),
            ],
            'Hiring assistant': [
                count('hiring_agent', 0, model), cases('hiring_agent'), count('hiring_agent', 0, 'rules'),
                count('hiring_agent', 1, model), cases('hiring_agent', 1), count('hiring_agent', 1, 'rules'),
            ],
            'Help with sources': [
                cases(help_center) + cases(help_center, 3), percent(help_center, 0, 'words'),
                count(help_center, 3, 'words'), cases(help_center, 3),
                cases(help_center, 2) - count(help_center, 2, 'words'), cases(help_center, 2),
                cases(written) + cases(written, 3),
                count(written, 0, 'model'), cases(written), count(written, 3, 'model'), cases(written, 3),
            ],
            'A second model that checks the written answers': [
                cases(review) + cases(review, 1), count(review, 0, 'model'), cases(review),
                count(review, 1, 'model'), cases(review, 1),
                count(review, 0, 'common_words'), count(review, 1, 'common_words'),
            ],
            'What did we agree on?': [
                cases(chats), row(chats, 0, 'rules')['of'],
                count(chats, 0, 'rules'), row(chats, 1, 'rules')['value'],
                count(chats, 0, 'model'), row(chats, 1, 'model')['value'],
            ],
            'Model gateway': [
                cases('model_gateway'),
                percent('model_gateway', 0, 'priority'), percent('model_gateway', 0, 'no_fallback'),
            ],
            'Agent memory': [
                cases(memory), about(50, memory, 0, 'app'), about(1000, memory, 0, 'whole_log'),
                count(memory, 1, 'app'), row(memory, 1, 'app')['of'],
            ],
            'Embeddings in the search': [value(search, 0, 'hybrid_trade_vectors'), value(search, 0, 'hybrid')],
            'A trained trade classifier': [
                value('trade_classifier', 0, 'classifier'), cases('trade_classifier'),
                value('trade_classifier', 0, 'rules'),
            ],
            'A trained reader of reviews': [
                value('review_aspects', 0, 'trained_model'), cases('review_aspects'),
                value('review_aspects', 0, 'rules'),
            ],
        }
        measured = recorded()
        self.assertEqual(page, {name: measured[name] for name in page})


class InUseTests(SimpleTestCase):
    """Lo que contesta primero en este servidor, según su configuración."""

    @override_settings(**WITHOUT_KEY)
    def test_without_a_key(self):
        self.assertEqual(in_use(), {
            'worker_search': [['hybrid']],
            'problem_intake': [['rules']] * 3,
            'hiring_agent': [[]] * 3,
            'help_retrieval': [['words']] * 4,
            'help_answers': [[], [], ['search'], ['search']],
            'help_review': [[]] * 4,
            'chat_agreements': [['rules']] * 3,
            'trade_classifier': [['rules']],
            'review_aspects': [[]] * 2,
            'model_gateway': [[]],
            'agent_memory': [[]] * 3,
        })

    @override_settings(**WITH_KEY)
    def test_with_a_key_and_everything_on(self):
        self.assertEqual(in_use(), {
            'worker_search': [['hybrid']],
            'problem_intake': [['gpt-oss-20b']] * 3,
            # Los escenarios de test los contestó con unas instrucciones que ya no son las de hoy.
            'hiring_agent': [['gpt-oss-20b'], ['gpt-oss-20b'], []],
            'help_retrieval': [['words']] * 4,
            'help_answers': [['model']] * 4,
            'help_review': [['model']] * 4,
            'chat_agreements': [['model']] * 3,
            'trade_classifier': [['rules']],
            'review_aspects': [['rules']] * 2,
            'model_gateway': [['priority']],
            'agent_memory': [['app'], ['app'], []],
        })

    def test_what_each_setting_changes(self):
        with override_settings(**WITH_KEY):
            usual = in_use()
        nothing, rules, search = [[]] * 3, [['rules']] * 3, [[], [], ['search'], ['search']]
        for changed, expected in (
            # La pasarela reparte: cualquiera de los dos puede ser el primero.
            ({'LLM_ROUTING': 'round_robin'},
             {'problem_intake': [['gpt-oss-20b', 'gpt-oss-120b']] * 3, 'model_gateway': [['round_robin']]}),
            ({'LLM_FALLBACKS': []}, {'model_gateway': [['no_fallback']]}),
            # Un modelo que no se midió no toma la cifra de otro.
            ({'LLM_MODEL': 'otro/modelo'}, {'problem_intake': nothing, 'hiring_agent': nothing, 'model_gateway': [[]]}),
            # Sin modelo, las reglas del asistente no leen la conversación que se recorta para él.
            ({'LLM_API_KEY': ''},
             {'problem_intake': rules, 'hiring_agent': rules, 'help_answers': search, 'help_review': [[]] * 4,
              'chat_agreements': rules, 'model_gateway': [[]], 'agent_memory': nothing}),
            ({'HIRING_AGENT_DAILY_REQUEST_LIMIT': 0}, {'hiring_agent': rules, 'agent_memory': nothing}),
            ({'HIRING_AGENT_ENABLED': False},
             {'hiring_agent': nothing, 'review_aspects': [[]] * 2, 'agent_memory': nothing}),
            # Sin redacción no hay nada que revisar.
            ({'KNOWLEDGE_ANSWERS': False}, {'help_answers': search, 'help_review': [[]] * 4}),
            ({'KNOWLEDGE_REVIEW': False}, {'help_review': [[], [], ['no_review'], ['no_review']]}),
            ({'CHAT_AGREEMENTS': False}, {'chat_agreements': rules}),
            # Con estas claves la ayuda buscaría también con los vectores de un modelo que no se midió.
            ({'CLOUDFLARE_ACCOUNT_ID': 'x', 'CLOUDFLARE_API_TOKEN': 'x'}, {'help_retrieval': [[]] * 4}),
        ):
            with self.subTest(**changed), override_settings(**{**WITH_KEY, **changed}):
                self.assertEqual(in_use(), {**usual, **expected})

    @override_settings(**WITH_KEY)
    def test_with_other_instructions_nothing_measured_is_in_use(self):
        for version, key in (
            ('INTAKE_PROMPT_VERSION', 'problem_intake'), ('AGENT_PROMPT_VERSION', 'hiring_agent'),
            ('KNOWLEDGE_PROMPT_VERSION', 'help_answers'), ('REVIEW_VERSION', 'help_review'),
        ):
            with self.subTest(version=version), patch.object(ai_evaluations, version, 'otra'):
                self.assertEqual([names for names in in_use()[key] if names], [])

    def test_the_search_is_the_one_that_the_agent_asks_for(self):
        """La del servidor MCP la mira su prueba (mcp_server/tests/test_contract.py). La web pide la misma."""
        toolbox = DatabaseToolbox(client=None)
        toolbox._engine = Mock(**{'get_recommendations.return_value': []})
        toolbox.search('se sale el agua')
        asked = toolbox._engine.get_recommendations.call_args.args[1]
        self.assertEqual(in_use()['worker_search'], [[asked]])


class StoredFilesTests(SimpleTestCase):

    def setUp(self):
        self.sources = {each['key']: each['source'] for each in evaluations()}
        stored.cache_clear()
        self.addCleanup(stored.cache_clear)

    def test_each_file_is_read_once(self):
        for _ in range(3):
            self.assertEqual(len(evaluations()), len(KEYS))
        self.assertEqual(stored.cache_info().misses, len(KEYS))

    def test_without_a_file_the_others_stay(self):
        """
        Ausente, a medias o con otra forma: un aviso, y todas menos esa. Vuelve en cuanto el fichero está
        bien, sin reiniciar, porque lo que falla no se guarda en memoria.
        """
        with TemporaryDirectory() as folder, override_settings(BASE_DIR=Path(folder)):
            for source in self.sources.values():
                (Path(folder) / source).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(BASE / source, Path(folder) / source)
            for key, source in self.sources.items():
                file = Path(folder) / source
                good = file.read_bytes()
                for wrong in (None, good[:40], b'{}', b'[]'):
                    with self.subTest(key=key, wrong=wrong):
                        if wrong is None:
                            file.unlink()
                        else:
                            file.write_bytes(wrong)
                        stored.cache_clear()
                        with self.assertLogs('core.ai_evaluations', 'WARNING') as logs:
                            left = [each['key'] for each in evaluations()]
                        file.write_bytes(good)
                        self.assertEqual(left, [name for name in KEYS if name != key])
                        self.assertEqual(
                            [record.getMessage() for record in logs.records], [f'AI evaluations: {key} is left out'],
                        )
                        if wrong in (None, good[:40]):  # lo que sí era un JSON queda leído
                            self.assertEqual([each['key'] for each in evaluations()], KEYS)

    def test_the_files_are_in_the_production_image(self):
        """
        Render construye una imagen sin lo que dice .dockerignore. La CI la arranca, pero no pide esta
        ruta. Aquí un «*» vale también dentro de las carpetas, así que es más estricto que Docker.
        """
        lines = [line.strip() for line in read('.dockerignore').splitlines()]
        patterns = [line.rstrip('/') for line in lines if line and not line.startswith('#')]

        def left_out(path):
            found, inside = False, [path, *map(str, PurePosixPath(path).parents)]
            for pattern in patterns:
                if any(fnmatchcase(part, pattern.lstrip('!')) for part in inside):
                    found = not pattern.startswith('!')
            return found

        self.assertTrue(left_out('docs/HIRING_AGENT.md'))
        self.assertEqual([source for source in self.sources.values() if left_out(source)], [])

    def test_starting_reads_nothing_and_answering_loads_nothing_heavy(self):
        """En otro proceso, porque este ya cargó el motor de recomendación (users/tests/test_boot_tasks.py)"""
        script = '''
import sys
import django
django.setup()
from core import views
from core.ai_evaluations import evaluations, stored
print('LEIDOS=%d' % stored.cache_info().misses)
print('EVALUACIONES=%d' % len(evaluations()))
print('PESADOS=' + ' '.join(name for name in ('sklearn', 'scipy', 'joblib') if name in sys.modules))
'''
        result = subprocess.run([sys.executable, '-c', script], cwd=BASE, capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines()[-3:], ['LEIDOS=0', f'EVALUACIONES={len(KEYS)}', 'PESADOS='])


class GuideTests(SimpleTestCase):
    """docs/FRONTEND_API_SPEC.md, sección 5.8."""

    def setUp(self):
        self.maxDiff = None
        self.section = GUIDE.read_text(encoding='utf-8').split('\n### 5.8 ')[1].split('\n---\n')[0]

    @override_settings(**WITH_KEY)
    def test_the_example_is_the_real_answer(self):
        example = re.search(r'(?s)```json\n(.+?)```', self.section)[1]
        # «[{...}, {...}]» en la guía: las otras medidas, sin escribirlas.
        [shown] = json.loads(example.replace('[{...}, {...}]', '2'))['evaluations']
        [real] = [each for each in evaluations() if each['key'] == shown['key']]
        self.assertEqual(shown, {**real, 'also_measured': len(real['also_measured'])})

    def test_the_table_has_every_key(self):
        rows = [line.strip('|').split(' | ') for line in self.section.splitlines() if line.startswith('| `')]
        told = [[re.findall(r'`([\w-]+)`', cell) for cell in row] for row in rows[1:]]  # sin la cabecera
        self.assertEqual([key for [key], _, _ in told], KEYS)
        for each, (_, metrics, names) in zip(evaluations(), told):
            found = parts(each)
            with self.subTest(key=each['key']):
                self.assertEqual(metrics[0], each['metric']['key'])
                self.assertEqual(
                    set(metrics), {word for part in found for word in (part['metric']['key'], part['unit'])},
                )
                self.assertEqual(set(names), {row['name'] for part in found for row in part['results']})

    def test_every_field_is_explained(self):
        words = set()
        for each in evaluations():
            words |= {*each, each['written_by']}
            for part in parts(each):
                words |= {*part['metric'], part['graded_by']}
                words |= {word for row in part['results'] for word in (*row, row['evidence'])}
                words |= {word for row in part['comparisons'] for word in row}
        for word in words - {None}:
            with self.subTest(word=word):
                self.assertRegex(self.section, rf'`{word}\b')
