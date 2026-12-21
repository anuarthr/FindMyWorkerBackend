"""
Measures the classifier against what answers the trade today.

classifier   the baseline of model.py, trained on data/train.json, with the
             configuration that scores best on dev.
rules        the search engine's word lists (users/services/trade_detection.py),
             with OTHER when they find nothing: the answer of «Cuéntame qué pasa»
             without a model (intake/rules.py).
gpt-oss-20b  the answers that model gave to the descriptions of intake/eval with
             the current prompt, recorded in intake/eval/recorded: only for the
             intake source, and the prompt was written looking at the dev split.
             The recordings of gpt-oss-120b are left out: they are of an older
             prompt and lack the descriptions added after it.

The main score is the macro F1: the F1 of each trade, averaged without
weights, so that a trade with few examples counts as much as one with many.
Accuracy says how many answers are right; «with also» also accepts the other
trades an example allows.
"""
import json
from datetime import date
from pathlib import Path

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics import confusion_matrix, f1_score
from sklearn.metrics.pairwise import cosine_similarity

from .dataset import PROFESSIONS, load_evaluation, load_training
from .model import CONFIGS, train

RECORDED_DIR = Path(__file__).resolve().parents[1] / 'eval' / 'recorded'
RECORDED_MODELS = {
    'gpt-oss-20b': RECORDED_DIR / 'openai__gpt-oss-20b.json',
}
BASELINE_FILE = Path(__file__).resolve().parent / 'baseline.json'

# A training example this close to an evaluation one is a copy: the score would
# measure memory, not the model. Cosine of the letter pieces (3 to 5). At 0.8 it
# missed «la bomba del agua no sube agua al tanque» against «la motobomba no sube
# agua al tanque» (0.74); below 0.6 the pairs on 2026-12-20 only shared the topic
# or the trade's name («carpintero»).
NEAR_COPY = 0.6

BOOTSTRAP_SAMPLES = 2000


def scores(gold, predicted, also=None):
    """
    Macro F1, accuracy and accuracy accepting the trades in also. The macro F1
    always averages the six trades, so that every method and every resample is
    measured the same way: a trade with no examples that nobody answers counts 0.
    """
    also = also or [frozenset()] * len(gold)
    right = [p == g for p, g in zip(predicted, gold)]
    lenient = [p == g or p in a for p, g, a in zip(predicted, gold, also)]
    return {
        'n': len(gold),
        'macro_f1': round(float(f1_score(
            gold, predicted, labels=list(PROFESSIONS), average='macro', zero_division=0,
        )), 3),
        'accuracy': round(sum(right) / len(gold), 3),
        'accuracy_with_also': round(sum(lenient) / len(gold), 3),
    }


def per_trade_f1(gold, predicted):
    values = f1_score(gold, predicted, labels=list(PROFESSIONS), average=None, zero_division=0)
    return {trade: round(float(value), 3) for trade, value in zip(PROFESSIONS, values)}


def paired_bootstrap(gold, first, second, samples=BOOTSTRAP_SAMPLES, seed=0):
    """
    95 % interval of macro F1(first) - macro F1(second) when the examples are
    drawn again with replacement. If it contains 0, this set cannot tell the
    two apart.
    """
    rng = np.random.default_rng(seed)
    picks = rng.integers(0, len(gold), (samples, len(gold)))
    differences = (
        _macro_f1_of_resamples(gold, first, picks) - _macro_f1_of_resamples(gold, second, picks)
    )
    low, high = np.percentile(differences, [2.5, 97.5])
    return round(float(low), 3), round(float(high), 3)


def _macro_f1_of_resamples(gold, predicted, picks):
    """The macro F1 of scores() for each row of picks, all at once."""
    index = {trade: i for i, trade in enumerate(PROFESSIONS)}
    # An answer outside the six trades (a model that did not answer) is never right.
    gold = np.array([index[g] for g in gold])
    predicted = np.array([index.get(p, -1) for p in predicted])
    gold, predicted = gold[picks], predicted[picks]
    f1 = []
    for i in range(len(PROFESSIONS)):
        hits = ((gold == i) & (predicted == i)).sum(axis=1)
        wrong_answers = ((gold != i) & (predicted == i)).sum(axis=1)
        missed = ((gold == i) & (predicted != i)).sum(axis=1)
        denominator = 2 * hits + wrong_answers + missed
        f1.append(np.divide(2 * hits, denominator, out=np.zeros(len(picks)), where=denominator > 0))
    return np.mean(f1, axis=0)


def predict_rules(texts):
    # Imported here: users.services loads the recommendation engine.
    from users.services.trade_detection import detect_profession

    return [detect_profession(text) or 'OTHER' for text in texts]


def recorded_answers(path):
    """The trade a recorded model gave to each description, by id, with the current prompt."""
    from intake.prompts import PROMPT_VERSION

    data = json.loads(Path(path).read_text(encoding='utf-8'))
    if data['prompt_version'] != PROMPT_VERSION:
        raise ValueError(f"{path} is of prompt {data['prompt_version']}, not {PROMPT_VERSION}")
    return {item['id']: item['data'].get('profession') for item in data['items']}


def near_copies(training, evaluation, threshold=NEAR_COPY):
    """Pairs (similarity, training example, evaluation example) at or above threshold."""
    vectorizer = TfidfVectorizer(lowercase=True, strip_accents='unicode', analyzer='char_wb', ngram_range=(3, 5))
    vectorizer.fit([e.text for e in training] + [e.text for e in evaluation])
    similarity = cosine_similarity(
        vectorizer.transform([e.text for e in training]),
        vectorizer.transform([e.text for e in evaluation]),
    )
    pairs = []
    for i, j in zip(*np.nonzero(similarity >= threshold)):
        pairs.append((round(float(similarity[i, j]), 3), training[i], evaluation[j]))
    return sorted(pairs, key=lambda pair: -pair[0])


def closest_copies(training, evaluation, count=5):
    """The most similar pairs, whatever their score: to see how far the data is."""
    return near_copies(training, evaluation, threshold=0.0)[:count]


def run():
    training = load_training()
    dev = load_evaluation('dev')
    test = load_evaluation('test')

    selection = {}
    for config in CONFIGS:
        model = train(training, config)
        selection[config] = scores(
            [e.profession for e in dev], list(model.predict([e.text for e in dev])),
            [e.also for e in dev],
        )
    best = max(CONFIGS, key=lambda config: (selection[config]['macro_f1'], -CONFIGS.index(config)))
    model = train(training, best)

    recorded = {name: recorded_answers(path) for name, path in RECORDED_MODELS.items()}
    report = {
        'measured_on': date.today().isoformat(),
        'training_examples': len(training),
        'selection_on_dev': selection,
        'chosen': best,
        'splits': {},
    }
    for split, examples in (('dev', dev), ('test', test)):
        gold = [e.profession for e in examples]
        also = [e.also for e in examples]
        texts = [e.text for e in examples]
        predictions = {
            'classifier': list(model.predict(texts)),
            'rules': predict_rules(texts),
        }
        part = {
            'all': {name: scores(gold, predicted, also) for name, predicted in predictions.items()},
            'classifier_minus_rules': paired_bootstrap(gold, predictions['classifier'], predictions['rules']),
            'per_trade_f1': {name: per_trade_f1(gold, predicted) for name, predicted in predictions.items()},
            'confusion': confusion_matrix(gold, predictions['classifier'], labels=list(PROFESSIONS)).tolist(),
            'by_source': {},
            'errors': [
                {'id': e.id, 'text': e.text, 'expected': e.profession, 'classifier': c, 'rules': r}
                for e, c, r in zip(examples, predictions['classifier'], predictions['rules'])
                if c != e.profession and c not in e.also
            ],
        }
        for source in ('intake', 'search'):
            picked = [i for i, e in enumerate(examples) if e.source == source]
            sub_gold = [gold[i] for i in picked]
            sub_also = [also[i] for i in picked]
            rows = {
                name: scores(sub_gold, [predicted[i] for i in picked], sub_also)
                for name, predicted in predictions.items()
            }
            if source == 'intake':
                for name, answers in recorded.items():
                    # A description the model did not answer counts as a miss.
                    rows[name] = scores(
                        sub_gold, [answers.get(examples[i].id) or 'none' for i in picked], sub_also,
                    )
            part['by_source'][source] = rows
        report['splits'][split] = part
    return report


def load_baseline():
    return json.loads(BASELINE_FILE.read_text(encoding='utf-8'))


def markdown(report, near=None):
    lines = [
        f"# Clasificador de oficios (IA-08), medido el {report['measured_on']}",
        '',
        f"{report['training_examples']} ejemplos de entrenamiento. Configuración elegida en dev: "
        f"**{report['chosen']}**.",
        '',
        '## Elección de la configuración (dev)',
        '',
        '| Configuración | F1 macro | Acierto |',
        '|---|---|---|',
    ]
    for config, row in report['selection_on_dev'].items():
        lines.append(f"| {config} | {row['macro_f1']:.3f} | {row['accuracy']:.3f} |")
    for split in ('dev', 'test'):
        part = report['splits'][split]
        low, high = part['classifier_minus_rules']
        lines += [
            '',
            f'## {split}',
            '',
            '| Fuente | Método | n | F1 macro | Acierto | Acierto con also |',
            '|---|---|---|---|---|---|',
        ]
        for name, row in part['all'].items():
            lines.append(_row('todas', name, row))
        for source, rows in part['by_source'].items():
            for name, row in rows.items():
                lines.append(_row(source, name, row))
        lines += [
            '',
            f'Diferencia de F1 macro, clasificador menos reglas (todas): intervalo del 95 % '
            f'de {low:+.3f} a {high:+.3f} ({BOOTSTRAP_SAMPLES} remuestreos).',
            '',
            '| F1 por oficio | ' + ' | '.join(PROFESSIONS) + ' |',
            '|---|' + '---|' * len(PROFESSIONS),
        ]
        for name, values in part['per_trade_f1'].items():
            lines.append(f'| {name} | ' + ' | '.join(f'{values[t]:.2f}' for t in PROFESSIONS) + ' |')
        lines += [
            '',
            'Matriz de confusión del clasificador (filas: lo esperado; columnas: lo que respondió):',
            '',
            '| | ' + ' | '.join(PROFESSIONS) + ' |',
            '|---|' + '---|' * len(PROFESSIONS),
        ]
        for trade, counts in zip(PROFESSIONS, part['confusion']):
            lines.append(f'| {trade} | ' + ' | '.join(str(c) for c in counts) + ' |')
        lines += ['', f"Fallos del clasificador ({len(part['errors'])}):", '']
        for error in part['errors']:
            lines.append(
                f"- `{error['id']}` «{error['text']}»: esperado {error['expected']}, "
                f"clasificador {error['classifier']}, reglas {error['rules']}"
            )
    if near is not None:
        lines += ['', '## Parecido entre entrenamiento y evaluación', '']
        for similarity, train_example, eval_example in near:
            lines.append(
                f"- {similarity:.3f}: `{train_example.id}` «{train_example.text}» y "
                f"`{eval_example.id}` «{eval_example.text}»"
            )
    return '\n'.join(lines) + '\n'


def _row(source, name, row):
    return (
        f"| {source} | {name} | {row['n']} | {row['macro_f1']:.3f} | {row['accuracy']:.3f} | "
        f"{row['accuracy_with_also']:.3f} |"
    )
