"""
The stored vectors of the evaluation, data/vectors-<name>.json: what they are made from
and how they are written. No Django: embed.py runs in an environment without it.
"""
import json
from datetime import date

from intake.privacy import redact
from users.search_eval.vectors import encode, text_hash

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
    """
    {passage key or question id: text with the prefix of that model}. A question goes as
    retrieval.rank() sends it, without personal data.
    """
    passage_prefix, question_prefix = PREFIXES[name]
    texts = {passage.key: passage_prefix + passage.text_to_embed for passage in load_passages()}
    texts.update({question.id: question_prefix + redact(question.text)[0] for question in load_questions()})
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
