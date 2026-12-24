"""
Who turns a text into a vector: Cloudflare Workers AI with bge-m3, or nobody.

Off until CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN have a value; without them
the search is only by words. No model runs inside the server: with
multilingual-e5-small the process went from 222 to about 690 MB, and Render's free
plan has 512 (users/search_eval/README.md, «Búsqueda por vectores»).

An embedder has a `model` name and embed_passages() and embed_question(), which
return lists of EMBEDDING_DIMENSIONS numbers or raise EmbeddingError. Whoever calls it
takes out first the personal data it recognises (retrieval.py). The HTTP client is the standard
library's, as in intake/providers.py.
"""
import http.client
import json
import math
import urllib.error
import urllib.request

from django.conf import settings

from .models import EMBEDDING_DIMENSIONS

BATCH = 20


class EmbeddingError(Exception):
    """No vectors. The message never carries the text."""


class CloudflareEmbedder:
    """bge-m3 through the OpenAI-compatible API. This model asks for no prefix."""

    model = '@cf/baai/bge-m3'

    def __init__(self, account_id, api_token, timeout):
        self.url = f'https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/v1/embeddings'
        self.api_token = api_token
        self.timeout = timeout

    def embed_passages(self, texts):
        return [
            vector for start in range(0, len(texts), BATCH) for vector in self._embed(texts[start:start + BATCH])
        ]

    def embed_question(self, text):
        return self._embed([text])[0]

    def _embed(self, texts):
        request = urllib.request.Request(
            self.url,
            data=json.dumps({'model': self.model, 'input': texts}).encode('utf-8'),
            headers={
                'Authorization': f'Bearer {self.api_token}',
                'Content-Type': 'application/json',
                'User-Agent': 'FindMyWorker-knowledge/1.0',
            },
            method='POST',
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                payload = json.loads(response.read().decode('utf-8'))
        except urllib.error.HTTPError as error:
            raise EmbeddingError(f'HTTP {error.code}') from None
        except (OSError, http.client.HTTPException) as error:  # URLError and TimeoutError are OSError
            raise EmbeddingError(type(error).__name__) from None
        except ValueError:
            raise EmbeddingError('the body is not JSON') from None
        return _vectors(payload, len(texts))


def _vectors(payload, expected):
    """The vectors in the order they were asked for, once checked."""
    try:
        rows = sorted(payload['data'], key=lambda row: row['index'])
        vectors = [[float(number) for number in row['embedding']] for row in rows]
    except (KeyError, TypeError, ValueError):
        raise EmbeddingError('unexpected answer') from None
    if [row['index'] for row in rows] != list(range(expected)):
        raise EmbeddingError(f'{len(rows)} vectors for {expected} texts')
    if any(len(vector) != EMBEDDING_DIMENSIONS or not _has_direction(vector) for vector in vectors):
        raise EmbeddingError('a vector is not valid')
    return vectors


def _has_direction(vector):
    """A zero vector has no cosine: PostgreSQL would give NaN, which sorts as if it were the best."""
    return all(map(math.isfinite, vector)) and any(vector)


def get_embedder():
    """The embedder of the settings, or None."""
    if not (settings.CLOUDFLARE_ACCOUNT_ID and settings.CLOUDFLARE_API_TOKEN):
        return None
    return CloudflareEmbedder(
        settings.CLOUDFLARE_ACCOUNT_ID, settings.CLOUDFLARE_API_TOKEN, settings.KNOWLEDGE_EMBEDDINGS_TIMEOUT,
    )
