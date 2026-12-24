"""
The figures of a Spanish text, to check a sentence against the passages it cites.

A model that writes from a law gets the words right and, now and then, the number
wrong; and a wrong number is what does harm: «tres años» for «tres (3) meses». So a
sentence may only carry figures that its passages carry too:

- a number followed by a unit, with its unit («15 días», «50 %»), and with «hábiles»
  or «calendario» if the sentence says which days they are;
- the number of an article, a law, a numeral... as such: a 47 somewhere is not «artículo 47»;
- any other number, as a number.

Numbers count the same in digits and in words, as the laws write both: «quince (15)».
It only knows about figures. «El productor responde» for «el productor no responde»
has none and passes: that is for the evaluation to count (docs/KNOWLEDGE_RAG.md).
"""
import re
import unicodedata

WORDS = {
    'dos': 2, 'tres': 3, 'cuatro': 4, 'cinco': 5, 'seis': 6, 'siete': 7, 'ocho': 8, 'nueve': 9, 'diez': 10,
    'once': 11, 'doce': 12, 'trece': 13, 'catorce': 14, 'quince': 15, 'dieciseis': 16, 'diecisiete': 17,
    'dieciocho': 18, 'diecinueve': 19, 'veinte': 20, 'veintiun': 21, 'veintiuno': 21, 'veintiuna': 21,
    'veintidos': 22, 'veintitres': 23, 'veinticuatro': 24, 'veinticinco': 25, 'veintiseis': 26,
    'veintisiete': 27, 'veintiocho': 28, 'veintinueve': 29,
    'treinta': 30, 'cuarenta': 40, 'cincuenta': 50, 'sesenta': 60, 'setenta': 70, 'ochenta': 80, 'noventa': 90,
    'cien': 100, 'ciento': 100, 'doscientos': 200, 'trescientos': 300, 'cuatrocientos': 400, 'quinientos': 500,
    'seiscientos': 600, 'setecientos': 700, 'ochocientos': 800, 'novecientos': 900,
}
WORDS |= {word[:-2] + 'as': value for word, value in WORDS.items() if value >= 200}
THOUSAND = {'mil': 1_000, 'millon': 1_000_000, 'millones': 1_000_000}
# «un», «una» are articles unless what follows is measured in units.
ONE = frozenset({'un', 'una', 'uno'})
# Amounts without a number.
PARTS = frozenset({'mitad', 'doble', 'triple'})
PRICES = frozenset({'precio', 'valor', 'costo', 'tarifa'})  # «a mitad de precio»
UNITS = {
    'hora': 'hora', 'horas': 'hora', 'dia': 'dia', 'dias': 'dia', 'semana': 'semana', 'semanas': 'semana',
    'mes': 'mes', 'meses': 'mes', 'ano': 'ano', 'anos': 'ano', 'minuto': 'minuto', 'minutos': 'minuto',
    '%': '%', 'peso': 'peso', 'pesos': 'peso', 'salario': 'salario', 'salarios': 'salario',
    'estrella': 'estrella', 'estrellas': 'estrella',
}
DAYS = {'habil': 'habiles', 'habiles': 'habiles', 'calendario': 'calendario'}
LABELS = {
    'articulo': 'articulo', 'articulos': 'articulo', 'art': 'articulo', 'ley': 'ley', 'leyes': 'ley',
    'decreto': 'decreto', 'decretos': 'decreto', 'numeral': 'numeral', 'numerales': 'numeral',
    'inciso': 'inciso', 'incisos': 'inciso', 'paragrafo': 'paragrafo', 'paragrafos': 'paragrafo',
}
LIST_WORDS = frozenset({'y', 'e', 'o', 'u', 'a', 'al'})  # «artículos 42 y 43», «incisos 1 a 3»

_TOKENS = re.compile(r'\d{1,3}(?:\.\d{3})+(?!\d)|\d+(?:[.,]\d+)?|%|[^\W\d_]+')


def figures(text):
    """
    Every figure of a text, as a set of tuples:

    ('number', 15), ('unit', 15, 'dia'), ('days', 15, 'habiles'), ('label', 'articulo', 47), ('part', 'mitad').
    """
    tokens = _tokens(text)
    found = set()
    label = None
    for index, token in enumerate(tokens):
        if isinstance(token, str):
            if token in LABELS:
                label = LABELS[token]
            elif token in PARTS and not _halfway(tokens, index):
                found.add(('part', token))
            elif token in ONE and index + 1 < len(tokens) and tokens[index + 1] in UNITS:
                found |= {('number', 1), *_measured(1, tokens, index)}
            if token not in LABELS and token not in LIST_WORDS:
                label = None
            continue
        found.add(('number', token))
        if label:
            found.add(('label', label, token))
        found |= _measured(token, tokens, index)
    return found


def missing(sentence, sources):
    """The figures of a sentence that are in none of the texts it cites, sorted."""
    known = set().union(*(figures(source) for source in sources))
    return sorted(figures(sentence) - known, key=str)


def _halfway(tokens, index):
    """«A mitad del trabajo» says when, not how much; «a mitad de precio» and «la mitad» do say how much."""
    after = tokens[index + 1:index + 3]
    return (
        tokens[index] == 'mitad' and tokens[max(0, index - 1):index] == ['a']
        and after[:1] in (['de'], ['del']) and not PRICES.intersection(after)
    )


def _measured(number, tokens, index):
    """What a number counts, if the next word is a unit."""
    after = tokens[index + 1:index + 3]
    if not after or after[0] not in UNITS:
        return set()
    found = {('unit', number, UNITS[after[0]])}
    if len(after) == 2 and after[1] in DAYS:
        found.add(('days', number, DAYS[after[1]]))
    return found


def _tokens(text):
    """Words without accents and numbers as numbers, whether they came in digits or in words."""
    plain = unicodedata.normalize('NFKD', text.lower().replace('por ciento', '%'))
    plain = ''.join(char for char in plain if not unicodedata.combining(char))
    raw = _TOKENS.findall(plain)
    tokens, index = [], 0
    while index < len(raw):
        if raw[index][0].isdigit():
            tokens.append(_digits(raw[index]))
            index += 1
        elif raw[index] in WORDS or raw[index] in THOUSAND:
            number, index = _in_words(raw, index)
            tokens.append(number)
        else:
            tokens.append(raw[index])
            index += 1
    # «tres (3) meses» is one figure written twice.
    return [token for place, token in enumerate(tokens)
            if isinstance(token, str) or place + 1 == len(tokens) or tokens[place + 1] != token]


def _digits(written):
    if re.fullmatch(r'\d{1,3}(?:\.\d{3})+', written):
        return int(written.replace('.', ''))
    number = float(written.replace(',', '.'))
    return int(number) if number.is_integer() else number


def _in_words(raw, index):
    """«ciento ochenta y cinco», «dos mil»: the number that starts at index, and where it ends."""
    total, group, last = 0, 0, None
    while index < len(raw):
        word = raw[index]
        if word in THOUSAND:
            total += (group or 1) * THOUSAND[word]
            group, last = 0, None
        elif word in WORDS and (last is None or WORDS[word] < _step(last)):
            last = WORDS[word]
            group += last
        elif (
            word == 'y' and last is not None and 30 <= last <= 90
            and index + 1 < len(raw) and (raw[index + 1] in ONE or WORDS.get(raw[index + 1], 10) < 10)
        ):
            index += 1
            group += WORDS.get(raw[index], 1)
            last = 1
        else:
            break
        index += 1
    return total + group, index


def _step(value):
    """What can still be added after a word: tens after hundreds. «dos tres» are two numbers."""
    return 100 if value >= 100 else 0
