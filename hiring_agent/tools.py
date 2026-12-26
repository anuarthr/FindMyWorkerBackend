"""
What the agent can do, and the checks every call passes before it counts.

Three tools: search, read the reviews of some workers, and propose. The first two only
read; the third ends the turn. None creates an order, so there is nothing for
a confused or manipulated model to call.

The model writes the arguments, so they are input like any other: parse()
checks them here, whatever the provider promises about following the schema.
A proposal is checked against what the tools returned in this conversation:

- only workers the search returned, so an invented id goes nowhere;
- only workers who can take an order (verified, with an hourly rate);
- a reason that gives a number the worker's data does not have, or says
  «la más barata» of someone who is not, is replaced with the facts, because
  the person decides with it;
- when the person asked for something only the reviews tell (asked.py), the
  model reads them, says who meets it and copies the words that show it. The
  code checks that the words are in a review and puts first who meets it. If
  the word lists of orders/review_aspects read something else there, the
  proposal goes back once, and the model may change its mind or insist;
- when nobody reaches the rating asked for, or the model says that nobody
  meets the rest, the proposal says so.

An error message is written for the model: it says what to change.
"""
import json
import re
from dataclasses import dataclass, field

from intake.privacy import redact
from intake.schema import PROFESSIONS
from mcp_server.untrusted import clean, display_name, fold, untrusted
from mcp_server.zones import ZONES
from orders.review_aspects.aspects import BAD, NONE
from orders.review_aspects.rules import read

from .asked import MEANING, Asked
from .plain import plain

SEARCH = 'buscar_trabajadores'
REVIEWS = 'ver_resenas_trabajadores'
PROPOSE = 'proponer_opciones'

# What each trade covers, for the model. A short form of the list in intake/prompts.py.
TRADES = (
    'El oficio que resuelve el problema, solo si está claro. '
    'PLUMBER: fugas, tubos, desagües, sanitarios y grifería. '
    'ELECTRICIAN: luz, tacos, cortos, enchufes y lámparas. '
    'MASON: paredes, pisos, enchapes, techos y sus goteras. '
    'PAINTER: pintura, fachadas y resanes. '
    'CARPENTER: puertas, clósets y muebles de madera. '
    'OTHER: cerrajería, jardinería, aseo, aires acondicionados, electrodomésticos y lo demás.'
)
# Does the worker meet what the person asked for? In the order they are shown.
MEETS = ('si', 'sin_datos', 'no')
NO_RESULTS = 'Sin resultados: prueba sin zona, sin mínimo o con otras palabras.'
QUERY_MAX_CHARS = 120
MAX_OPTIONS = 3
REASON_MAX_CHARS = 200
# The limits of the order's description in the MCP server (mcp_server/server.py).
DESCRIPTION_MIN_CHARS = 10
DESCRIPTION_MAX_CHARS = 500
BIO_MAX_CHARS = 200
COMMENT_MAX_CHARS = 300
QUOTE_MIN_CHARS = 6
# How the message of a second look starts, for who has to tell it from a mistake (gateway.py).
LOOK_AGAIN = 'Lee otra vez las reseñas antes de proponer: '


class ToolInputError(ValueError):
    """The call cannot run; the message tells the model what to change, and the code, the trace."""

    def __init__(self, message, code='bad_arguments'):
        super().__init__(message)
        self.code = code


class SecondLook(ToolInputError):
    """Nothing is wrong with the call: the model has to read some reviews again before it counts."""


@dataclass(frozen=True)
class Worker:
    """What a toolbox knows of a worker. bio and the names were written by that person."""

    id: int
    first_name: str
    last_name: str
    profession: str
    verified: bool
    rating: float | None = None
    hourly_rate: float | None = None
    years: int | None = None
    distance_km: float | None = None
    bio: str = ''
    # An invented account of the demo. It is for the person: the model does not read it.
    is_demo: bool = False

    @property
    def name(self):
        return display_name(self.first_name, self.last_name, f'Trabajador #{self.id}')

    @property
    def can_take_orders(self):
        # The same two conditions as ServiceOrderSerializer.validate_worker.
        return self.verified and bool(self.hourly_rate) and self.hourly_rate > 0


@dataclass(frozen=True)
class Review:
    rating: int
    comment: str


@dataclass(frozen=True)
class Option:
    worker: Worker
    reason: str
    # False when the model's reason had a wrong number or comparison and was replaced.
    reason_kept: bool = True
    meets: str = ''  # one of MEETS when the person asked for a quality
    review: str = ''  # the review that shows it, as the model read it, and not only the words it copied


@dataclass(frozen=True)
class Proposal:
    description: str
    options: tuple[Option, ...]
    notice: str = ''  # what the person asked for and nobody meets
    quality: str = ''  # what they asked for that only the reviews tell (asked.py): meets speaks of it


@dataclass
class Evidence:
    """What the tools have returned in this conversation: the only basis for a proposal."""

    workers: dict = field(default_factory=dict)  # id -> Worker
    reviews: dict = field(default_factory=dict)  # id -> list of Review
    last_found: list = field(default_factory=list)  # ids of the last search with results
    questioned: set = field(default_factory=set)  # (worker id, quality) already sent back for a second look


def _function(name, description, properties, required):
    return {
        'type': 'function',
        'function': {
            'name': name,
            'description': description,
            'parameters': {
                'type': 'object',
                'properties': properties,
                'required': required,
                'additionalProperties': False,
            },
        },
    }


TOOLS = [
    _function(
        SEARCH,
        'Busca trabajadores verificados en Santa Marta según lo que la persona necesita. '
        'Devuelve hasta cinco, con calificación, tarifa y experiencia.',
        {
            'consulta': {'type': 'string', 'description': 'El problema o el trabajo, en pocas palabras'},
            'oficio': {'type': 'string', 'enum': list(PROFESSIONS), 'description': TRADES},
            'zona': {'type': 'string', 'enum': list(ZONES), 'description': 'Solo si la persona dijo dónde'},
            'calificacion_minima': {
                'type': 'number', 'description': 'De 0 a 5. Solo si la persona pidió un mínimo',
            },
        },
        ['consulta'],
    ),
    _function(
        REVIEWS,
        f'Lee las reseñas de hasta {MAX_OPTIONS} trabajadores que devolvió la búsqueda, en una sola llamada.',
        {'trabajador_ids': {'type': 'array', 'items': {'type': 'integer'}}},
        ['trabajador_ids'],
    ),
    _function(
        PROPOSE,
        'Le muestra a la persona de una a tres opciones y el borrador de su solicitud. Termina tu turno. '
        'No crea nada: la persona elige y confirma en la aplicación.',
        {
            'descripcion': {
                'type': 'string',
                'description': 'Qué hay que hacer, con lo que contó la persona. Es lo que leería el trabajador',
            },
            'opciones': {
                'type': 'array',
                'description': 'De la mejor a la peor',
                'items': {
                    'type': 'object',
                    'properties': {
                        'trabajador_id': {'type': 'integer'},
                        'razon': {
                            'type': 'string',
                            'description': 'Por qué encaja, solo con datos que devolvieron las herramientas',
                        },
                        'cumple': {
                            'type': 'string', 'enum': list(MEETS),
                            'description': 'Solo si la persona pidió puntualidad, limpieza, buen trato u honradez: '
                                           'qué dicen de eso sus reseñas',
                        },
                        'prueba': {
                            'type': 'string',
                            'description': 'Con cumple si o no: palabras copiadas de la reseña que lo dice',
                        },
                    },
                    'required': ['trabajador_id', 'razon'],
                    'additionalProperties': False,
                },
            },
        },
        ['descripcion', 'opciones'],
    ),
]
_PARAMETERS = {tool['function']['name']: tool['function']['parameters'] for tool in TOOLS}


def parse(name, arguments):
    """The arguments of a call, checked and cleaned, or ToolInputError."""
    if name not in _PARAMETERS:
        raise ToolInputError(f'No existe la herramienta {clean(name, 40)}. Usa: {", ".join(_PARAMETERS)}.', 'unknown_tool')
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments or '{}')
        except ValueError:
            raise ToolInputError('Los argumentos no son un JSON válido.') from None
    if not isinstance(arguments, dict):
        raise ToolInputError('Los argumentos deben ser un objeto JSON.')
    # Some models write null for an optional argument they leave out.
    arguments = {key: value for key, value in arguments.items() if value is not None}
    extra = sorted(set(arguments) - set(_PARAMETERS[name]['properties']))
    if extra:
        raise ToolInputError(f'Sobran argumentos: {clean(", ".join(extra), 80)}.')
    missing = [key for key in _PARAMETERS[name]['required'] if key not in arguments]
    if missing:
        raise ToolInputError(f'Faltan argumentos: {", ".join(missing)}.')
    return _PARSERS[name](arguments)


def _parse_search(arguments):
    query = _text(arguments['consulta'], 'consulta', QUERY_MAX_CHARS)
    if not query:
        raise ToolInputError('consulta está vacía: escribe qué necesita la persona.')
    minimum = arguments.get('calificacion_minima')
    if minimum is not None:
        if isinstance(minimum, bool) or not isinstance(minimum, (int, float)) or not 0 <= minimum <= 5:
            raise ToolInputError('calificacion_minima debe ser un número de 0 a 5.')
        minimum = float(minimum)
    return {
        'consulta': query,
        'oficio': _choice(arguments.get('oficio'), 'oficio', PROFESSIONS),
        'zona': _choice(arguments.get('zona'), 'zona', ZONES),
        'calificacion_minima': minimum,
    }


def _parse_reviews(arguments):
    ids = arguments['trabajador_ids']
    if not isinstance(ids, list) or not 1 <= len(ids) <= MAX_OPTIONS:
        raise ToolInputError(f'trabajador_ids debe tener de 1 a {MAX_OPTIONS} números de la búsqueda.')
    return {'trabajador_ids': list(dict.fromkeys(_worker_id(value) for value in ids))}


_OPTION_KEYS = {'trabajador_id', 'razon', 'cumple', 'prueba'}


def _parse_proposal(arguments):
    description = plain(redact(_string(arguments['descripcion'], 'descripcion'))[0])
    description = clean(description, DESCRIPTION_MAX_CHARS)
    if len(description) < DESCRIPTION_MIN_CHARS:
        raise ToolInputError(f'descripcion debe tener al menos {DESCRIPTION_MIN_CHARS} caracteres.')
    options = arguments['opciones']
    if not isinstance(options, list) or not 1 <= len(options) <= MAX_OPTIONS:
        raise ToolInputError(f'opciones debe tener de 1 a {MAX_OPTIONS} trabajadores.')
    parsed = []
    for option in options:
        if not isinstance(option, dict) or not {'trabajador_id', 'razon'} <= set(option) <= _OPTION_KEYS:
            raise ToolInputError('Cada opción lleva trabajador_id y razon, y a veces cumple y prueba. Nada más.')
        parsed.append({
            'trabajador_id': _worker_id(option['trabajador_id']),
            'razon': _text(option['razon'], 'razon', REASON_MAX_CHARS),
            'cumple': _choice(option.get('cumple'), 'cumple', MEETS),
            'prueba': _text(option.get('prueba') or '', 'prueba', COMMENT_MAX_CHARS),
        })
    if len({option['trabajador_id'] for option in parsed}) != len(parsed):
        raise ToolInputError('Hay un trabajador repetido en opciones.')
    return {'descripcion': description, 'opciones': parsed}


_PARSERS = {SEARCH: _parse_search, REVIEWS: _parse_reviews, PROPOSE: _parse_proposal}


def _string(value, name):
    if not isinstance(value, str):
        raise ToolInputError(f'{name} debe ser un texto.')
    return value


def _text(value, name, limit):
    return clean(redact(_string(value, name))[0], limit)


def _choice(value, name, allowed):
    # Some models send '' for an optional argument they leave out.
    if value is None or value == '':
        return None
    if not isinstance(value, str) or value not in allowed:
        raise ToolInputError(f'{name} no es válido. Usa uno de: {", ".join(allowed)}, o no lo mandes.')
    return value


def _worker_id(value):
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ToolInputError('trabajador_id debe ser el número que devolvió la búsqueda.')
    return value


def build_proposal(arguments, evidence, asked=None, second_look=True):
    """
    A proposal out of parsed arguments, or ToolInputError if the evidence does
    not back it. second_look is False when the model has no step left to answer.
    """
    asked = asked or Asked()
    chosen, notices = [], []
    for option in arguments['opciones']:
        worker = known_worker(option['trabajador_id'], evidence)
        if not worker.can_take_orders:
            raise ToolInputError(
                f'El trabajador {worker.id} no puede recibir solicitudes todavía. Propón a otro de la búsqueda.',
                'cannot_take_orders',
            )
        chosen.append((worker, option))
    if asked.minimum is not None:
        chosen, notice = _apply_minimum(chosen, evidence, asked.minimum)
        notices.append(notice)
    verdicts = {}
    if asked.quality:
        verdicts = _read_verdicts(chosen, evidence, asked.quality)
        if second_look:
            _ask_again(verdicts, evidence, asked.quality)
        chosen.sort(key=lambda item: MEETS.index(verdicts[item[0].id][0]))  # stable: the model's order inside
        if not any(meets == 'si' for meets, _ in verdicts.values()):
            notices.append(f'No encontré reseñas que confirmen {asked.quality} en estas opciones.')
    return Proposal(
        arguments['descripcion'], options_shown(chosen, evidence, verdicts), ' '.join(filter(None, notices)),
        asked.quality,
    )


def options_shown(chosen, evidence, verdicts):
    """
    The options as the person sees them: the reason the model gave, only if the data back it.

    chosen: (worker, what the model wrote of them), in order. verdicts: id -> (meets, review).
    """
    workers, options = [worker for worker, _ in chosen], []
    for worker, written in chosen:
        reason = plain(written['razon'], evidence.workers)
        kept = (
            bool(reason) and is_grounded(reason, worker, evidence.reviews.get(worker.id))
            and compares_well(reason, worker, workers)
        )
        meets, review = verdicts.get(worker.id, ('', ''))
        options.append(Option(worker, reason if kept else facts_line(worker), kept, meets, review))
    return tuple(options)


def _apply_minimum(chosen, evidence, minimum):
    """Only who reaches the rating the person asked for or, if nobody does, everybody and a notice."""
    reach = [item for item in chosen if (item[0].rating or 0) >= minimum]
    if reach:
        return reach, ''
    stars = f'{minimum:g}'.replace('.', ',')
    # Somebody of that search may have closed their account since (memory.catch_up).
    found = [evidence.workers[worker_id] for worker_id in evidence.last_found if worker_id in evidence.workers]
    better = [
        str(worker.id) for worker in found if worker.can_take_orders and (worker.rating or 0) >= minimum
    ]
    if better:
        raise ToolInputError(
            f'La persona pidió {stars} estrellas o más y {", ".join(better)} sí llegan. Propón a esos.',
            'better_rated_left_out',
        )
    notice = f'Nadie de los que encontré llega a {stars} estrellas.'
    best = max((worker.rating or 0 for worker, _ in chosen), default=0)
    if best:
        notice += f' El mejor calificado de estas opciones tiene {best:.1f}.'.replace('.', ',', 1)
    return chosen, notice


def _read_verdicts(chosen, evidence, quality):
    """id -> (meets, the review that shows it), as the model judged and the reviews back."""
    unread = [str(worker.id) for worker, _ in chosen if worker.id not in evidence.reviews]
    if unread:
        raise ToolInputError(
            f'La persona pidió {quality}: lee antes las reseñas de {", ".join(unread)} con {REVIEWS}.',
            'reviews_not_read',
        )
    verdicts = {}
    for worker, option in chosen:
        meets, review = option.get('cumple'), ''
        if meets is None:
            raise ToolInputError(
                f'La persona pidió {quality}: manda cumple (si, no o sin_datos) en cada opción, según sus reseñas.',
                'verdict_missing',
            )
        if meets != 'sin_datos':
            review = quoted_review(option.get('prueba', ''), evidence.reviews[worker.id])
            if not review:
                raise ToolInputError(
                    f'prueba del trabajador {worker.id} no está en sus reseñas: copia las palabras tal cual, '
                    'o manda cumple sin_datos.',
                    'quote_not_in_reviews',
                )
        verdicts[worker.id] = (meets, review)
    return verdicts


def _ask_again(verdicts, evidence, quality):
    """
    Raises SecondLook, once for each worker, when the word lists read something
    else in the reviews: a complaint about a worker who «meets» what was asked, a
    copied review that does not speak of it, or one that does and was left out.

    An alarm, not a judge. The lists miss almost half of what reviews say
    (docs/HIRING_AGENT.md), so whatever the model answers next stands. For the
    same reason a «no» is not questioned: half of the right ones would be.
    """
    doubts = []
    for worker_id, (meets, review) in verdicts.items():
        labels = {read(_comment(other))[quality].label for other in evidence.reviews[worker_id]}
        doubt = ''
        if meets == 'si' and BAD in labels:
            doubt = f'una reseña de {worker_id} parece decir lo contrario'
        elif meets == 'si' and read(review)[quality].label == NONE:
            doubt = f'la reseña que copiaste de {worker_id} no parece hablar de eso'
        elif meets == 'sin_datos' and labels - {NONE}:
            doubt = f'una reseña de {worker_id} parece hablar de eso'
        if doubt and (worker_id, quality) not in evidence.questioned:
            evidence.questioned.add((worker_id, quality))
            doubts.append(doubt)
    if doubts:
        # Without the text of the reviews: here it would read as said by the application.
        raise SecondLook(
            f'{LOOK_AGAIN}{"; ".join(doubts)}. {MEANING[quality]} '
            'Si una reseña no lo dice claramente, manda sin_datos. '
            f'Después llama otra vez a {PROPOSE}, con la misma propuesta si era correcta.',
            'second_look',
        )


def _comment(review):
    """A review as the model reads it."""
    return untrusted(review.comment, COMMENT_MAX_CHARS).text


def quoted_review(quote, reviews):
    """The review that has those words, as the model read it. Empty if none has them."""
    words = _only_words(quote)
    if len(words) < QUOTE_MIN_CHARS:
        return ''
    return next((_comment(review) for review in reviews if words in _only_words(review.comment)), '')


def _only_words(text):
    return ' '.join(re.findall(r'[a-z0-9]+', fold(text)))


def is_shown(message):
    """Whether a message of the log is the result of a proposal that the person saw."""
    return message['role'] == 'tool' and 'ok' in json.loads(message['content'])


def known_worker(worker_id, evidence):
    worker = evidence.workers.get(worker_id)
    if worker is None:
        raise ToolInputError(
            f'El trabajador {worker_id} no salió en ninguna búsqueda de esta conversación. '
            f'Usa un trabajador_id que haya devuelto {SEARCH}.',
            'worker_not_found',
        )
    return worker


# 45.000, 45,000 or 45 000: the three ways a model writes thousands.
_THOUSANDS = r'\d{1,3}(?:[.,\s]\d{3})+'
_NUMBER = re.compile(rf'{_THOUSANDS}(?!\d)|\d+(?:[.,]\d+)*')


def is_grounded(reason, worker, reviews=None):
    """
    Every number in the reason is one of the worker's own.

    Numbers are what a person compares and what can be checked without another
    model. «Buen trabajo» is not checked.
    """
    facts = [worker.rating, worker.hourly_rate, worker.years, worker.distance_km]
    if reviews:
        facts += [len(reviews), *(review.rating for review in reviews)]
    facts = [float(fact) for fact in facts if fact is not None]
    return all(
        any(abs(reading - fact) < 0.051 for reading in _readings(number) for fact in facts)
        for number in _NUMBER.findall(reason)
    )


# What a reason may say of a worker against the others, and who can say it.
_COMPARISONS = [
    (re.compile(pattern), attribute, best) for pattern, attribute, best in (
        (r'mas (?:barat|economic|baj[oa] (?:tarifa|precio))|(?:tarifa|precio) mas baj', 'hourly_rate', min),
        (r'menor (?:tarifa|precio)|cobra menos', 'hourly_rate', min),
        (r'mas car[oa]\b|(?:tarifa|precio) mas alt|mayor (?:tarifa|precio)', 'hourly_rate', max),
        (r'mejor (?:calific|puntu)|mayor (?:calific|puntu)|(?:calificacion|puntuacion) mas alta', 'rating', max),
        (r'(?:mas|mayor) experiencia|mas experimentad|mas anos', 'years', max),
        (r'(?:menos|menor) experiencia', 'years', min),
        (r'mas cerca|menor distancia', 'distance_km', min),
    )
]


def compares_well(reason, worker, shown):
    """«La más barata» only of who is, among the options the person sees. A tie counts."""
    said = fold(reason)
    for pattern, attribute, best in _COMPARISONS:
        if pattern.search(said):
            values = [value for value in (getattr(other, attribute) for other in shown) if value is not None]
            if not values or getattr(worker, attribute) != best(values):
                return False
    return True


def _readings(number):
    """«4,8» is 4.8 and «45.000» is 45000 in Colombia; a model may write either the other way."""
    readings = []
    if re.fullmatch(_THOUSANDS, number):
        readings.append(float(re.sub(r'[.,\s]', '', number)))
    if re.fullmatch(r'\d+(?:[.,]\d+)?', number):
        readings.append(float(number.replace(',', '.')))
    return readings


def facts_line(worker):
    parts = []
    if worker.rating is not None:
        parts.append(f'calificación {worker.rating:.1f}'.replace('.', ','))
    if worker.hourly_rate:
        parts.append(f'{worker.hourly_rate:,.0f} pesos por hora'.replace(',', '.'))
    if worker.years is not None:
        parts.append('1 año de experiencia' if worker.years == 1 else f'{worker.years} años de experiencia')
    if worker.distance_km is not None:
        parts.append(f'a {worker.distance_km:.1f} km'.replace('.', ','))
    line = ', '.join(parts)
    return f'{line[:1].upper()}{line[1:]}.' if line else 'Sin datos todavía.'


def workers_for_model(workers, quality=''):
    """
    The search result as the model reads it: names shortened, bios cleaned or
    withheld, and without the workers nobody can hire yet.
    """
    workers = [worker for worker in workers if worker.can_take_orders]
    note = NO_RESULTS if not workers else quality and (
        f'La persona pidió {quality}, y eso solo está en las reseñas: léelas con {REVIEWS} antes de proponer, '
        f'y manda cumple y prueba en cada opción. {MEANING[quality]} Si ninguna reseña lo dice, manda sin_datos.'
    )
    return {
        'trabajadores': [
            {
                'trabajador_id': worker.id,
                'nombre': worker.name,
                'oficio': worker.profession,
                'calificacion': worker.rating,
                'tarifa_por_hora_cop': worker.hourly_rate,
                'anios_experiencia': worker.years,
                'distancia_km': worker.distance_km,
                'bio': untrusted(worker.bio, BIO_MAX_CHARS).text,
            }
            for worker in workers
        ],
        **({'nota': note} if note else {}),
    }


def reviews_for_model(worker, reviews):
    return {
        'trabajador_id': worker.id,
        'total': len(reviews),
        'resenas': [
            {'calificacion': review.rating, 'comentario': _comment(review)}
            for review in reviews
        ],
    }
