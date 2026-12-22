"""
Measures the trained model (model.py) against the word lists (rules.py).

modelo   the trained model, with the configuration that scores best on dev.
reglas   the word lists with negation.
juntos   both, checking each other (aspects.together): badly if either says so,
         well only if both do. Added after reading what each one got wrong in
         dev, and before measuring test.

They read the same sentences and answer the same for each review: every aspect
well, badly or not mentioned.

The main score is the macro F1 of each aspect: the F1 of its three answers,
averaged without weights, so that the few reviews that speak badly of
somebody's honesty count as much as the many that do not mention it. Next to
it, on its own, the error that does the most harm: to say that a review speaks
well when it speaks badly.
"""
import json
from datetime import date
from pathlib import Path

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics import f1_score
from sklearn.metrics.pairwise import cosine_similarity

from . import rules
from .aspects import ASPECTS, BAD, GOOD, LABELS, NONE, split_sentences, together
from .dataset import KINDS, load
from .model import CONFIGS, train

BASELINE_FILE = Path(__file__).resolve().parent / 'baseline.json'
MODEL, RULES, TOGETHER = METHODS = ('modelo', 'reglas', 'juntos')
ALL = 'los cuatro'
BOOTSTRAP_SAMPLES = 2000

# A training sentence this close to an evaluation one is a copy: the score would
# measure memory, not reading. Cosine of the letter pieces (3 to 5), as in
# intake/classifier. Sentences of three words or less are left out: anybody
# writes «muy puntual».
NEAR_COPY = 0.6
NEAR_COPY_WORDS = 4


def macro_f1(gold, predicted):
    """
    The macro F1 of each aspect and, in ALL, their mean. gold and predicted have
    a row for each review with its answer to each aspect. The three answers are
    always averaged, so that every method and every resample is measured the same
    way: one with no reviews that nobody gives counts 0.
    """
    scores = {
        aspect: float(f1_score(
            [row[i] for row in gold], [row[i] for row in predicted],
            labels=list(LABELS), average='macro', zero_division=0,
        ))
        for i, aspect in enumerate(ASPECTS)
    }
    scores[ALL] = sum(scores.values()) / len(ASPECTS)
    return {name: round(score, 3) for name, score in scores.items()}


def answers(gold, predicted):
    """
    How many times each answer was given to each right one, for each aspect and
    for ALL: answers(...)['puntualidad'][BAD][GOOD] are the reviews that complain
    about punctuality and were read as praise.
    """
    counts = {
        name: {right: dict.fromkeys(LABELS, 0) for right in LABELS} for name in (*ASPECTS, ALL)
    }
    for expected, answered in zip(gold, predicted):
        for aspect, right, answer in zip(ASPECTS, expected, answered):
            counts[aspect][right][answer] += 1
            counts[ALL][right][answer] += 1
    return counts


def paired_bootstrap(gold, first, second, samples=BOOTSTRAP_SAMPLES, seed=0):
    """
    95 % intervals of first minus second when the reviews are drawn again with
    replacement: the macro F1 of each aspect and their mean and, of the times a
    review speaks badly, the share read as bad and the share read as good. An
    interval that contains 0 cannot tell the two methods apart.
    """
    picks = np.random.default_rng(seed).integers(0, len(gold), (samples, len(gold)))
    gold, first, second = (_as_numbers(rows)[picks] for rows in (gold, first, second))
    differences = {}
    for i, aspect in enumerate(ASPECTS):
        expected = gold[:, :, i]
        differences[aspect] = _macro_f1(expected, first[:, :, i]) - _macro_f1(expected, second[:, :, i])
    differences[ALL] = np.mean([differences[aspect] for aspect in ASPECTS], axis=0)
    for name, label in (('bad_as_bad', BAD), ('bad_as_good', GOOD)):
        differences[name] = _bad_read_as(label, gold, first) - _bad_read_as(label, gold, second)
    return {
        name: [round(float(edge), 3) for edge in np.percentile(values, [2.5, 97.5])]
        for name, values in differences.items()
    }


def _as_numbers(rows):
    return np.array([[LABELS.index(label) for label in row] for row in rows])


def _macro_f1(gold, predicted):
    """macro_f1 of one aspect for each resample (a row), all at once."""
    f1 = []
    for label in range(len(LABELS)):
        hits = ((gold == label) & (predicted == label)).sum(axis=1)
        errors = ((gold == label) != (predicted == label)).sum(axis=1)
        f1.append(np.divide(2 * hits, 2 * hits + errors, out=np.zeros(len(gold)), where=hits > 0))
    return np.mean(f1, axis=0)


def _bad_read_as(label, gold, predicted):
    bad = gold == LABELS.index(BAD)
    hits = (bad & (predicted == LABELS.index(label))).sum(axis=(1, 2))
    total = bad.sum(axis=(1, 2))
    return np.divide(hits, total, out=np.zeros(len(gold)), where=total > 0)


def right_sentences(examples, readings):
    """Of the right answers that say well or badly, how many show a sentence that says so."""
    shown = [
        example.answer(aspect, read[aspect].sentence) == read[aspect].label
        for example, read in zip(examples, readings)
        for aspect in ASPECTS
        if read[aspect].label != NONE and read[aspect].label == example.answer(aspect)
    ]
    return {'right': sum(shown), 'of': len(shown)}


def near_copies(training, evaluation, threshold=NEAR_COPY):
    """
    The pairs (similarity, training text, evaluation text) at or above the
    threshold, the closest first. Compares sentences, which is what the model
    reads, and whole reviews.
    """
    pairs = set()
    for texts in (_sentences, _reviews):
        ours, theirs = texts(training), texts(evaluation)
        vectorizer = TfidfVectorizer(
            lowercase=True, strip_accents='unicode', analyzer='char_wb', ngram_range=(3, 5),
        ).fit(ours + theirs)
        similarity = cosine_similarity(vectorizer.transform(ours), vectorizer.transform(theirs))
        for i, j in zip(*np.nonzero(similarity >= threshold)):
            pairs.add((round(float(similarity[i, j]), 3), ours[i], theirs[j]))
    return sorted(pairs, reverse=True)


def _sentences(examples):
    return [
        sentence for example in examples for sentence in split_sentences(example.text)
        if len(sentence.split()) >= NEAR_COPY_WORDS
    ]


def _reviews(examples):
    return [example.text for example in examples]


def run(splits=('dev', 'test')):
    """Trains every configuration, chooses one on dev and measures the three methods on the splits."""
    training, dev = load('train'), load('dev')
    gold = _gold(dev)
    readers, selection = {}, {}
    for config in CONFIGS:
        readers[config] = train(training, config)
        predicted = _labels([readers[config].read(example.text) for example in dev])
        selection[config] = {
            'macro_f1': macro_f1(gold, predicted), 'when_bad': answers(gold, predicted)[ALL][BAD],
        }
    chosen = max(CONFIGS, key=lambda config: (selection[config]['macro_f1'][ALL], -CONFIGS.index(config)))
    return {
        'measured_on': date.today().isoformat(),
        'training': {
            'reviews': len(training),
            'sentences': sum(len(split_sentences(example.text)) for example in training),
        },
        'selection_on_dev': selection,
        'chosen': chosen,
        'splits': {split: measure(load(split), readers[chosen]) for split in splits},
    }


def measure(examples, reader):
    readings = {
        MODEL: [reader.read(example.text) for example in examples],
        RULES: [rules.read(example.text) for example in examples],
    }
    readings[TOGETHER] = [
        {aspect: together(ours[aspect], theirs[aspect]) for aspect in ASPECTS}
        for ours, theirs in zip(readings[MODEL], readings[RULES])
    ]
    gold = _gold(examples)
    predicted = {method: _labels(readings[method]) for method in METHODS}
    return {
        'reviews': len(examples),
        'macro_f1': {method: macro_f1(gold, predicted[method]) for method in METHODS},
        'minus_rules': {
            method: paired_bootstrap(gold, predicted[method], predicted[RULES])
            for method in (MODEL, TOGETHER)
        },
        'answers': {method: answers(gold, predicted[method]) for method in METHODS},
        'right_sentences': {method: right_sentences(examples, readings[method]) for method in METHODS},
        'by_kind': {kind: _all_right(kind, examples, gold, predicted) for kind in KINDS},
        'errors': [
            {
                'id': example.id,
                'kind': example.kind,
                'text': example.text,
                'aspect': aspect,
                'expected': example.answer(aspect),
                **{method: readings[method][i][aspect].label for method in METHODS},
            }
            for i, example in enumerate(examples)
            for aspect in ASPECTS
            if any(readings[method][i][aspect].label != example.answer(aspect) for method in METHODS)
        ],
    }


def _gold(examples):
    return [[example.answer(aspect) for aspect in ASPECTS] for example in examples]


def _labels(readings):
    return [[read[aspect].label for aspect in ASPECTS] for read in readings]


def _all_right(kind, examples, gold, predicted):
    """How many reviews of the kind there are and how many have the four answers right."""
    picked = [i for i, example in enumerate(examples) if example.kind == kind]
    return {
        'reviews': len(picked),
        **{method: sum(rows[i] == gold[i] for i in picked) for method, rows in predicted.items()},
    }


def load_baseline():
    return json.loads(BASELINE_FILE.read_text(encoding='utf-8'))


def markdown(report, near=()):
    """The report in Spanish. near: pairs of near_copies to show how far the data are."""
    training = report['training']
    lines = [
        f"# Reseñas por aspectos (IA-06), medido el {report['measured_on']}",
        '',
        f"{training['reviews']} reseñas de entrenamiento ({training['sentences']} frases). "
        f"Configuración elegida en dev: **{report['chosen']}**.",
        '',
        '## Elección de la configuración (dev)',
        '',
        *_table(
            ['Configuración', *_columns(), 'Quejas leídas como elogio'],
            [
                [config, *_scores(row['macro_f1']), row['when_bad'][GOOD]]
                for config, row in report['selection_on_dev'].items()
            ],
        ),
    ]
    for split, part in report['splits'].items():
        lines += ['', f"## {split} ({part['reviews']} reseñas)", '', *_split_markdown(part)]
    if near:
        lines += ['', '## Lo más parecido entre entrenamiento y evaluación', '']
        lines += [f'- {similarity:.3f}: «{ours}» y «{theirs}»' for similarity, ours, theirs in near]
    return '\n'.join(lines) + '\n'


def _split_markdown(part):
    counts = {method: part['answers'][method] for method in METHODS}
    lines = [
        'F1 macro:',
        '',
        *_table(['Método', *_columns()], [[method, *_scores(part['macro_f1'][method])] for method in METHODS]),
        '',
        f'Diferencia con las reglas, intervalo del 95 % ({BOOTSTRAP_SAMPLES} remuestreos):',
        '',
        *_table(
            ['Método', *_columns(), 'Quejas encontradas', 'Quejas leídas como elogio'],
            [
                [method, *(
                    f'{low:+.3f} a {high:+.3f}'
                    for low, high in (gap[name] for name in (ALL, *ASPECTS, 'bad_as_bad', 'bad_as_good'))
                )]
                for method, gap in part['minus_rules'].items()
            ],
        ),
        '',
        'Cuando la reseña habla mal de un aspecto (quejas), qué responde cada método:',
        '',
        *_table(
            ['Aspecto', 'Quejas', *(f'{method}: {label}' for method in METHODS for label in (BAD, NONE, GOOD))],
            [
                [
                    name, sum(counts[MODEL][name][BAD].values()),
                    *(counts[method][name][BAD][label] for method in METHODS for label in (BAD, NONE, GOOD)),
                ]
                for name in (*ASPECTS, ALL)
            ],
        ),
        '',
        'Cuánto se puede creer cada respuesta (aciertos de las veces que la dio, los cuatro aspectos):',
        '',
        *_table(
            ['Método', *LABELS],
            [
                [method, *(
                    f'{counts[method][ALL][label][label]} de '
                    f'{sum(counts[method][ALL][right][label] for right in LABELS)}'
                    for label in LABELS
                )]
                for method in METHODS
            ],
        ),
        '',
        'Reseñas con los cuatro aspectos bien, por tipo:',
        '',
        *_table(
            ['Tipo', 'Reseñas', *METHODS],
            [[kind, row['reviews'], *(row[method] for method in METHODS)] for kind, row in part['by_kind'].items()],
        ),
        '',
        'La frase que enseña es una que de verdad lo dice: ' + ', '.join(
            f"{method} {row['right']} de {row['of']}" for method, row in part['right_sentences'].items()
        ) + ' (de las respuestas «bien» o «mal» acertadas).',
        '',
        f"Fallos ({len(part['errors'])}), primero las quejas leídas como elogio:",
        '',
    ]
    for error in sorted(part['errors'], key=lambda error: not _praise_out_of_a_complaint(error)):
        lines.append(
            f"- `{error['id']}` ({error['kind']}) «{' '.join(error['text'].split())}» {error['aspect']}: "
            f"esperado {error['expected']}, " + ', '.join(f'{method} {error[method]}' for method in METHODS)
        )
    return lines


def _praise_out_of_a_complaint(error):
    return error['expected'] == BAD and GOOD in (error[method] for method in METHODS)


def _columns():
    return [ALL.capitalize(), *(aspect.capitalize() for aspect in ASPECTS)]


def _scores(row):
    return [f'{row[name]:.3f}' for name in (ALL, *ASPECTS)]


def _table(header, rows):
    return [
        '| ' + ' | '.join(str(cell) for cell in row) + ' |'
        for row in (header, ['---'] * len(header), *rows)
    ]
