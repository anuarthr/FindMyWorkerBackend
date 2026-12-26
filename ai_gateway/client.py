"""
One POST to an OpenAI-compatible API, and every way it can fail as a ProviderError.

The HTTP client is the standard library's: one POST per call does not justify
a new dependency in the image.
"""
import http.client
import json
import urllib.error
import urllib.request
from dataclasses import dataclass


class ProviderError(Exception):
    """
    There is no usable answer. reason goes to the logs:

    rate_limited, timeout, unreachable, http_error (with its status) and
    bad_response (not JSON, or without an answer) are the provider's;
    invalid_output, an answer the feature cannot use. The gateway adds its own
    when there was nobody to ask (gateway.NoAnswer).

    rule: which one of the feature an invalid_output breaks, if it has a name. The
    detail can repeat the answer, so it stays in the log, and the trace gets the code.
    """

    def __init__(self, reason, detail='', retry_after=None, status=None, rule=''):
        super().__init__(f'{reason}: {detail}' if detail else reason)
        self.reason = reason
        self.retry_after = retry_after
        self.status = status
        self.rule = rule

    @property
    def code(self):
        return self.rule or self.reason


@dataclass(frozen=True)
class Reply:
    payload: object  # the decoded JSON
    # Requests left today by the provider's own count, when it says so. It also
    # sees the calls of anyone else with the same key.
    remaining_requests: int | None = None


def post_chat(base_url, api_key, body, timeout):
    """The provider's answer to a chat completions body, or ProviderError."""
    request = urllib.request.Request(
        f'{base_url.rstrip("/")}/chat/completions',
        data=json.dumps(body).encode('utf-8'),
        headers={
            'Authorization': f'Bearer {api_key}',
            'Content-Type': 'application/json',
            'User-Agent': 'ai-gateway/1.0',
        },
        method='POST',
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            remaining = _whole(response.headers.get('x-ratelimit-remaining-requests'))
            return Reply(
                json.loads(response.read().decode('utf-8')), None if remaining is None else max(0, remaining),
            )
    except urllib.error.HTTPError as error:
        if error.code == 429:
            retry_after = _whole(error.headers.get('retry-after') if error.headers else None)
            raise ProviderError(
                'rate_limited', retry_after=None if retry_after is None else max(1, retry_after), status=429,
            ) from None
        raise ProviderError('http_error', str(error.code), status=error.code) from None
    except TimeoutError:
        raise ProviderError('timeout') from None
    except urllib.error.URLError as error:
        if isinstance(error.reason, TimeoutError):
            raise ProviderError('timeout') from None
        raise ProviderError('unreachable', str(error.reason)) from None
    except (OSError, http.client.HTTPException) as error:
        raise ProviderError('unreachable', str(error)) from None
    except ValueError:  # UnicodeDecodeError is one too
        raise ProviderError('bad_response', 'the body is not JSON') from None


def message_json(payload):
    """The JSON object inside the message of a chat completion, or ProviderError."""
    try:
        return json.loads(payload['choices'][0]['message']['content'])
    except (KeyError, IndexError, TypeError, ValueError):
        raise ProviderError('bad_response', 'no JSON answer in the message') from None


def usage(payload):
    """Input and output tokens the provider says it charged; zeros when it does not say."""
    counts = payload.get('usage') if isinstance(payload, dict) else None
    counts = counts if isinstance(counts, dict) else {}
    # The answer comes from outside: anything but a count must not break the request that paid for it.
    return tuple(
        value if isinstance(value := counts.get(name), int) and value > 0 else 0
        for name in ('prompt_tokens', 'completion_tokens')
    )


def _whole(value):
    try:
        return int(float(value))
    except (TypeError, ValueError, OverflowError):
        return None
