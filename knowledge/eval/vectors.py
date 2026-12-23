"""
The stored vectors of the evaluation, data/vectors-<name>.json, and an embedder that
answers with them: the measurement goes through the same code as a real question,
without a model or a network.
"""
import json
from datetime import date

from users.search_eval.vectors import encode, load, stale, text_hash

from ..embeddings import EmbeddingError
from ..models import EMBEDDING_DIMENSIONS
from ..sources import load_passages
from .dataset import DATA_DIR, load_questions

# What each model asks to have before a passage and before a question.
PREFIXES = {
    'e5-small': ('passage: ', 'query: '),
    'bge-m3': ('', ''),
}


def vectors_file(name):
    return DATA_DIR / f'vectors-{name}.json'


def texts_to_embed(name):
    """{passage key or question id: text with the prefix of that model}."""
    passage_prefix, question_prefix = PREFIXES[name]
    texts = {passage.key: passage_prefix + passage.text_to_embed for passage in load_passages()}
    texts.update({question.id: question_prefix + question.text for question in load_questions()})
    return texts


def save(name, vectors, texts, **about):
    """Writes the file of a model. vectors and texts have the same ids."""
    path = vectors_file(name)
    path.write_text(json.dumps({
        'about': 'Vectores de los trozos y las preguntas de la evaluación. No se editan a mano: docs/KNOWLEDGE_RAG.md.',
        **about,
        'generated_on': date.today().isoformat(),
        'dimensions': len(next(iter(vectors.values()))),
        'encoding': 'float16, little-endian, base64',
        'text_hashes': {item: text_hash(text) for item, text in texts.items()},
        'vectors': {item: encode(vector) for item, vector in vectors.items()},
    }, ensure_ascii=False, indent=1) + '\n', encoding='utf-8', newline='\n')
    return path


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
