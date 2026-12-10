"""
Personal data out of a description before it leaves the server.

Only what patterns recognise well: e-mail addresses, links, phone numbers,
identity numbers and street addresses with their numbers. Names are not
detected (that would need a model of its own): the prompt asks the model not
to repeat them, and the intake log never stores the text.
"""
import re

PLACEHOLDERS = {
    'email': '[correo]',
    'link': '[enlace]',
    'phone': '[teléfono]',
    'address': '[dirección]',
    'number': '[número]',
}

# Applied in this order: an e-mail address contains something that looks like
# a link, and a phone number is also a long run of digits.
PATTERNS = (
    ('email', re.compile(r'[\w.+-]+@[\w-]+(?:\.[\w-]+)+')),
    ('link', re.compile(r'(?:https?://|www\.)\S+', re.IGNORECASE)),
    # Bare domains, lowercase only: «la cocina.Me gustaría» is a missing space, not a link.
    ('link', re.compile(r'\b[\w-]+\.(?:com|co|net|org|info|xyz|io|app)(?:\.[a-z]{2})?\b(?:/\S*)?')),
    # Colombian mobiles (3xx) and landlines (60x), with or without +57.
    ('phone', re.compile(
        r'(?<!\d)(?:\+?57[\s.-]?)?(?:3\d{2}|60\d)[\s.-]?\d{3}[\s.-]?\d{4}(?!\d)'
    )),
    # «calle 15 # 3-20», «Cra. 5 No. 12-34», «Mz 3 casa 12». A street alone
    # («la calle 22») stays: it does not point at a house.
    ('address', re.compile(
        r'\b(?:calle|cll?|carrera|cra|kra?|cr|avenida|av|diagonal|dg|transversal|tv)\.?\s*'
        r'\d+\s*[a-z]?(?:\s*bis)?\s*'
        r'(?:#|n[°º.]|no\.?|nro\.?|n[uú]mero)\s*'
        r'\d+\s*[a-z]?(?:\s*-\s*\d+)?'
        r'|\b(?:manzana|mz)\.?\s*\d+\s*[a-z]?\s*(?:casa|cs|lote|lt)\.?\s*\d+',
        re.IGNORECASE,
    )),
    # Identity numbers written with dots (1.082.345.678), but not prices
    # ($1.500.000, 1.500.000 pesos).
    ('number', re.compile(
        r'(?<![\d$])(?<!\d[.,])(?<!\$\s)\d{1,3}(?:\.\d{3}){2,3}(?!\d|[.,]\d)'
        r'(?!\s*(?:pesos|cop|mil|millones))',
        re.IGNORECASE,
    )),
    # Any other run of 7 or more digits: identity, account or phone numbers.
    ('number', re.compile(r'(?<![\d$])(?<!\d[.,])\d{7,}(?!\d|[.,]\d)')),
)


def redact(text):
    """Return the text with personal data replaced, and how many of each kind."""
    counts = {}
    for kind, pattern in PATTERNS:
        text, found = pattern.subn(PLACEHOLDERS[kind], text)
        if found:
            counts[kind] = counts.get(kind, 0) + found
    return text, counts
