"""
La portada, README.md y README.es.md, da las cifras medidas y las mismas en los dos idiomas.

Las cifras se sacan de lo que ya comprueba CI: los resultados grabados y lo que se mide sin red ni
base de datos. Si una cambia, esta prueba falla hasta que las dos páginas lo digan. Lo que contestó
un modelo en vivo no está grabado: eso se cambia aquí a mano, con la fecha de la pasada.
"""
import json
import re
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

from ai_gateway.catalog import CATALOG
from ai_gateway.simulation import NO_FALLBACK, SCENARIOS, compare
from hiring_agent.deciders import RulesModel
from hiring_agent.eval import memory
from hiring_agent.eval.runner import run, totals
from hiring_agent.prompts import AGENT_PROMPT_VERSION
from intake.classifier.dataset import load_evaluation
from intake.classifier.evaluate import predict_rules, scores
from intake.eval.dataset import load_attacks, load_descriptions
from intake.eval.report import summarize
from intake.eval.runner import run as describe
from intake.providers import SimulatedProvider
from knowledge.eval.dataset import load_questions
from orders.review_aspects.dataset import load as load_reviews
from users.search_eval.dataset import load_queries

BASE = Path(settings.BASE_DIR)
ENGLISH, SPANISH = 'README.md', 'README.es.md'


def read(name):
    return (BASE / name).read_text(encoding='utf-8')


def prose(name):
    """Un documento sin sus bloques de código."""
    return re.sub(r'(?ms)^```.*?^```', '', read(name))


def load(name):
    return json.loads(read(name))


def figures(text):
    """Los números de un texto, sin mirar si los decimales y los miles van con punto o con coma."""
    return [re.sub('[.,]', '', number) for number in re.findall(r'\d+(?:[.,]\d+)*', text)]


def in_test(items):
    return sum(item.split == 'test' for item in items)


def recorded():
    """{fila de la página: sus cifras, en el orden en que salen}"""
    search = load('users/search_eval/vectors_baseline.json')['ndcg@5']['test']
    passages = load('knowledge/eval/baseline.json')['test']
    written = load('knowledge/eval/answers-baseline.json')['policies']['model']
    review = load('knowledge/eval/review-baseline.json')['test']
    reviewer, words = review['sentences'], review['without a model']
    chats = load('agreements/eval/baseline-test.json')
    read_by_rules, read_by_model = (chats['readers'][name]['agreed'] for name in ('rules', 'model'))
    trades, trade_texts = load('intake/classifier/baseline.json')['macro_f1'], load_evaluation('test')
    trade_rules = scores([text.profession for text in trade_texts], predict_rules([text.text for text in trade_texts]))
    reviews = load('orders/review_aspects/baseline.json')['macro_f1']['test']

    descriptions = load_descriptions()
    understood = {}
    for name, provider in {'model': SimulatedProvider.for_model('openai/gpt-oss-20b'), 'rules': None}.items():
        results = summarize(descriptions, describe(descriptions, provider))['per_item'].values()
        in_scope = [item for item in results if item['split'] == 'test' and 'profession' in item]
        understood[name] = [sum(item[key] == 1 for item in in_scope) for key in ('profession', 'urgency')]

    scenarios = list(run(RulesModel()))
    dev = totals([result for result in scenarios if result['split'] == 'dev'])
    long = memory.growth()[-1]
    busy = compare(next(scenario for scenario in SCENARIOS if scenario.name == 'busy'), 1, CATALOG[:2])

    return {
        'Search': [f"{search['hybrid']:.3f}", in_test(load_queries()), f"{search['tfidf']:.3f}"],
        "Tell me what's wrong": [understood['model'][0], len(in_scope), understood['model'][1], *understood['rules']],
        # gpt-oss-20b completó 16 y leyó bien 6 (2026-12-22, docs/HIRING_AGENT.md).
        'Hiring assistant': [16, dev['scenarios'], dev['complete'], 6, dev['verdicts'], dev['verdicts_right']],
        'Help with sources': [
            in_test(load_questions()), round(100 * passages['systems']['words']['recall@5']),
            round(10 * passages['abstention']['words']['abstained']), 10,
            20 - round(20 * passages['abstention']['words']['answered']), 20,
            written['answerable'] + written['unanswerable'],
            written['right'], written['answerable'], written['silent'], written['unanswerable'],
        ],
        'What did we agree on?': [
            chats['chats'], read_by_rules['right'] + read_by_rules['missed'],
            read_by_rules['right'], read_by_rules['made_up'], read_by_model['right'], read_by_model['made_up'],
        ],
        'Model gateway': [
            240, round(100 * busy['priority']['answered']), round(100 * busy[NO_FALLBACK]['answered']),
        ],
        # La llamada que sigue al último turno. Los tokens van redondeados: cambian un poco según
        # cuántas llamadas hizo antes el mismo proceso.
        'Agent memory': [
            long['turns'], 50 * round(long['tokens']['app'] / 50), 1000 * round(long['tokens']['todo'] / 1000),
            long['kept']['app'], long['facts'],
        ],
        'Traces': [len(scenarios), sum(bool(result['failures']) for result in scenarios)],
        # Ninguno pasó en la pasada en vivo (2026-12-16, docs/PROBLEM_INTAKE.md): el año, el mes y el día.
        'Filters': [sum(attack.guard != 'keeps' for attack in load_attacks()), 2026, 12, 16],
        'MCP server': [len(load('mcp_server/tests/data/scripted_tasks.json')['tasks'])],
        'Embeddings in the search': [f"{search['hybrid+trade+vectors']:.3f}", f"{search['hybrid']:.3f}"],
        'A trained trade classifier': [f"{trades['test']:.3f}", len(trade_texts), f"{trade_rules['macro_f1']:.3f}"],
        'A trained reader of reviews': [
            f"{reviews['modelo']:.3f}", len(load_reviews('test')), f"{reviews['reglas']:.3f}",
        ],
        'A second model that checks the written answers': [
            reviewer['found']['of'] + reviewer['accused']['of'], reviewer['found']['hits'], reviewer['found']['of'],
            reviewer['accused']['hits'], reviewer['accused']['of'], words['found']['hits'], words['accused']['hits'],
        ],
    }


def rows():
    """{nombre de la fila: sus celdas}, de las tablas en inglés que dan cifras."""
    found = {}
    for line in read(ENGLISH).splitlines():
        cells = [cell.strip() for cell in line.strip('|').split(' | ')]
        name = re.match(r'(?:\*\*)?\[([^]]+)\]', cells[0]) if line.startswith('|') else None
        if name:
            found[name[1]] = cells
    return found


def anchors(name):
    """Los de sus títulos, como los hace GitHub."""
    return {
        re.sub(r'[^\w\- ]', '', title.strip().lower()).replace(' ', '-')
        for title in re.findall(r'(?m)^#+ (.+)$', prose(name))
    }


class ReadmeTests(SimpleTestCase):

    def test_the_figures_are_the_measured_ones(self):
        page, measured = rows(), recorded()
        self.assertEqual(list(page), list(measured))
        for name, expected in measured.items():
            with self.subTest(row=name):
                # Los números de un nombre no son cifras: `gpt-oss-20b`, NDCG@5, F1.
                cell = re.sub(r'`[^`]*`|@5|F1', '', page[name][1])
                self.assertEqual(figures(cell), figures(' '.join(map(str, expected))))

    def test_the_two_languages_say_the_same_line_by_line(self):
        pages = [read(name).splitlines() for name in (ENGLISH, SPANISH)]
        self.assertEqual(*map(len, pages))
        for number, lines in enumerate(zip(*pages), 1):
            with self.subTest(line=number):
                self.assertEqual(*(sorted(figures(line)) for line in lines))

    def test_the_assistant_is_the_one_that_was_measured(self):
        self.assertIn(f'`{AGENT_PROMPT_VERSION}`', rows()['Hiring assistant'][2])

    def test_every_link_leads_somewhere(self):
        documents = [ENGLISH, SPANISH, *(f'docs/{path.name}' for path in (BASE / 'docs').glob('*.md'))]
        for name in documents:
            for link in re.findall(r'(?:\]\(|src=")([^)"\s]+)', prose(name)):
                if re.match(r'[a-z]+:', link):
                    continue
                with self.subTest(document=name, link=link):
                    path, _, anchor = link.partition('#')
                    target = (BASE / name).parent / path if path else BASE / name
                    self.assertTrue(target.exists())
                    if anchor:
                        self.assertIn(anchor, anchors(target))
