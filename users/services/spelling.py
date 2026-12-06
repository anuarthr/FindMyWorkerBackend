"""
Faltas de ortografía en las consultas de búsqueda.

Quien busca un trabajador escribe deprisa y desde el teléfono: «electrisista»,
«labar el tanque», «cambiarr la llave». TF-IDF solo cuenta las palabras que conoce,
así que una falta en la palabra clave dejaba la búsqueda sin ella. Antes de
preprocesar la consulta, cada palabra que el índice no conoce se cambia por la más
parecida de las que sí conoce:

1. No se tocan las palabras conocidas (de las biografías, de los sinónimos o de las
   palabras de oficio, o con la raíz de una de ellas: «instalar» si una biografía
   dice «instalación»), las stopwords ni las de menos de cuatro letras.
2. Por cómo suena (phonetic_key): «electrisista» suena como «electricista». Si hay
   varias palabras del vocabulario con el mismo sonido, gana la de más biografías.
3. Por ediciones (borrar, añadir o cambiar una letra, o trasponer dos), solo en
   palabras de cinco letras o más:
   - palabras del vocabulario a una edición, o a dos si la palabra tiene nueve
     letras o más;
   - formas a una edición cuya raíz está en el índice aunque la forma exacta no
     aparezca en ninguna biografía («labar» -> «lavar», porque una dice «lavado»).
     Solo valen las que borran una letra, trasponen dos o no cambian cómo suena la
     palabra: con cualquier cambio salían palabras inventadas que compartían raíz
     con otra («mober» -> «moher», por «moho»).
   Gana la de menos ediciones, después la que suena igual que la palabra escrita y
   después la que tiene la raíz de más biografías.

Sin un diccionario de español, una palabra bien escrita que no sale en ninguna
biografía puede cambiarse por otra («seguido» -> «segundo»). Por eso la API
devuelve las correcciones junto a los resultados. La medición está en
docs/RECOMMENDATION_ARCHITECTURE.md (§4.5).
"""
import re
import string
from collections import Counter
from typing import Dict, Iterable, Set, Tuple

from sklearn.feature_extraction.text import strip_accents_unicode

from users.services.text_normalization import index_tokens, root, singularize

# Lo mismo que conserva preprocess_text: letras del español y espacios.
NON_LETTERS = re.compile(r'[^a-záéíóúñü\s]')
# Las formas se comparan sin tildes ni eñes (strip_accents_unicode), así que no
# hacen falta más letras para generarlas.
LETTERS = string.ascii_lowercase


def phonetic_key(word: str) -> str:
    """
    Cómo suena una palabra en español, para comparar palabras que se escriben
    distinto y suenan igual: «electrisista» y «electricista», «labar» y «lavar»,
    «yave» y «llave», «aregla» y «arregla».

    Quita las tildes y la h muda, y junta las letras que suenan igual: c/qu/k ante
    a, o, u; c/s/z; g/j ante e, i; b/v; ll/y. Las letras repetidas cuentan una vez.
    """
    key = strip_accents_unicode(word.lower())
    key = key.replace('ch', '\x01').replace('h', '').replace('qu', 'k')
    key = re.sub(r'gu(?=[ei])', '\x02', key)
    key = re.sub(r'g(?=[ei])', 'j', key).replace('\x02', 'g')
    key = re.sub(r'c(?=[ei])', 's', key).replace('c', 'k').replace('\x01', 'ch')
    key = key.replace('z', 's').replace('v', 'b').replace('ll', 'y')
    key = re.sub(r'y(?![aeiou])', 'i', key)
    return re.sub(r'(.)\1+', r'\1', key)


def edit_distance(a: str, b: str, max_distance: int) -> int:
    """
    Cuántas ediciones llevan de a a b: borrar, añadir o cambiar una letra, o
    trasponer dos seguidas (distancia de Damerau-Levenshtein restringida, OSA).

    Deja de contar en cuanto pasa de max_distance y entonces devuelve
    max_distance + 1.
    """
    if abs(len(a) - len(b)) > max_distance:
        return max_distance + 1
    before, previous = None, list(range(len(b) + 1))
    for i in range(1, len(a) + 1):
        current = [i] + [0] * len(b)
        for j in range(1, len(b) + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            value = min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + cost)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                value = min(value, before[j - 2] + 1)
            current[j] = value
        if min(current) > max_distance:
            return max_distance + 1
        before, previous = previous, current
    return previous[len(b)]


def single_edits(word: str) -> Set[str]:
    """Todas las formas a una edición de word (sin tildes)."""
    splits = [(word[:i], word[i:]) for i in range(len(word) + 1)]
    return set(
        [left + right[1:] for left, right in splits if right]
        + [left + right[1] + right[0] + right[2:] for left, right in splits if len(right) > 1]
        + [left + letter + right[1:] for left, right in splits if right for letter in LETTERS]
        + [left + letter + right for left, right in splits for letter in LETTERS]
    )


def _form_root(word: str) -> str:
    # Sin pasar por la caché de root(): las formas que se prueban son en su mayoría
    # inventadas y la llenarían de entradas que no se vuelven a pedir.
    return root.__wrapped__(singularize(word))


class SpellingCorrector:
    """
    Corrige las palabras de una consulta con el vocabulario del índice.

    Se construye con los textos ya preprocesados del corpus de TF-IDF y se guarda
    en la caché junto al modelo.

    Example:
        >>> corrector = SpellingCorrector(['electricista instalación cableado'])
        >>> corrector.correct('Electrisista para el cableado')
        ('electricista para el cableado', {'electrisista': 'electricista'})
    """

    MIN_LENGTH = 4  # las palabras más cortas no se corrigen
    MIN_EDIT_LENGTH = 5  # por ediciones, desde cinco letras
    LONG_WORD_LENGTH = 9  # desde nueve letras, hasta dos ediciones en el vocabulario

    def __init__(
        self,
        documents: Iterable[str],
        extra_words: Iterable[str] = (),
        stopwords: Iterable[str] = (),
    ):
        """
        Args:
            documents: textos del corpus ya preprocesados (uno por trabajador)
            extra_words: otras palabras que también cuentan como conocidas
                (sinónimos y palabras de oficio del motor)
            stopwords: palabras que se dejan como están
        """
        self.stopwords = frozenset(stopwords)
        # En cuántas biografías sale cada palabra y cada raíz.
        self.document_frequency = Counter()
        self.root_frequency = Counter()
        for text in documents:
            self.document_frequency.update(set(text.split()))
            self.root_frequency.update(set(index_tokens(text)))
        for word in extra_words:
            self.document_frequency.setdefault(word, 0)
        self.known_roots = {root(singularize(word)) for word in self.document_frequency}
        self.by_sound = {}
        self.by_length = {}
        for word in self.document_frequency:
            self.by_sound.setdefault(phonetic_key(word), []).append(word)
            plain = strip_accents_unicode(word)
            self.by_length.setdefault(len(plain), []).append((plain, word))

    def known(self, word: str) -> bool:
        """Si el índice conoce la palabra, tal cual o por su raíz."""
        return (
            word in self.stopwords
            or word in self.document_frequency
            or root(singularize(word)) in self.known_roots
        )

    def correct_word(self, word: str) -> str:
        """La palabra corregida (en minúsculas), o la misma si no hay corrección."""
        if len(word) < self.MIN_LENGTH or self.known(word):
            return word
        singular = singularize(word)
        same_sound = self.by_sound.get(phonetic_key(singular))
        if same_sound:
            return min(same_sound, key=lambda w: (-self.document_frequency[w], w))

        plain = strip_accents_unicode(singular)
        if len(plain) < self.MIN_EDIT_LENGTH:
            return word
        limit = 2 if len(plain) >= self.LONG_WORD_LENGTH else 1
        found = []
        for length in range(len(plain) - limit, len(plain) + limit + 1):
            for other, candidate in self.by_length.get(length, ()):
                distance = edit_distance(plain, other, limit)
                if distance <= limit:
                    found.append((distance, candidate))
        found += [(1, form) for form in self._near_forms(word) if self._known_form(form)]
        if not found:
            return word
        sound = phonetic_key(singular)
        return min(
            found,
            key=lambda item: (
                item[0],
                phonetic_key(singularize(item[1])) != sound,
                -self.root_frequency[_form_root(item[1])],
                item[1],
            ),
        )[1]

    def correct(self, text: str) -> Tuple[str, Dict[str, str]]:
        """
        El texto en minúsculas, solo con letras y con cada palabra corregida.

        Returns:
            (texto corregido, {palabra escrita: corrección})
        """
        words, corrections = [], {}
        for word in NON_LETTERS.sub(' ', text.lower()).split():
            fixed = self.correct_word(word)
            if fixed != word:
                corrections[word] = fixed
            words.append(fixed)
        return ' '.join(words), corrections

    def _near_forms(self, word: str) -> Set[str]:
        # Formas a una edición que borran una letra, trasponen dos o suenan igual.
        bare = strip_accents_unicode(word)
        sound = phonetic_key(singularize(word))
        forms = {bare[:i] + bare[i + 1:] for i in range(len(bare))}
        forms |= {bare[:i] + bare[i + 1] + bare[i] + bare[i + 2:] for i in range(len(bare) - 1)}
        forms |= {form for form in single_edits(bare) if phonetic_key(singularize(form)) == sound}
        forms.discard(bare)
        return forms

    def _known_form(self, form: str) -> bool:
        return form in self.document_frequency or _form_root(form) in self.root_frequency
