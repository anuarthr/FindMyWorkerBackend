"""
What was measured of each AI feature, for the admin panel «Evaluaciones».

The other panels are made of usage records, and a day without traffic leaves them empty. This one
shows the evaluations that the repository keeps: small JSON files that CI works out again or, when
a real model answered once and its answers were not kept, compares with the document that tells
them. A request measures nothing: each file is read once per process, and neither the database nor
the network is touched.

Only figures and keys go out. The web has the words, in its two languages, and
docs/FRONTEND_API_SPEC.md (5.8) says what each field means.

Which result is in use is in no file, because it depends on the settings of the server: every
request asks the same functions that the feature goes through.
"""
import json
import logging
from functools import lru_cache
from pathlib import Path

from django.conf import settings

from agreements import answers as agreements
from ai_gateway.routes import get_route
from hiring_agent.gateway import agent_model
from hiring_agent.prompts import AGENT_PROMPT_VERSION
from intake.prompts import PROMPT_VERSION as INTAKE_PROMPT_VERSION
from intake.providers import get_provider
from knowledge import answers as knowledge
from knowledge.embeddings import get_embedder
from knowledge.review import REVIEW_VERSION
from knowledge.writing import PROMPT_VERSION as KNOWLEDGE_PROMPT_VERSION

from .metrics import ratio

logger = logging.getLogger(__name__)

# How a figure was obtained.
COMPUTED = 'computed'  # by the code, and CI works it out again
RECORDED = 'recorded'  # a model answered once: its answers are kept and CI grades them again
LIVE = 'live'  # a model answered once and only the count was kept: CI cannot repeat it
SIMULATED = 'simulated'  # by the code, over invented traffic

# Who wrote the cases, when the repository says it, and who said which answers are right.
LANGUAGE_MODEL = 'language_model'
RULE_AUTHOR = 'rule_author'  # whoever designed what is being measured
CODE = 'code'

# Every metric goes from 0 to 1 and more is better, except these.
LESS_IS_BETTER = frozenset({
    'agreements_made_up', 'answers_shown_with_an_error', 'complaints_read_as_praise', 'good_sentences_accused',
    'prompt_tokens',
})
COUNTS = frozenset({'agreements_made_up', 'prompt_tokens'})  # without a highest value


def evaluations():
    """One entry per feature. The one whose file cannot be read is left out, and the log says why."""
    found = []
    for key, build in EVALUATIONS.items():
        try:
            found.append({'key': key, **build()})
        except Exception:  # noqa: BLE001 - whatever is wrong with one file, the others are worth showing
            logger.warning('AI evaluations: %s is left out', key, exc_info=True)
    return found


@lru_cache(maxsize=None)
def stored(path):
    """A file with results, read once per process. One that fails is not remembered: the next request tries again."""
    return json.loads((Path(settings.BASE_DIR) / path).read_text(encoding='utf-8'))


# --- The shape of the answer -------------------------------------------------------------------

def evaluation(source, docs, *measurements, written_by=None):
    """The first measurement is the one that sums the feature up. The others go behind it."""
    main, *others = measurements
    return {
        **main,
        'also_measured': others,
        'written_by': written_by,
        # No person has reviewed the cases of a language model. Of the others the repository says nothing.
        'human_reviewed': False if written_by == LANGUAGE_MODEL else None,
        'source': source,
        'docs': docs,
    }


def measurement(metric, cases, unit, results, in_use=(), comparisons=(), held_out=True, graded_by=CODE):
    """What was compared with one metric over the same cases. in_use: the names of what answers on this server."""
    return {
        'metric': {
            'key': metric, 'min': 0, 'max': None if metric in COUNTS else 1,
            'higher_is_better': metric not in LESS_IS_BETTER,
        },
        'cases': cases,
        'unit': unit,
        'held_out': held_out,
        'graded_by': graded_by,
        'measured_on': max((result['measured_on'] for result in results if result['measured_on']), default=None),
        'repeated_in_ci': all(result['evidence'] != LIVE for result in results),
        'results': [{**result, 'in_use': result['name'] in in_use} for result in results],
        'comparisons': list(comparisons),
    }


def scored(name, value, measured_on=None, *, baseline=False, model=None, prompt_version=None, evidence=COMPUTED):
    return {
        'name': name, 'value': value, 'count': None, 'of': None, 'baseline': baseline, 'in_use': False,
        'model': model, 'prompt_version': prompt_version, 'evidence': evidence, 'measured_on': measured_on,
    }


def counted(name, count, of, measured_on=None, **known):
    """A share with the two numbers it comes from: over so few cases, «7 of 8» says more than 0.875."""
    return {**scored(name, ratio(count, of), measured_on, **known), 'count': count, 'of': of}


def answers_of(run, evidence=RECORDED):
    """The model that answered in a run, with which instructions, when, and what was kept of it."""
    return {**{name: run[name] for name in ('model', 'prompt_version', 'measured_on')}, 'evidence': evidence}


def versus(name, against, interval=None, p=None, significant=None):
    """
    Whether a difference is more than chance, at 5 %: by McNemar's p, by a 95 % interval that
    leaves 0 out or, without either of them, by what the document says.
    """
    if significant is None:
        significant = p < 0.05 if p is not None else not interval[0] <= 0 <= interval[1]
    return {'name': name, 'against': against, 'interval_95': interval, 'p_value': p, 'significant': significant}


def edges(change):
    return [change['low'], change['high']]


# --- What answers on this server ---------------------------------------------------------------

def short(model):
    return model.split('/')[-1]


def asked_first(route):
    """The models that can be the first to answer: only one, unless the gateway takes turns."""
    models = [deployment.model for deployment in route.deployments]
    return models[:1] if route.strategy == 'priority' else models


def measured_in_use(runs, route, prompt_version):
    """
    The measured models that answer first. If the server asks another one, or with other
    instructions, none of them: what was measured is not what is in use.
    """
    models = asked_first(route)
    return {
        short(run['model']) for run in runs if run['model'] in models and run['prompt_version'] == prompt_version
    }


def intake_route():
    """None without the gateway: a person gets the rules, as the simulated model only knows the evaluation texts."""
    provider, _ = get_provider()
    return getattr(provider, 'route', None)


def agent_route():
    """None without a model: then the rules answer, if the agent is on at all."""
    model, _ = agent_model()
    return model.route if model else None


# --- The evaluations ---------------------------------------------------------------------------

def worker_search():
    source = 'users/search_eval/vectors_baseline.json'
    file = stored(source)
    # «hybrid+trade» is left out: a control of the evaluation, that today gives the same lists as hybrid.
    names = {
        'tfidf': 'tfidf', 'hybrid': 'hybrid', 'vectors': 'vectors', 'tfidf+vectors': 'tfidf_vectors',
        'hybrid+vectors': 'hybrid_vectors', 'hybrid+trade+vectors': 'hybrid_trade_vectors',
    }
    return evaluation(
        source, 'users/search_eval/README.md',
        measurement(
            'ndcg_at_5', file['queries']['test'], 'queries',
            [
                scored(
                    name, file['ndcg@5']['test'][system], file['measured_on'], baseline=system == 'tfidf',
                    model=file['vectors_model'] if 'vectors' in system else None,
                )
                for system, name in names.items()
            ],
            # What the web, the agent (hiring_agent/toolbox.py) and the MCP server ask for.
            in_use={'hybrid'},
            comparisons=[
                versus(*(names[system] for system in pair.split(' - ')), interval=edges(change))
                for pair, change in file['test_differences'].items()
            ],
        ),
        written_by=RULE_AUTHOR,
    )


def problem_intake():
    source = 'intake/eval/baseline.json'
    file = stored(source)
    rules, runs, route = file['rules'], [file['recorded'], *file['fallbacks']], intake_route()

    def right(metric, label, cases):
        return measurement(
            metric, cases, 'descriptions',
            [
                counted('rules', rules['test_right'][label], cases, rules['measured_on'], baseline=True),
                *(counted(short(run['model']), run['test_right'][label], cases, **answers_of(run)) for run in runs),
            ],
            in_use=measured_in_use(runs, route, INTAKE_PROMPT_VERSION) if route else {'rules'},
            comparisons=[versus(short(run['model']), 'rules', p=run['test_p_against_rules'][label]) for run in runs],
        )

    return evaluation(
        source, 'docs/PROBLEM_INTAKE.md',
        right('trade_accuracy', 'profession', file['test']['in_scope']),
        right('urgency_accuracy', 'urgency', file['test']['in_scope']),
        right('scope_accuracy', 'in_scope', file['test']['descriptions']),
    )


def hiring_agent():
    source = 'hiring_agent/eval/live_runs.json'
    file, route = stored(source), agent_route()

    def compared(split, metric, unit, label):
        """The rules, as they do today, and the only run of the model."""
        rules, run = file['rules'], file['runs'][split]
        name, cases = short(run['model']), run[unit]
        in_use = measured_in_use([run], route, AGENT_PROMPT_VERSION) if route else {'rules'}
        return measurement(
            metric, cases, unit,
            [
                counted('rules', rules[split][label], cases, rules['measured_on'], baseline=True),
                counted(name, run[label], cases, **answers_of(run, LIVE)),
            ],
            in_use=in_use if settings.HIRING_AGENT_ENABLED else (),
            comparisons=[versus(name, 'rules', p=run['p_against_rules'][label])],
            held_out=split == 'test',
        )

    return evaluation(
        source, 'docs/HIRING_AGENT.md',
        compared('dev', 'scenarios_completed', 'scenarios', 'complete'),
        compared('dev', 'verdicts_right', 'verdicts', 'verdicts_right'),
        # Of the scenarios nobody tuned with there is only a run with older instructions.
        compared('test', 'scenarios_completed', 'scenarios', 'complete'),
        written_by=LANGUAGE_MODEL,
    )


def help_retrieval():
    source = 'knowledge/eval/baseline.json'
    file = stored(source)
    test, cases = file['test'], file['questions']
    # With a provider of vectors the two lists are joined, but its model is not the one that was measured.
    in_use = () if get_embedder() else {'words'}

    def by(system):
        return {
            'measured_on': file['measured_on'], 'baseline': system == 'words',
            'model': None if system == 'words' else file['vectors_model'],
        }

    def order(metric, label, comparisons=()):
        """How good the first passages are, over the questions that have an answer."""
        return measurement(
            metric, cases['answerable'], 'questions',
            [scored(system, values[label], **by(system)) for system, values in test['systems'].items()],
            in_use=in_use, comparisons=comparisons,
        )

    def silence(metric, label, kind):
        """Whose best score decides whether there is an answer: it answers when it must, and only then."""
        return measurement(
            metric, cases[kind], 'questions',
            [
                counted(signal, round(values[label] * cases[kind]), cases[kind], **by(signal))
                for signal, values in test['abstention'].items()
            ],
            in_use=in_use,
        )

    return evaluation(
        source, 'docs/KNOWLEDGE_RAG.md',
        order('recall_at_5', 'recall@5'),
        order('ndcg_at_5', 'ndcg@5', [
            versus(*pair.split(' - '), interval=edges(change)) for pair, change in test['differences'].items()
        ]),
        silence('answered', 'answered', 'answerable'),
        silence('silent_without_answer', 'abstained', 'unanswerable'),
        written_by=LANGUAGE_MODEL,
    )


def help_answers():
    source = 'knowledge/eval/answers-baseline.json'
    file = stored(source)
    # The search alone only shows passages. The model is asked when it says that there is an answer, or always.
    names = {'search': 'search', 'search, then model': 'search_then_model', 'model': 'model'}
    in_use = {'search'}
    if knowledge.available():
        asked = file['model'] in asked_first(get_route('knowledge'))
        in_use = {'model'} if asked and file['prompt_version'] == KNOWLEDGE_PROMPT_VERSION else ()
    run = answers_of({**file, 'measured_on': file['asked_on']})

    def decided(metric, label, kind, graded_by=CODE):
        return measurement(
            metric, file['policies']['model'][kind], 'questions',
            [
                counted(names[policy], found[label], found[kind], **({'baseline': True} if policy == 'search' else run))
                for policy, found in file['policies'].items() if label in found
            ],
            # The instructions were written looking at these questions.
            in_use=in_use, held_out=False, graded_by=graded_by,
        )

    return evaluation(
        source, 'docs/KNOWLEDGE_RAG.md',
        # Another language model read the answers and said which ones are right (read_by in the file).
        decided('answers_right', 'right', 'answerable', LANGUAGE_MODEL),
        decided('answers_fully_supported', 'all_supported', 'answerable', LANGUAGE_MODEL),
        decided('answered', 'answered', 'answerable'),
        decided('silent_without_answer', 'silent', 'unanswerable'),
        written_by=LANGUAGE_MODEL,
    )


def help_review():
    source = 'knowledge/eval/review-baseline.json'
    # The sentences that nobody had looked at when the reviewer was chosen. The others are in the document.
    file = stored(source)['test']
    run = answers_of({**file, 'prompt_version': file['review_version'], 'measured_on': file['asked_on']})
    in_use = ()
    if knowledge.available() and not settings.KNOWLEDGE_REVIEW:
        in_use = {'no_review'}
    elif knowledge.available():
        asked = file['model'] in asked_first(get_route('knowledge_review'))
        in_use = {'model'} if asked and file['review_version'] == REVIEW_VERSION else ()

    def told_apart(metric, label):
        """Sentence by sentence. Without a model, what counts is how many of its words are in what it cites."""
        without, reviewer = file['without a model'][label], file['sentences'][label]
        return measurement(
            metric, reviewer['of'], 'sentences',
            [
                counted('common_words', without['hits'], without['of'], baseline=True),
                counted('model', reviewer['hits'], reviewer['of'], **run),
            ],
            in_use=in_use, graded_by=LANGUAGE_MODEL,
            comparisons=[versus('model', 'common_words', p=file['against no model'][label]['p'])],
        )

    def shown(metric, kind, among):
        """What reaches the person: one sentence that is not a yes stops the whole answer."""
        found = {'no_review': file['answers']['nothing'], 'model': file['answers']['partly or no']}
        return measurement(
            metric, among(found['no_review']), 'answers',
            [
                counted(name, seen['shown'][kind], among(seen), **({'baseline': True} if name == 'no_review' else run))
                for name, seen in found.items()
            ],
            in_use=in_use, graded_by=LANGUAGE_MODEL,
        )

    return evaluation(
        source, 'docs/KNOWLEDGE_RAG.md',
        told_apart('wrong_sentences_found', 'found'),
        told_apart('good_sentences_accused', 'accused'),
        shown('answers_shown_with_an_error', 'bad', lambda seen: seen['shown']['bad'] + seen['shown']['good']),
        shown('good_answers_shown', 'good', lambda seen: seen['shown']['good'] + seen['stopped']['good']),
        written_by=LANGUAGE_MODEL,
    )


def chat_agreements():
    source = 'agreements/eval/baseline-test.json'
    file = stored(source)
    names = {
        'rules': 'rules', 'model': 'model',
        'model without the rules': 'model_without_rules', 'model without the checks': 'model_without_checks',
    }
    in_use = {'rules'}
    if agreements.available():
        in_use = {'model'} if file['model'] in asked_first(get_route('agreements')) else ()
    # The answers count for the instructions of today, or CI fails, so the file does not say which they were.
    run = answers_of({**file, 'prompt_version': None, 'measured_on': file['asked_on']})

    def read(metric, result, versus_rules=None):
        changes = file['model_against_rules'].get(versus_rules)
        return measurement(
            metric, file['chats'], 'chats',
            [
                result(name, file['readers'][reader], **({'baseline': True} if reader == 'rules' else run))
                for reader, name in names.items()
            ],
            in_use=in_use, comparisons=[versus('model', 'rules', p=changes['p'])] if changes else (),
        )

    def right(name, reader, **known):
        agreed = reader['agreed']
        return counted(name, agreed['right'], agreed['right'] + agreed['missed'], **known)

    return evaluation(
        source, 'docs/CHAT_AGREEMENTS.md',
        read('agreements_right', right, 'agreed'),
        read('agreements_made_up', lambda name, reader, **known: scored(name, reader['agreed']['made_up'], **known)),
        read(
            'chats_without_errors',
            lambda name, reader, **known: counted(name, reader['chats_all_right'], reader['chats'], **known),
            'chats_all_right',
        ),
        written_by=LANGUAGE_MODEL,
    )


def trade_classifier():
    source = 'intake/classifier/baseline.json'
    file = stored(source)
    return evaluation(
        source, 'intake/classifier/README.md',
        measurement(
            'macro_f1', file['texts']['test'], 'texts',
            [
                scored('rules', file['rules_macro_f1']['test'], file['measured_on'], baseline=True),
                scored('classifier', file['macro_f1']['test'], file['measured_on']),
            ],
            # The search, and «Cuéntame qué pasa» without a model, go by the word lists. Nothing loads the classifier.
            in_use={'rules'},
            comparisons=[versus('classifier', 'rules', interval=file['classifier_minus_rules']['test'])],
        ),
    )


def review_aspects():
    source = 'orders/review_aspects/baseline.json'
    file = stored(source)
    names = {'reglas': 'rules', 'modelo': 'trained_model', 'juntos': 'both'}
    complaints = file['complaints']['test']

    def read(metric, cases, unit, result):
        return measurement(
            metric, cases, unit,
            [
                result(name, file[metric]['test'][method], measured_on=file['measured_on'], baseline=name == 'rules')
                for method, name in names.items()
            ],
            # Only the agent reads the reviews this way, and with the word lists.
            in_use={'rules'} if settings.HIRING_AGENT_ENABLED else (),
            comparisons=[
                versus(names[method], 'rules', interval=interval)
                for method, interval in file['minus_rules'][metric]['test'].items()
            ],
        )

    return evaluation(
        source, 'orders/review_aspects/README.md',
        read('macro_f1', file['reviews']['test'], 'reviews', scored),
        read(
            'complaints_read_as_praise', complaints, 'complaints',
            lambda name, count, **known: counted(name, count, complaints, **known),
        ),
        written_by=LANGUAGE_MODEL,
    )


def model_gateway():
    source = 'ai_gateway/simulation_baseline.json'
    file = stored(source)
    route = intake_route()
    models = [deployment.model for deployment in route.deployments] if route else []
    # The day was simulated with these two models and, for no_fallback, with the first one alone.
    in_use = ()
    if models == file['models']:
        in_use = {route.strategy}
    elif models == file['models'][:1]:
        in_use = {'no_fallback'}
    return evaluation(
        source, 'docs/AI_GATEWAY.md',
        measurement(
            'answered_by_a_model', file['requests'], 'requests',
            [
                scored(policy, share, file['measured_on'], baseline=policy == 'no_fallback', evidence=SIMULATED)
                for policy, share in file['answered'].items()
            ],
            in_use=in_use, held_out=None,
        ),
    )


def agent_memory():
    source = 'hiring_agent/eval/memory_baseline.json'
    file = stored(source)
    names = {
        'todo': 'whole_log', 'sin_resultados': 'without_results', 'app': 'app', 'notas': 'notes',
        'ventana': 'last_two_turns',
    }
    last = file['last_answer']
    # Without a model nobody is sent the conversation: the rules read what the person said (gateway.ModelThenRules).
    in_use = {'app'} if settings.HIRING_AGENT_ENABLED and agent_route() else ()

    def next_call(metric, label, result):
        return measurement(
            metric, file['turns'], 'turns',
            [
                result(names[name], value, measured_on=file['measured_on'], baseline=name == 'todo')
                for name, value in file[label].items()
            ],
            in_use=in_use, held_out=False,
        )

    return evaluation(
        source, 'docs/AGENT_MEMORY.md',
        next_call('prompt_tokens', 'tokens', scored),
        next_call('facts_kept', 'kept', lambda name, kept, **known: counted(name, kept, file['facts'], **known)),
        # The app goes from one of these to the next as the conversation grows: none of them is what it uses.
        measurement(
            'last_answers_right', last['conversations'], 'conversations',
            [
                counted(names[name], right, last['conversations'], baseline=name == 'todo', **answers_of(last, LIVE))
                for name, right in last['right'].items()
            ],
            comparisons=[
                versus(names[name], names[against], significant=False) for name, against in last['could_be_luck']
            ],
            held_out=False,
        ),
    )


# In the order of the page.
EVALUATIONS = {
    'worker_search': worker_search,
    'problem_intake': problem_intake,
    'hiring_agent': hiring_agent,
    'help_retrieval': help_retrieval,
    'help_answers': help_answers,
    'help_review': help_review,
    'chat_agreements': chat_agreements,
    'trade_classifier': trade_classifier,
    'review_aspects': review_aspects,
    'model_gateway': model_gateway,
    'agent_memory': agent_memory,
}
