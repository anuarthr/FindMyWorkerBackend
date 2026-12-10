"""
Qué oficio pide un texto, por sus palabras: «se me tapó el lavaplatos» -> PLUMBER.

Lo usa la búsqueda (RecommendationEngine._detect_profession: el peso de oficio del
híbrido y el filtro del fallback). Lee lo que escribió la persona, no la consulta
preprocesada: los sinónimos que añade preprocess_text son para TF-IDF, y «baño» trae
«sanitario», que haría de plomería cualquier búsqueda de baño.

Cada oficio tiene dos listas de palabras:

- TRADE_WORDS: el oficio, nombrado («plomero», «carpintería») o por un trabajo que
  solo hace él («pintar», «impermeabilizar»). Pesan más que las cosas: «barnizar las
  puertas de madera» es trabajo de pintor aunque la puerta y la madera sean de
  carpintero. Se comparan por la raíz (text_normalization.root), para que cuenten
  todas las formas: «pintarlas», «pintando», «eléctrica».
- THING_WORDS: las cosas, sus partes y sus problemas («lavaplatos», «breaker»,
  «gotera»). Se comparan por la palabra en singular y sin tildes, porque la raíz
  juntaría «puerta» con «puerto», «calentador» con «calentar» o «podar» con «poder».

Las palabras se comparan enteras: «fuga» no casa dentro de «centrifuga», ni «mueble»
dentro de «inmueble». Una expresión de varias palabras («polo a tierra») casa
cuando salen seguidas, sin contar artículos ni preposiciones.

Gana el oficio con más palabras de la primera lista; si ninguno las tiene o empatan,
el que tenga más de la segunda entre los empatados. OTHER reúne oficios que la app no
tiene como categoría propia (cerrajería, aire acondicionado, jardinería...): si gana,
o si empatan dos, no se detecta ninguno.

La medición de esta detección está en docs/RECOMMENDATION_ARCHITECTURE.md (§4.6).
"""
import re
from functools import lru_cache
from typing import Dict, Iterable, Optional, Tuple

from sklearn.feature_extraction.text import strip_accents_unicode

from .text_normalization import root, singularize

TRADE_WORDS = {
    'PLUMBER': [
        'plomero', 'plomería', 'fontanero', 'fontanería', 'gasfiter', 'hidráulico',
        'destapar',
    ],
    'ELECTRICIAN': ['electricista', 'electricidad', 'eléctrico'],
    'MASON': [
        'albañil', 'albañilería', 'maestro de obra', 'mampostería', 'construcción',
        'remodelar', 'remodelación', 'impermeabilizar', 'impermeabilización', 'enchapar',
        'demoler', 'demolición',
    ],
    'PAINTER': ['pintor', 'pintura', 'pintar', 'barniz', 'barnizar'],
    'CARPENTER': ['carpintero', 'carpintería', 'ebanista', 'ebanistería'],
    'OTHER': ['cerrajero', 'cerrajería', 'jardinero', 'jardinería', 'fumigar', 'fumigación'],
}

THING_WORDS = {
    'PLUMBER': [
        'tubería', 'tubo', 'cañería', 'fuga', 'lavaplatos', 'lavamanos', 'lavadero',
        'sanitario', 'inodoro', 'ducha', 'grifería', 'grifo', 'desagüe', 'sifón',
        'tanque', 'calentador', 'gas', 'llave de paso', 'punto de agua', 'pozo séptico',
        'trampa de grasa',
    ],
    'ELECTRICIAN': [
        'luz', 'breaker', 'taco', 'enchufe', 'tomacorriente', 'interruptor', 'cable',
        'cableado', 'cortocircuito', 'chispa', 'voltaje', 'bombillo', 'bombilla',
        'lámpara', 'reflector', 'ventilador', 'timbre', 'citófono', 'polo a tierra',
        'retie', 'panel solar', 'cámara de seguridad',
    ],
    'MASON': [
        'muro', 'ladrillo', 'pañete', 'repello', 'revoque', 'grieta', 'fisura',
        'cemento', 'concreto', 'mortero', 'baldosa', 'cerámica', 'porcelanato',
        'adoquín', 'gotera', 'teja', 'tejado', 'cielo raso', 'cielorraso', 'drywall',
        'andén', 'llueve', 'lluvia',
    ],
    'PAINTER': [
        'mural', 'estuco', 'textura', 'texturizado', 'graniplast', 'vinilo', 'esmalte',
        'anticorrosivo',
    ],
    'CARPENTER': [
        'madera', 'mueble', 'clóset', 'puerta', 'bisagra', 'comején', 'gabinete',
        'cajón', 'cocina integral', 'repisa', 'estante', 'entrepaño', 'deck', 'melamina',
        'tríplex',
    ],
    'OTHER': [
        'chapa', 'cerradura', 'candado', 'aire', 'minisplit', 'refrigeración', 'vidrio',
        'aluminio', 'soldadura', 'césped', 'pasto', 'poda', 'podar', 'cucaracha', 'plaga',
    ],
}

# Se saltan al buscar expresiones: «polo a tierra» casa con «polo tierra».
CONNECTORS = frozenset({
    'a', 'al', 'con', 'de', 'del', 'el', 'en', 'la', 'las', 'lo', 'los', 'o', 'para',
    'por', 'un', 'una', 'y',
})
NON_LETTERS = re.compile(r'[^a-z]+')


def detect_profession(text: str) -> Optional[str]:
    """
    El oficio que pide el texto (PLUMBER, ELECTRICIAN, MASON, PAINTER o CARPENTER), o
    None si no nombra ninguno, si empatan dos o si es de otro oficio (OTHER).
    """
    words = _words(text)
    if not words:
        return None
    roots = tuple(root(word) for word in words)
    candidates = list(TRADE_WORDS)
    for sequence, table in ((roots, _trade_roots()), (words, _thing_words())):
        counts = {code: _count(sequence, table[code]) for code in candidates}
        best = max(counts.values())
        if best:
            candidates = [code for code, count in counts.items() if count == best]
            if len(candidates) == 1:
                return None if candidates[0] == 'OTHER' else candidates[0]
    return None


def vocabulary() -> set:
    """Todas las palabras de las dos listas, una a una («polo a tierra» -> polo, a, tierra)."""
    words = set()
    for table in (TRADE_WORDS, THING_WORDS):
        for keywords in table.values():
            for keyword in keywords:
                words.update(keyword.split())
    return words


def _words(text: str) -> Tuple[str, ...]:
    """Las palabras del texto en minúsculas, sin tildes, en singular y sin conectores."""
    plain = strip_accents_unicode(text.lower())
    return tuple(
        singularize(word) for word in NON_LETTERS.sub(' ', plain).split()
        if word not in CONNECTORS
    )


def _count(sequence: Tuple[str, ...], keywords: Iterable[Tuple[str, ...]]) -> int:
    """Cuántas de las palabras clave salen en la secuencia (cada una cuenta una vez)."""
    return sum(1 for keyword in keywords if _contains(sequence, keyword))


def _contains(sequence: Tuple[str, ...], keyword: Tuple[str, ...]) -> bool:
    size = len(keyword)
    return any(sequence[i:i + size] == keyword for i in range(len(sequence) - size + 1))


@lru_cache(maxsize=1)
def _trade_roots() -> Dict[str, Tuple[Tuple[str, ...], ...]]:
    # Se calcula la primera vez: root() carga NLTK, que tarda en importarse.
    return {
        code: tuple(tuple(root(word) for word in _words(keyword)) for keyword in keywords)
        for code, keywords in TRADE_WORDS.items()
    }


@lru_cache(maxsize=1)
def _thing_words() -> Dict[str, Tuple[Tuple[str, ...], ...]]:
    return {
        code: tuple(_words(keyword) for keyword in keywords)
        for code, keywords in THING_WORDS.items()
    }
