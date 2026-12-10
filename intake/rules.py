"""
The answer without a model: what the platform already knew before IA-02.

The trade comes from the search engine's own detection
(users/services/trade_detection.py: whole words, the trade named or the
things it works on) and the urgency from a few common words. It answers
whenever the model cannot, and it is the baseline of the evaluation.
"""
import unicodedata

# Someone who says there is no hurry is not urgent, even if they write «urgente».
NO_HURRY = ('no es urgente', 'no hay afan', 'sin afan', 'sin prisa', 'cuando pueda', 'con calma')
URGENT_WORDS = (
    'urgente', 'urgencia', 'emergencia', 'ya mismo', 'hoy mismo',
    'inund', 'chispa', 'quemado', 'olor a gas',
)
FLEXIBLE_WORDS = ('cotiz', 'presupuesto', 'cuanto cobra', 'cuanto vale', 'remodel', 'instalar', 'me gustaria')


def interpret_with_rules(description):
    """A request with the shape of schema.validate(); it still has to pass through it."""
    # Imported here: it loads scikit-learn, which only the web server needs.
    from users.services.trade_detection import detect_profession

    plain = _plain(description)
    profession = detect_profession(description) or 'OTHER'
    if any(words in plain for words in NO_HURRY):
        urgency = 'FLEXIBLE'
    elif any(word in plain for word in URGENT_WORDS):
        urgency = 'URGENT'
    elif any(word in plain for word in FLEXIBLE_WORDS):
        urgency = 'FLEXIBLE'
    else:
        urgency = 'SOON'
    return {
        # Rules cannot tell a greeting from a problem: any text is a request.
        'in_scope': bool(plain.strip()),
        'profession': profession,
        'urgency': urgency,
        'summary': description,
        'search_query': description,
        'questions': [],
    }


def _plain(text):
    decomposed = unicodedata.normalize('NFKD', text.lower())
    return ''.join(char for char in decomposed if not unicodedata.combining(char))
