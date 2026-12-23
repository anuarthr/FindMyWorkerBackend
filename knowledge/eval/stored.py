"""
An embedder that answers with the stored vectors: the measurement goes through the same
code as a real question, without a model or a network.
"""
from users.search_eval.vectors import load, stale, text_hash

from ..embeddings import EmbeddingError
from ..models import EMBEDDING_DIMENSIONS
from .vectors import PREFIXES, texts_to_embed, vectors_file


class StoredEmbedder:
    """
    Gives the stored vector of each text. A shorter vector is filled with zeros up to
    the size of the column, which changes neither its cosine nor its order.
    """

    def __init__(self, name):
        stored = load(vectors_file(name))
        outdated = stale(stored, texts_to_embed(name))
        if outdated:
            raise ValueError(f'{vectors_file(name).name} does not match the texts, write it again: {outdated}')
        self.model = stored['model']
        self.passage_prefix, self.question_prefix = PREFIXES[name]
        self.vectors = {stored['text_hashes'][item]: vector for item, vector in stored['vectors'].items()}

    def embed_passages(self, texts):
        return [self._stored(self.passage_prefix + text) for text in texts]

    def embed_question(self, text):
        return self._stored(self.question_prefix + text)

    def _stored(self, text):
        vector = self.vectors.get(text_hash(text))
        if vector is None:
            raise EmbeddingError('no stored vector for that text')
        return [*vector.tolist(), *[0.0] * (EMBEDDING_DIMENSIONS - len(vector))]
