"""Copies the sources of corpus/ to the database. Repeating it changes nothing."""
from dataclasses import dataclass

from django.contrib.postgres.search import SearchVector
from django.db import transaction
from django.db.models import Value

from .models import Passage
from .sources import load_passages
from .text import searchable


@dataclass(frozen=True)
class Loaded:
    total: int
    written: int  # new or changed
    removed: int


def load_corpus():
    """
    New and changed passages are written, and the ones that left corpus/ are
    deleted, all or nothing. A changed text loses its vector: it described another one.
    """
    passages = load_passages()
    if not passages:
        raise ValueError('corpus/ has no sources')
    with transaction.atomic():
        stored = dict(Passage.objects.values_list('key', 'content_hash'))
        changed = [passage for passage in passages if stored.get(passage.key) != passage.content_hash]
        for passage in changed:
            Passage.objects.update_or_create(key=passage.key, defaults={
                'kind': passage.kind, 'title': passage.title, 'section': passage.section, 'text': passage.text,
                'url': passage.url, 'read_on': passage.read_on, 'content_hash': passage.content_hash,
                'search': _search_vector(passage), 'embedding': None, 'embedding_model': '',
            })
        gone = stored.keys() - {passage.key for passage in passages}
        Passage.objects.filter(key__in=gone).delete()
    return Loaded(total=len(passages), written=len(changed), removed=len(gone))


def _search_vector(passage):
    """The titles weigh 1 and the text 0.4, PostgreSQL's defaults for A and B."""
    return (
        SearchVector(Value(searchable(passage.heading)), weight='A', config='spanish')
        + SearchVector(Value(searchable(passage.text)), weight='B', config='spanish')
    )


def embed_missing(embedder):
    """Asks for the vectors that are missing or come from another model. Returns how many it stored."""
    missing = list(Passage.objects.exclude(embedding__isnull=False, embedding_model=embedder.model))
    by_key = {passage.key: passage for passage in load_passages()}
    texts = [by_key[passage.key].text_to_embed for passage in missing]
    for passage, vector in zip(missing, embedder.embed_passages(texts)):
        passage.embedding, passage.embedding_model = vector, embedder.model
    Passage.objects.bulk_update(missing, ['embedding', 'embedding_model'])
    return len(missing)
