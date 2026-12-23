"""
Qué oficio nombra una palabra suelta, entera o a medio escribir: «plom», «plomeras» y
«plumbing» -> PLUMBER.

Lo usa la caja de la lista de trabajadores (?search=, users/filters.py), que pide la lista
otra vez con cada letra. detect_profession (trade_detection.py) no sirve ahí: lee frases ya
escritas y compara palabras enteras.

Una palabra nombra un oficio si es el principio de uno de sus nombres o si solo cambia en
género o número. No se compara por la raíz, como hace detect_profession, porque en la misma
caja se buscan personas: «Maestre» y «maestro» tienen la misma, y ese apellido traería a
todos los albañiles.

Los nombres salen de tres listas:

- ProfessionChoices en cada idioma de la web: lo que el cliente lee en la tarjeta.
- TRADE_WORDS, con las que la búsqueda semántica reconoce el oficio. Las de OTHER no:
  cerrajeros y jardineros comparten ese código, y «cerrajero» traería a los dos. Tampoco
  las cosas (THING_WORDS): «lavaplatos» traería a todos los plomeros. A unos y a otros los
  encuentra la biografía.
- ENGLISH_NAMES, lo que TRADE_WORDS dice en español y ProfessionChoices no trae en inglés.
"""
import re
from functools import lru_cache
from typing import Dict, FrozenSet, Set

from django.conf import settings
from django.utils import translation
from sklearn.feature_extraction.text import strip_accents_unicode

from users.models import WorkerProfile

from .trade_detection import CONNECTORS, NON_LETTERS, THING_WORDS, TRADE_WORDS

# Salen de los sinónimos en inglés del motor (SYNONYMS_EN), sin las cosas que también
# traen: «pipes», «furniture».
ENGLISH_NAMES = {
    'PLUMBER': ['plumbing'],
    'ELECTRICIAN': ['electrical', 'electricity'],
    'MASON': ['masonry', 'bricklayer', 'builder', 'construction'],
    'PAINTER': ['painting'],
    'CARPENTER': ['carpentry'],
}
# El final de género y número, en español y en inglés: plomer-as, pintor-es, plumber-s.
ENDING = re.compile(r'(?:[ao]s?|e?s)$')


def trades_named(word: str) -> Set[str]:
    """Los códigos de los oficios que nombra la palabra: «p» -> {PLUMBER, PAINTER}, «gas» -> set()."""
    written = _plain(word)
    # «gas» es una cosa, aunque «gasfiter» empiece igual.
    if not written or written in _things():
        return set()
    stem = ENDING.sub('', written)
    return {
        code for code, names in _names().items()
        if any(name.startswith(written) or ENDING.sub('', name) == stem for name in names)
    }


def _plain(word: str) -> str:
    return NON_LETTERS.sub('', strip_accents_unicode(word.lower()))


def _split(name: str) -> Set[str]:
    """Las palabras de un nombre: «maestro de obra» -> {maestro, obra}."""
    return {_plain(word) for word in name.split() if word.lower() not in CONNECTORS}


@lru_cache(maxsize=1)
def _names() -> Dict[str, Set[str]]:
    professions = WorkerProfile.ProfessionChoices
    names = {code: set() for code in professions.values}
    for language, _ in settings.LANGUAGES:
        with translation.override(language):
            for code, label in professions.choices:
                names[code] |= _split(str(label))
    for table in (TRADE_WORDS, ENGLISH_NAMES):
        for code, trade_names in table.items():
            if code != professions.OTHER:
                names[code].update(*map(_split, trade_names))
    return names


@lru_cache(maxsize=1)
def _things() -> FrozenSet[str]:
    return frozenset(_plain(thing) for things in THING_WORDS.values() for thing in things)
