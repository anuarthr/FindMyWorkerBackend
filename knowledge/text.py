"""
Text as the Spanish full-text search reads it.

People leave out the accents («garantia»), and PostgreSQL's Spanish stemmer gives
another root without them. So the accents go before stemming, on both sides, as
users/services/text_normalization.root() does for the workers' search. «-ción»
and «-sión» keep theirs: the stemmer needs it to recognise the ending, and in
Spanish it is always there.
"""
import re

ACUTE_TO_PLAIN = str.maketrans('áéíóú', 'aeiou')
ENDING = re.compile(r'(?<=\w)([cs])ion\b')


def searchable(text):
    return ENDING.sub(r'\1ión', text.lower().translate(ACUTE_TO_PLAIN))
