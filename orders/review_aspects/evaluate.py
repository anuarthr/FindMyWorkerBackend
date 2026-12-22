"""
Measures the trained model against the word lists (rules.py).
"""
import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from .aspects import split_sentences

# A training sentence this close to an evaluation one is a copy: the score would
# measure memory, not reading. Cosine of the letter pieces (3 to 5), as in
# intake/classifier. Sentences of three words or less are left out: anybody
# writes «muy puntual».
NEAR_COPY = 0.6
NEAR_COPY_WORDS = 4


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
