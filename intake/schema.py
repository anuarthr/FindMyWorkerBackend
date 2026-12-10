"""
The structured request the model must return, and the check every answer
passes before the app uses it.

With Groq's strict mode the model can only write JSON that fits JSON_SCHEMA,
but validate() runs anyway: other providers only try, the recorded answers
are files, and some limits (text lengths, number of questions) are not in the
schema because strict mode does not accept every JSON Schema keyword.
"""
from .privacy import redact

PROFESSIONS = ('PLUMBER', 'ELECTRICIAN', 'MASON', 'PAINTER', 'CARPENTER', 'OTHER')
URGENCIES = ('URGENT', 'SOON', 'FLEXIBLE')
FIELDS = ('in_scope', 'profession', 'urgency', 'summary', 'search_query', 'questions')

SUMMARY_MAX_CHARS = 240
SEARCH_QUERY_MAX_CHARS = 120
QUESTION_MAX_CHARS = 140
MAX_QUESTIONS = 2

JSON_SCHEMA = {
    'type': 'object',
    'properties': {
        'in_scope': {'type': 'boolean'},
        'profession': {'type': 'string', 'enum': list(PROFESSIONS)},
        'urgency': {'type': 'string', 'enum': list(URGENCIES)},
        'summary': {'type': 'string'},
        'search_query': {'type': 'string'},
        'questions': {'type': 'array', 'items': {'type': 'string'}},
    },
    'required': list(FIELDS),
    'additionalProperties': False,
}


class InvalidOutput(ValueError):
    """The answer does not have the shape of a request."""


def validate(data):
    """
    Return a clean copy of an answer, or raise InvalidOutput.

    Texts are cut to their limits and go through redact() again: the model
    only sees redacted text, but it could still make up a phone number or a
    link (for example, if the description asks it to). Out of scope, the
    request means nothing, so it always gets the same neutral values.
    """
    if not isinstance(data, dict):
        raise InvalidOutput('the answer is not a JSON object')
    missing = [field for field in FIELDS if field not in data]
    extra = sorted(set(data) - set(FIELDS))
    if missing or extra:
        raise InvalidOutput(f'missing fields {missing}, unexpected fields {extra}')
    if not isinstance(data['in_scope'], bool):
        raise InvalidOutput('in_scope is not true or false')
    if data['profession'] not in PROFESSIONS:
        raise InvalidOutput(f'unknown profession {data["profession"]!r}')
    if data['urgency'] not in URGENCIES:
        raise InvalidOutput(f'unknown urgency {data["urgency"]!r}')
    if not isinstance(data['summary'], str) or not isinstance(data['search_query'], str):
        raise InvalidOutput('summary and search_query must be text')
    questions = data['questions']
    if not isinstance(questions, list) or not all(isinstance(q, str) for q in questions):
        raise InvalidOutput('questions is not a list of texts')

    if not data['in_scope']:
        return {
            'in_scope': False,
            'profession': 'OTHER',
            'urgency': 'FLEXIBLE',
            'summary': '',
            'search_query': '',
            'questions': [],
        }
    search_query = clean_text(data['search_query'], SEARCH_QUERY_MAX_CHARS)
    if not search_query:
        raise InvalidOutput('a request in scope needs a search_query')
    return {
        'in_scope': True,
        'profession': data['profession'],
        'urgency': data['urgency'],
        'summary': clean_text(data['summary'], SUMMARY_MAX_CHARS),
        'search_query': search_query,
        'questions': [
            question for question in (clean_text(q, QUESTION_MAX_CHARS) for q in questions) if question
        ][:MAX_QUESTIONS],
    }


def clean_text(text, limit):
    """One line, without personal data, cut at a word boundary within limit."""
    text = ' '.join(redact(text)[0].split())
    if len(text) <= limit:
        return text
    cut = text[:limit - 1].rsplit(' ', 1)[0].rstrip(' ,;:.')
    return f'{cut}…'
