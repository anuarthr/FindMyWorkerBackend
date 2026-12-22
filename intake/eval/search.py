"""
The whole path of «Cuéntame qué pasa»: a description goes through interpret()
and its request goes to the search the way the frontend sends it
(FindMyWorkerFrontend, src/components/recommendations/ProblemIntake.jsx):
search_query as the query and the trade as a filter, unless it is OTHER, which
searches every trade. Out of scope there is no search button.

It is measured with the workers and the relevance rule of the search
evaluation (users/search_eval), on three paths:

text   the description itself, typed in the search bar, without a filter
rules  the request of the keyword rules (intake/rules.py)
model  the request of a real model, replayed from its recorded answers

It writes workers to the database, so it runs from a Django test:
intake/tests/test_search_path.py.
"""
import json
from pathlib import Path

from intake.service import interpret
from users.search_eval.dataset import EvalQuery
from users.search_eval.report import METRICS

from .dataset import load_descriptions

EVAL_DIR = Path(__file__).resolve().parent
LABELS_FILE = EVAL_DIR / 'data' / 'search_labels.json'
BASELINE_FILE = EVAL_DIR / 'search_baseline.json'

PATHS = {
    'text': 'el texto tal cual',
    'rules': 'las reglas',
    'model': 'el modelo, grabado',
}
# The frontend asks for hybrid. Until its PR 34 it asked for tfidf without the client's
# location.
STRATEGIES = ('tfidf', 'hybrid')


def _labels(path=LABELS_FILE):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def load_queries(path=LABELS_FILE):
    """
    The labelled descriptions as queries of the search evaluation, with the
    text and the split of the description.
    """
    descriptions = {item.id: item for item in load_descriptions()}
    return [
        EvalQuery(
            id=label['id'],
            split=descriptions[label['id']].split,
            text=descriptions[label['id']].text,
            trade=label['trade'],
            skills=frozenset(label['skills']),
            also=frozenset(label.get('also', [])),
        )
        for label in _labels(path)['labels']
    ]


def without_workers(path=LABELS_FILE):
    """{description id: why}: in scope, but no worker of the set solves it."""
    return {item['id']: item['why'] for item in _labels(path)['no_workers']}


def search_for(request):
    """(query, filters) that the frontend sends for a request, or None if it offers no search."""
    if not request['in_scope']:
        return None
    filters = {} if request['profession'] == 'OTHER' else {'profession': request['profession']}
    return request['search_query'], filters


def build_searches(queries, path, provider=None):
    """
    ({query id: (text, filters)}, {query id: who answered}) for one path. A
    description that comes out of scope gets (None, {}): no search.
    """
    if path == 'text':
        return {query.id: (query.text, {}) for query in queries}, {}
    searches, sources = {}, {}
    for query in queries:
        result = interpret(query.text, provider=provider if path == 'model' else None,
                           use_cache=False, use_budget=False)
        searches[query.id] = search_for(result.request) or (None, {})
        sources[query.id] = result.source
    return searches, sources


def markdown_table(reports, split='all'):
    """One row per path and strategy; reports is {(path, strategy): users.search_eval.report.summarize(...)}."""
    lines = [
        '| Camino | Estrategia | ' + ' | '.join(METRICS.values()) + ' |',
        '|' + '---|' * (len(METRICS) + 2),
    ]
    for (path, strategy), report in reports.items():
        scores = report['summary'][split]
        cells = [
            f'{scores[metric]:.0%}' if metric == 'zero_results' else f'{scores[metric]:.3f}'
            for metric in METRICS
        ]
        lines.append(f'| {PATHS[path]} | {strategy} | ' + ' | '.join(cells) + ' |')
    return '\n'.join(lines)


def write_report(path, reports, searches, top_n):
    """Markdown tables at path and, next to it as JSON, what each path searched and what came back."""
    any_report = next(iter(reports.values()))
    sections = [
        '# Cuéntame qué pasa, de punta a punta',
        '',
        f'Cada búsqueda pide top_n={top_n}. Detalle por descripción: {path.with_suffix(".json").name}.',
    ]
    for split, title in (('all', 'Todas'), ('dev', 'dev'), ('test', 'test')):
        count = any_report['summary'][split]['queries']
        sections += ['', f'## {title} ({count} descripciones)', '', markdown_table(reports, split)]
    path.write_text('\n'.join(sections) + '\n', encoding='utf-8')
    detail = {
        'top_n': top_n,
        'searches': {name: {i: list(search) for i, search in by_id.items()} for name, by_id in searches.items()},
        'reports': {f'{name}/{strategy}': report for (name, strategy), report in reports.items()},
    }
    path.with_suffix('.json').write_text(json.dumps(detail, ensure_ascii=False, indent=1), encoding='utf-8')
