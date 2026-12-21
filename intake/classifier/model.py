"""
The baseline: TF-IDF and logistic regression, with scikit-learn (already a
dependency), small enough to train in a few seconds on a laptop.

Three ways of turning a text into numbers, each with two strengths of
regularization:

word        whole words and pairs of words, without accents.
char        pieces of 2 to 5 letters inside each word: «tubería», «tuberia»
            and «tuberías» share most of them, so typos and plurals still count.
word+char   both, side by side.

C is the inverse of the regularization: a small C keeps the weights small and
the model simple; a large one lets it fit the training examples more closely.
The evaluation chooses the configuration on the dev split.
"""
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import FeatureUnion, Pipeline

# In order of simplicity: on a tie in dev, the first one wins.
CONFIGS = ('word C=1', 'word C=10', 'char C=1', 'char C=10', 'word+char C=1', 'word+char C=10')


def build(config):
    features, c = config.split(' C=')
    vectorizers = []
    if features in ('word', 'word+char'):
        vectorizers.append(('word', TfidfVectorizer(
            lowercase=True, strip_accents='unicode', ngram_range=(1, 2), sublinear_tf=True,
        )))
    if features in ('char', 'word+char'):
        vectorizers.append(('char', TfidfVectorizer(
            lowercase=True, strip_accents='unicode', analyzer='char_wb', ngram_range=(2, 5),
            sublinear_tf=True,
        )))
    if not vectorizers:
        raise ValueError(f'Unknown configuration: {config!r}')
    return Pipeline([
        ('features', FeatureUnion(vectorizers)),
        # balanced: OTHER has more examples than each trade, and that alone must
        # not make it the default answer.
        ('model', LogisticRegression(C=float(c), class_weight='balanced', max_iter=5000)),
    ])


def train(examples, config):
    model = build(config)
    model.fit([example.text for example in examples], [example.profession for example in examples])
    return model
