from django.contrib.postgres.search import SearchVectorField
from django.db import models
from pgvector.django import VectorField

# What the real provider returns (embeddings.py). Changing it needs a migration and new vectors.
EMBEDDING_DIMENSIONS = 1024


class Passage(models.Model):
    """
    A passage of the sources, as loading.py leaves it: corpus/ is the original and
    this table a copy to search in. No index on `search` or `embedding`: with a few
    hundred rows PostgreSQL reads them all in less time than an index would save
    (docs/KNOWLEDGE_RAG.md, «Búsqueda exacta»).
    """

    key = models.CharField(max_length=200, unique=True)
    kind = models.CharField(max_length=20)
    title = models.CharField(max_length=300)
    section = models.CharField(max_length=300, blank=True)
    text = models.TextField()
    url = models.URLField(max_length=500)
    read_on = models.DateField()
    content_hash = models.CharField(max_length=64)
    search = SearchVectorField(null=True)
    # Empty until a provider is configured, and again when the text changes.
    embedding = VectorField(dimensions=EMBEDDING_DIMENSIONS, null=True, blank=True)
    # The vectors of two models do not compare: only those of the one in use are read.
    embedding_model = models.CharField(max_length=100, blank=True)

    class Meta:
        ordering = ['key']

    def __str__(self):
        return self.key
