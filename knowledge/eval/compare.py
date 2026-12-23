"""
How well the search finds the passages, and how well it knows when there are none.

words    PostgreSQL's full-text search: what production does without a provider.
vectors  the cosine alone.
hybrid   the two joined: what production does with a provider.

Every list comes from knowledge.retrieval.rank(), against the database. What there was
to choose was chosen with dev; test is only for reporting. The questions with an answer
measure the order, and all of them measure whether to answer.
"""
from statistics import mean

from users.search_eval.metrics import ndcg_at_k, recall_at_k, reciprocal_rank
from users.search_eval.vectors import paired_bootstrap

from ..retrieval import Ranking, rank

SYSTEMS = ('words', 'vectors', 'hybrid')
METRICS = ('recall@5', 'mrr@10', 'ndcg@5')
# The questions, fixed before looking at test. Only a yes if the interval of the mean
# difference of NDCG@5 on test leaves 0 out.
COMPARISONS = (('vectors', 'words'), ('hybrid', 'words'), ('hybrid', 'vectors'))
SIGNALS = ('words', 'vectors')  # whose best score can decide if there is an answer


def rank_questions(questions, embedder):
    """{question id: Ranking}. Fails if a question was ranked without its vector."""
    rankings = {question.id: rank(question.text, embedder) for question in questions}
    without = [key for key, ranking in rankings.items() if not ranking.vectors]
    if without:
        raise ValueError(f'questions without vectors: {without}')
    return rankings


def keys_of(ranking, system):
    if system == 'hybrid':
        return ranking.keys
    return Ranking(ranking.words if system == 'words' else ranking.vectors, []).keys


def signal_of(ranking, signal):
    scores = ranking.words if signal == 'words' else ranking.vectors
    return scores[0][1] if scores else 0.0


def measure(questions, rankings):
    """The order, over the questions that have an answer: {'systems', 'differences'}."""
    answerable = [question for question in questions if question.answerable]
    per_question = {
        system: [_metrics(keys_of(rankings[question.id], system), question.relevant) for question in answerable]
        for system in SYSTEMS
    }
    return {
        'systems': {
            system: {metric: _interval([row[metric] for row in rows]) for metric in METRICS}
            for system, rows in per_question.items()
        },
        'differences': {
            f'{first} - {second}': _interval(
                [row['ndcg@5'] for row in per_question[first]], [row['ndcg@5'] for row in per_question[second]],
            )
            for first, second in COMPARISONS
        },
    }


def _metrics(keys, relevant):
    return {
        'recall@5': recall_at_k(keys, relevant, 5),
        'mrr@10': reciprocal_rank(keys, relevant, 10),
        'ndcg@5': ndcg_at_k(keys, relevant, 5),
    }


def _interval(first, second=None):
    """Mean of the first, or of first - second, with its 95 % interval over the questions."""
    return dict(zip(('mean', 'low', 'high'), paired_bootstrap(first, second or [0] * len(first))))


def abstention(questions, rankings, signal, minimum):
    """
    What happens if only a signal of `minimum` or more gets an answer. balanced is the
    mean of answered and abstained: always answering, or never, gives 0.5.
    """
    answered = {question.id: signal_of(rankings[question.id], signal) >= minimum for question in questions}
    abstained = mean(not answered[question.id] for question in questions if not question.answerable)
    kept = mean(answered[question.id] for question in questions if question.answerable)
    return {'minimum': minimum, 'answered': kept, 'abstained': abstained, 'balanced': (kept + abstained) / 2}


def choose_minimum(questions, rankings, signal):
    """
    The minimum with the best balance, among the midpoints between the scores seen. In a
    tie, the highest: a wrong answer costs more than «no lo encuentro».
    """
    scores = sorted({signal_of(rankings[question.id], signal) for question in questions})
    middles = [(low + high) / 2 for low, high in zip(scores, scores[1:])]
    return max(middles, key=lambda minimum: (
        round(abstention(questions, rankings, signal, minimum)['balanced'], 9), minimum,
    ))


def report(questions, rankings, minimums):
    """The figures of one split. minimums: {signal: the one in use}."""
    return {
        **measure(questions, rankings),
        'abstention': {
            signal: abstention(questions, rankings, signal, minimum) for signal, minimum in minimums.items()
        },
    }


def markdown(name, split, figures):
    """The tables of a split, in Spanish like the document."""
    def cell(value):
        return f"{value['mean']:.3f} ({value['low']:.3f} a {value['high']:.3f})"

    lines = [
        f'### {name}, {split}', '',
        '| Búsqueda | Recall@5 | MRR@10 | NDCG@5 |', '|---|---|---|---|',
        *(
            f'| {system} | ' + ' | '.join(cell(values[metric]) for metric in METRICS) + ' |'
            for system, values in figures['systems'].items()
        ),
        '', '| Diferencia de NDCG@5 | Media (intervalo del 95 %) |', '|---|---|',
        *(
            f"| {pair} | {value['mean']:+.3f} ({value['low']:+.3f} a {value['high']:+.3f}) |"
            for pair, value in figures['differences'].items()
        ),
        '', '| Señal para contestar | Mínimo | Contesta cuando debe | Se abstiene cuando debe | Media de las dos |',
        '|---|---|---|---|---|',
        *(
            f"| {signal} | {value['minimum']:.4f} | {value['answered']:.2f} | "
            f"{value['abstained']:.2f} | {value['balanced']:.3f} |"
            for signal, value in figures['abstention'].items()
        ),
        '',
    ]
    return '\n'.join(lines)
