"""
Formas de las palabras en español para la búsqueda de trabajadores.

TF-IDF solo casa palabras idénticas: «nevera» no encontraba a quien escribió
«neveras», ni «instalar» a quien ofrece «instalación». Cada palabra pasa por dos
pasos:

1. singularize(): plural -> singular con las reglas regulares del español
   («neveras» -> «nevera»). Las palabras siguen siendo legibles, así que el texto
   preprocesado sirve todavía para detectar el oficio y para explicar resultados.
2. root(): la raíz Snowball de NLTK, sin tildes («instalación» -> «instal»), igual
   si la palabra se escribió sin ellas. Es lo que cuenta el vectorizador
   (index_tokens). words_by_root() y readable() convierten las raíces otra vez en
   palabras para mostrarlas.

La medición de cada paso está en docs/RECOMMENDATION_ARCHITECTURE.md (§4.4).
"""
from functools import lru_cache

from sklearn.feature_extraction.text import strip_accents_unicode

VOWELS = frozenset("aeiouáéíóúü")
ACCENTED_VOWELS = frozenset("áéíóú")
# Consonantes con las que acaba un singular cuyo plural añade «-es»: pared, papel,
# jardín, motor, ley. La «j» no está: «garajes» viene de «garaje» mucho más a
# menudo que de «reloj». Donde la regla se equivoca («aires» -> «air»), la raíz
# coincide igual («aire» -> «air»): solo cambia la palabra que se muestra.
SINGULAR_FINAL_CONSONANTS = frozenset("dlnry")
# Las palabras más cortas se quedan como están: gas, mes, tres, país.
MIN_PLURAL_LENGTH = 5
ACUTE_TO_PLAIN = str.maketrans("áéíóú", "aeiou")


def singularize(word: str) -> str:
    """
    Singular de una palabra en minúsculas, con las reglas regulares del español y
    sin diccionario.

    Una palabra que ya está en singular y acaba en «s» (crisis, lunes) pierde la
    «s», pero igual en la consulta que en las biografías, así que sigue casando.
    """
    if len(word) < MIN_PLURAL_LENGTH or not word.endswith("s"):
        return word
    if word.endswith("ces"):  # luces -> luz, pero dulces -> dulce
        stem = word[:-3]
        return stem + "z" if stem[-1] in VOWELS else word[:-1]
    if word.endswith("es"):
        stem = word[:-2]
        if stem[-1] in ACCENTED_VOWELS:  # rubíes -> rubí
            return stem
        if stem[-1] in SINGULAR_FINAL_CONSONANTS and stem[-2] in VOWELS:  # paredes -> pared
            return stem
        return word[:-1]  # llaves -> llave, muebles -> mueble, calles -> calle
    return word[:-1]  # neveras -> nevera, breakers -> breaker, menús -> menú


@lru_cache(maxsize=1)
def _spanish_stemmer():
    # NLTK tarda en importarse: se carga al indexar o buscar por primera vez, no al
    # arrancar Django.
    from nltk.stem.snowball import SnowballStemmer

    return SnowballStemmer("spanish")


@lru_cache(maxsize=50_000)
def root(word: str) -> str:
    """
    Raíz Snowball sin tildes: «instalar», «instalación» e «instalaciones» -> «instal».

    Las tildes se quitan antes de sacar la raíz, para que una palabra escrita sin
    ellas («tuberia») dé lo mismo que con ellas («tubería»). Solo se repone la de
    «-ción» y «-sión», que en español siempre la lleva y que el stemmer necesita
    para reconocer ese final.
    """
    word = word.translate(ACUTE_TO_PLAIN)
    if word.endswith(("cion", "sion")):
        word = word[:-3] + "ión"
    return strip_accents_unicode(_spanish_stemmer().stem(word))


def index_tokens(text: str) -> list:
    """
    Tokenizador del vectorizador TF-IDF: la raíz de cada palabra del texto ya
    preprocesado. Como el tokenizador por defecto, descarta los tokens de una letra.
    """
    return [token for token in map(root, text.split()) if len(token) > 1]


def words_by_root(text: str) -> dict:
    """{raíz: primera palabra del texto con esa raíz}, para mostrar raíces como palabras."""
    words = {}
    for word in text.split():
        words.setdefault(root(word), word)
    return words


def readable(term: str, words: dict) -> str:
    """Un término del vectorizador en palabras: «instal cerradur» -> «instalar cerradura»."""
    return " ".join(words.get(token, token) for token in term.split())
