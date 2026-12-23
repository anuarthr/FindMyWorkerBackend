"""
How many tokens a request can spend, before sending it.

When a request arrives, Groq sets aside the prompt plus the output it expects,
at most max_completion_tokens, and gives back later what was not used. Seen on
2026-12-23 with prompts of 76 tokens: with 60 of output at most it set aside
the 60; with 2,000 it set aside 935, and half a second later the rest was back.
The gateway counts the maximum, so it can skip a model that still had room, but
it does not send a request that does not fit. Knowing the number beforehand
lets it pick a model with room, not find out with a 429.

It is an estimate from the length of the text. The exact count needs the
tokenizer of each model: another package, a vocabulary file to download when
the server starts, and memory the 512 MB instance does not have. The ledger
keeps the real count, which every answer brings.
"""
import json
import math

# Measured on the 65 recorded requests of the intake evaluation (tests/test_tokens.py
# repeats it): Spanish text, instructions and JSON schema together.
CHARS_PER_TOKEN = 3.8


def estimate_prompt_tokens(body):
    """Tokens of the messages, the tools and the answer schema of a chat completions body."""
    chars = 0
    for message in body.get('messages', ()):
        content = message.get('content')
        chars += len(content) if isinstance(content, str) else len(_json(content)) if content else 0
        if message.get('tool_calls'):
            chars += len(_json(message['tool_calls']))
    for part in ('tools', 'response_format'):
        if body.get(part):
            chars += len(_json(body[part]))
    return math.ceil(chars / CHARS_PER_TOKEN)


def reserved_tokens(body):
    """The most the request can spend: what the provider sets aside for it."""
    return estimate_prompt_tokens(body) + (body.get('max_completion_tokens') or 0)


def _json(value):
    return json.dumps(value, ensure_ascii=False)
