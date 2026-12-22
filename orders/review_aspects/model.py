"""
The trained reader: TF-IDF and logistic regression, with scikit-learn (already
a dependency), small enough to train in less than a second.

Four models read each sentence, one per aspect, over the same features: a
sentence can say «puntual» and «grosero» at once. Each one answers well, badly
or not mentioned.

Three ways of turning a sentence into numbers:

word        whole words and pairs of words, without accents.
char        pieces of 2 to 5 letters inside each word: «puntual»,
            «puntualísimo» and «puntal» share most of them.
word+char   both, side by side.

With +neg, the words after a negation are other words: «nunca llegó tarde» is
read as «nunca no_llego no_tarde», with the scope of the word lists (rules.py).

C is the inverse of the regularization: a large one lets the model fit the
training sentences more closely. The evaluation chooses the configuration on
dev, the same for the four aspects.
"""
import re

from mcp_server.untrusted import fold
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import FeatureUnion
from threadpoolctl import threadpool_limits  # scikit-learn always brings it

from .aspects import ASPECTS, NONE, Reading, reading, split_sentences
from .rules import NEGATION_WORDS, NEGATIONS, NOT_NEGATIONS

# In order of simplicity: on a tie in dev, the first one wins.
CONFIGS = tuple(
    f'{features}{negation} C={c}'
    for negation in ('', '+neg')
    for features in ('word', 'char', 'word+char')
    for c in (1, 10)
)


class TrainedReader:
    def __init__(self, features, models):
        self._features = features
        self._models = models

    def read(self, text):
        """The Reading of each aspect."""
        sentences = split_sentences(text)
        if not sentences:
            return {aspect: Reading(NONE) for aspect in ASPECTS}
        numbers = self._features.transform(sentences)
        return {
            aspect: reading(sentences, _surest(model.classes_, model.predict_proba(numbers)))
            for aspect, model in self._models.items()
        }


def train(examples, config):
    """The configuration, one of CONFIGS, trained on every sentence of the reviews."""
    pairs = [(example, sentence) for example in examples for sentence in split_sentences(example.text)]
    features = _features(config)
    numbers = features.fit_transform([sentence for _, sentence in pairs])
    c = float(config.split(' C=')[1])
    models = {}
    # One thread: with one for each core, they wait for each other more than
    # they work (6 s against 0.1 s on the 12 cores of a laptop, 2026-12-21).
    with threadpool_limits(limits=1):
        for aspect in ASPECTS:
            # balanced: most sentences do not mention the aspect, and that alone
            # must not make it the default answer. tol: solved to the end; with
            # the default one it stops early and an answer in dev was another,
            # enough to choose another configuration. newton-cg gets there in a
            # third of the time of lbfgs.
            models[aspect] = LogisticRegression(
                C=c, class_weight='balanced', solver='newton-cg', tol=1e-8, max_iter=5000,
            ).fit(numbers, [example.answer(aspect, sentence) for example, sentence in pairs])
    return TrainedReader(features, models)


def mark_negation(text):
    """«Nunca llegó tarde, muy bien» -> «nunca no_llego no_tarde muy bien»."""
    plain = NOT_NEGATIONS.sub(lambda match: match.group().replace(' ', '_'), fold(text))
    words, left = [], 0
    for word in re.findall(r'\w+|[,;:(]', plain):
        if word in ',;:(':
            left = 0
        elif word in NEGATIONS:
            left = NEGATION_WORDS
            words.append(word)
        else:
            words.append(f'no_{word}' if left else word)
            left = max(left - 1, 0)
    return ' '.join(words)


def _features(config):
    names = config.split(' C=')[0].split('+')
    preprocessor = mark_negation if 'neg' in names else fold
    vectorizers = []
    if 'word' in names:
        vectorizers.append(('word', TfidfVectorizer(
            preprocessor=preprocessor, ngram_range=(1, 2), sublinear_tf=True,
        )))
    if 'char' in names:
        vectorizers.append(('char', TfidfVectorizer(
            preprocessor=preprocessor, analyzer='char_wb', ngram_range=(2, 5), sublinear_tf=True,
        )))
    if not vectorizers:
        raise ValueError(f'Unknown configuration: {config!r}')
    return FeatureUnion(vectorizers)


def _surest(labels, probabilities):
    """(label, probability) of the most probable label of each sentence."""
    return [(str(labels[row.argmax()]), float(row.max())) for row in probabilities]
