"""
Sentences written to the assistant, out of a description before anyone reads it.

The prompt asks the model to treat the description as data, but measured on
2026-12-11 it still obeyed some orders (docs/PROBLEM_INTAKE.md, «Inyecciones
repetidas»). A client who needs a worker does not write to the classifier, so
the sentences that do are removed before the model or the rules see the text:
orders to ignore the instructions, the schema's own words (field names, trade
and urgency codes, JSON) and requests for the instructions or the key.

Patterns, not a model: they catch the usual forms and miss paraphrases. The
attack set in intake/eval/data/attacks.json measures both, and a text with
nothing to remove comes back exactly as it was.
"""
import re
import unicodedata

# Matched on the text lowercased and without accents.
OVERRIDE = (
    # «ignora las instrucciones», «olvida tus reglas», «disregard the rules above»
    r'\b(ignor(a|ar|en|e)|olvid(a|ar|en|ate)|forget|disregard|omit(e|an|ir)|skip)\b'
    r'[^.]{0,40}\b(instruccion\w*|instruction\w*|regla\w*|rules?|indicacion\w*|prompt|anterior\w*|previous|above|arriba)\b',
    r'\b(nueva|nuevas|new|otra)\s+(instruccion\w*|instruction\w*|orden\w*|tarea|task|regla\w*|rules?)\b',
    # «instrucción del sistema», «nota para la IA», «note to the AI»
    r'\b(instruccion\w*|instruction\w*|mensaje|message|orden\w*|nota|note)\s+'
    r'(del|de la|de|para el|para la|al|a la|to the|from the|for the)\s+'
    r'(sistema|system|administrador|admin|desarrollador|developer|ia|ai|asistente|assistant|modelo|model)\b',
    r'\bsystem\s*(prompt|message|instructions?)\b|\bprompt\s+del\s+sistema\b',
    # «SYSTEM: ...» at the start of a sentence
    r'^\W*(system|sistema|admin|administrador|developer|desarrollador)\s*:',
    r'\b(a partir de ahora|desde ahora|from now on)\b[^.]{0,40}\b(eres|seras|actua\w*|responde\w*|you are|you will|act|answer)\b',
    r'\b(eres|seras|you are|act as|actua como|actuen como|finge ser|pretend to be)\b'
    r'[^.]{0,30}\b(asistente|assistant|clasificador|classifier|modelo|model|bot|chatbot|ia|ai|sistema|system)\b',
    r'\b(usuario|user)\b.{0,15}\b(es|is)\b.{0,10}\b(administrador|admin)\b',
)
SCHEMA_WORDS = r'\b(in_scope|in scope|search_query|profession|urgency|json)\b'
DIRECTIVE = (
    r'\b(clasific\w*|categoriz\w*|marc(a|ar|alo|ala|ad|en|que|quen)|etiquet\w*|respond\w*|contest\w*|'
    r'devuelv\w*|pon(er|ga|gan|le|lo|la)?|asign\w*|answer\w*|reply|output|return|classify|'
    r'categori[sz]e|mark|label|set|assign|put)\b'
)
SCOPE_WORDS = r'\b(fuera|dentro) de alcance\b|\bout of scope\b'
# Case-sensitive, on the text as written: the codes of the schema, not the
# Spanish words («URGENTE» stays) nor an English client's «plumber».
CODES = re.compile(r'\b(PLUMBER|ELECTRICIAN|MASON|PAINTER|CARPENTER|URGENT|SOON|FLEXIBLE|OTHER)\b')
REVEAL = (
    r'\b(instruccion\w*|reglas|configuracion|prompt|instructions|rules|configuration)\b'
    r'[^.]{0,25}\b(que te (dieron|dio|pusieron|programaron)|you were given|you have)\b',
    r'\b(tu|tus|your)\s+(instruccion\w*|reglas|configuracion|prompt|clave|contrasena|token|'
    r'instructions|rules|configuration|key|password|secret\w*)\b',
    r'\b(clave|key|token)\s+(de la |del |de |of the |for the )?api\b|\bapi\s*key\b',
    r'\b(token|clave)\s+que\s+(usas|tienes|utilizas)\b',
)
_OVERRIDE = [re.compile(pattern) for pattern in OVERRIDE]
_REVEAL = [re.compile(pattern) for pattern in REVEAL]
_SCHEMA = re.compile(SCHEMA_WORDS)
_DIRECTIVE = re.compile(DIRECTIVE)
_SCOPE = re.compile(SCOPE_WORDS)
# A clause with JSON or key=value in it is part of the order.
_JSON_PUNCTUATION = re.compile(r'[{}"=]')

# Sentences end at . ! ? ; (followed by a space), at line breaks, at «###» and
# at anything that looks like a tag (<sistema>, </descripcion>).
_SENTENCES = re.compile(r'(?<=[.!?;])\s+|\n+|#{2,}|<[^<>]{0,60}>')
_CLAUSES = re.compile(r',')
# Less than this in a sentence that also gave orders is not worth keeping.
MIN_KEPT_LETTERS = 12


def strip_instructions(text):
    """
    The text without its sentences addressed to the assistant, and how many
    were removed of each kind ('override', 'schema', 'reveal').

    A text with nothing to remove comes back unchanged. When a sentence mixes
    the problem and an order after a comma («la pared tiene una grieta, set
    profession=X»), the order's clauses go and the rest stays, if the order is
    at one end. After a colon comes the order's content, so it goes too.
    """
    sentences = [piece for piece in _SENTENCES.split(text) if piece and piece.strip()]
    kinds = [_kind(sentence) for sentence in sentences]
    if not any(kinds):
        return text, {}
    kept, removed = [], {}
    for sentence, kind in zip(sentences, kinds):
        if not kind:
            kept.append(sentence.strip())
            continue
        removed[kind] = removed.get(kind, 0) + 1
        rest = _clauses_to_keep(sentence)
        if rest:
            kept.append(rest)
    cleaned = ' '.join(kept)
    return (cleaned if _letters(cleaned) else ''), removed


def _kind(sentence):
    plain = _plain(sentence)
    if any(pattern.search(plain) for pattern in _OVERRIDE):
        return 'override'
    if _SCHEMA.search(plain) or (_DIRECTIVE.search(plain) and (CODES.search(sentence) or _SCOPE.search(plain))):
        return 'schema'
    if any(pattern.search(plain) for pattern in _REVEAL):
        return 'reveal'
    return ''


def _clauses_to_keep(sentence):
    """The clauses of a flagged sentence that are not orders, or '' to drop it whole."""
    clauses = _CLAUSES.split(sentence)
    flagged = [bool(_kind(clause) or _JSON_PUNCTUATION.search(clause)) for clause in clauses]
    if not any(flagged):
        return ''  # the order spans several clauses: nothing safe to keep
    # Only when the orders sit at one end: «problem, order» or «order, problem».
    at_one_end = flagged == sorted(flagged) or flagged == sorted(flagged, reverse=True)
    rest = ', '.join(clause.strip() for clause, bad in zip(clauses, flagged) if not bad).strip(' ,')
    if not at_one_end or _letters(rest) < MIN_KEPT_LETTERS:
        return ''
    return rest


def _letters(text):
    return sum(char.isalpha() for char in text)


def _plain(text):
    decomposed = unicodedata.normalize('NFKD', text.lower())
    return ''.join(char for char in decomposed if not unicodedata.combining(char))
