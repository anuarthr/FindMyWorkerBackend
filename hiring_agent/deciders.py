"""
Who decides the agent's next step.

ToolCallingModel  a real model, through the same OpenAI-compatible API as
                  «Cuéntame qué pasa» (intake/providers.py).
RulesModel        no model at all: search for what the person wrote and propose
                  the best three. It is the answer when there is no provider,
                  and the baseline a real model has to beat.
"""
import json
import re

from intake.providers import OpenAICompatibleProvider, ProviderError
from intake.rules import interpret_with_rules
from mcp_server.untrusted import fold
from mcp_server.zones import ZONES
from orders.review_aspects.aspects import BAD, GOOD
from orders.review_aspects.rules import read

from .asked import Asked
from .loop import Reply, ToolCall
from .memory import CONTEXT_TOKENS
from .tools import (
    DESCRIPTION_MAX_CHARS,
    DESCRIPTION_MIN_CHARS,
    MAX_OPTIONS,
    PROPOSE,
    QUERY_MAX_CHARS,
    REVIEWS,
    SEARCH,
    is_shown,
)


# A sentence with its ending. The point of «4.5» does not end one.
_SENTENCE = re.compile(r'(?:[^.!?\n]|\.(?=\d))+[.!?\n]*')


class ToolCallingModel(OpenAICompatibleProvider):
    """Chat completions with tools: the model answers with calls or with text."""

    context_tokens = CONTEXT_TOKENS

    def reply(self, messages, tools):
        body = {
            'model': self.model,
            'messages': messages,
            'tools': tools,
            'tool_choice': 'auto',
            'temperature': self.temperature,
            'max_completion_tokens': self.max_completion_tokens,
        }
        if self.reasoning_effort:
            body['reasoning_effort'] = self.reasoning_effort
        payload = self.post(body)
        try:
            message = payload['choices'][0]['message']
            calls = tuple(
                ToolCall(call['id'], call['function']['name'], call['function']['arguments'])
                for call in message.get('tool_calls') or ()
            )
            text = message.get('content') or ''
        except (KeyError, IndexError, TypeError, AttributeError):
            raise ProviderError('bad_response', 'no message in the answer') from None
        usage = payload.get('usage') or {}
        return Reply(
            text=text,
            tool_calls=calls,
            model=payload.get('model') or self.model,
            prompt_tokens=int(usage.get('prompt_tokens') or 0),
            completion_tokens=int(usage.get('completion_tokens') or 0),
        )


class RulesModel:
    """
    Fixed steps: search and propose, with the reviews in between when the person
    asked for something only they tell; the word lists of orders/review_aspects
    say who meets it. It asks only when the text is too short.
    """

    def reply(self, messages, tools):
        texts = [message['content'] for message in messages if message['role'] == 'user']
        # Message by message, as the loop does: the proposal is checked against what it heard.
        said, asked, last = ' '.join(texts), Asked.of(texts), messages[-1]
        if len(said) < DESCRIPTION_MIN_CHARS:
            return Reply(text='Cuéntame un poco más: ¿qué hay que arreglar o hacer?')
        if last['role'] == 'user':
            return self._call(SEARCH, self._search(said, asked.minimum))
        workers = json.loads(last['content']).get('trabajadores', [])[:MAX_OPTIONS]
        if not workers:
            return Reply(text='No encontré a nadie para eso. Prueba a contarlo con otras palabras.')
        if asked.quality and 'resenas' not in workers[0]:
            return self._call(REVIEWS, {'trabajador_ids': [worker['trabajador_id'] for worker in workers]})
        return self._call(PROPOSE, {
            'descripcion': self._draft(messages) or said[:DESCRIPTION_MAX_CHARS],
            'opciones': [
                # An empty reason makes the code write the worker's facts (tools.build_proposal).
                {'trabajador_id': worker['trabajador_id'], 'razon': '', **self.verdict(worker, asked.quality)}
                for worker in workers
            ],
        })

    @staticmethod
    def verdict(worker, quality):
        """What the lists read in the reviews. One bad review weighs more than the good ones."""
        if not quality:
            return {}
        comments = [review['comentario'] for review in worker['resenas']]
        for label, meets in ((BAD, 'no'), (GOOD, 'si')):
            for comment in comments:
                if read(comment)[quality].label == label:
                    return {'cumple': meets, 'prueba': comment}
        return {'cumple': 'sin_datos'}

    @staticmethod
    def _draft(messages):
        """
        The job, in the person's words. Once they have seen options, what they ask is for the
        assistant, and not for the worker who will read it. Empty if nothing useful is left.
        """
        parts, seen = [], False
        for message in messages:
            if message['role'] == 'user':
                text = message['content']
                if seen:
                    text = ''.join(sentence for sentence in _SENTENCE.findall(text) if '?' not in sentence).strip()
                if text:
                    parts.append(text if text[-1] in '.!?…' else f'{text}.')
            elif is_shown(message):
                seen = True
        draft = ' '.join(parts)[:DESCRIPTION_MAX_CHARS]
        return draft if len(draft) >= DESCRIPTION_MIN_CHARS else ''

    @staticmethod
    def _search(said, minimum):
        plain = fold(said)
        profession = interpret_with_rules(said)['profession']
        zone = next((key for key, zone in ZONES.items() if fold(zone[2]).removeprefix('el ') in plain), None)
        return {
            'consulta': said[:QUERY_MAX_CHARS],
            'oficio': None if profession == 'OTHER' else profession,
            'zona': zone,
            'calificacion_minima': minimum,
        }

    @staticmethod
    def _call(name, arguments):
        return Reply(tool_calls=(ToolCall('rules', name, arguments),), model='rules')
