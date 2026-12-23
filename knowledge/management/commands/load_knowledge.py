"""
Copies the sources of knowledge/corpus/ to the database and, with a provider, asks
for the vectors that are missing. The boot runs it (boot_tasks): without changes in
the sources it writes nothing and calls nobody.

    python manage.py load_knowledge
"""
from django.core.management.base import BaseCommand, CommandError

from knowledge.embeddings import EmbeddingError, get_embedder
from knowledge.loading import embed_missing, load_corpus


class Command(BaseCommand):
    help = 'Loads the sources of the knowledge base, with their vectors if a provider is configured.'
    # Like the other boot steps: the checks import the URLs and, with them, scikit-learn.
    requires_system_checks = []

    def handle(self, *args, **options):
        loaded = load_corpus()
        self.stdout.write(f'{loaded.total} passages: {loaded.written} written, {loaded.removed} removed')
        embedder = get_embedder()
        if embedder is None:
            self.stdout.write('No embeddings provider: search by words only')
            return
        try:
            self.stdout.write(f'{embed_missing(embedder)} vectors from {embedder.model}')
        except EmbeddingError as error:
            raise CommandError(f'the passages are loaded, but not their vectors: {error}') from None
