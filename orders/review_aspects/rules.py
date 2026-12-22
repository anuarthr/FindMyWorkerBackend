"""
The word lists the model has to beat: which words speak well or badly of each
aspect, with negation. Written and corrected looking at data/train.json only.

Each cue is a pattern over the text without accents or capital letters. A
negation up to NEGATION_WORDS words before it, in the same clause, turns it
around: «nunca llegó tarde» speaks well. A cue that carries its own negation
(«no vino») is taken as it is.

An aspect has two lists. The second one only counts when nothing of the first
is there: «recogió la basura» speaks well, though «basura» alone does not.
A sentence about somebody else («el vecino fue grosero») says nothing.
"""
import re

from mcp_server.untrusted import fold

from .aspects import ASPECTS, BAD, GOOD, NONE, overall, reading, split_sentences

NEGATION_WORDS = 5
NEGATIONS = {'no', 'nunca', 'jamas', 'ni', 'sin', 'nada', 'tampoco', 'ningun', 'ninguna', 'nadie', 'cero'}
NOT_NEGATIONS = re.compile(r'\b(?:no solo|sin embargo|sin falta|sin duda)\b')

_CUES = {
    'puntualidad': [
        {
            GOOD: r'\bpuntual|\bcumplid[oa]s?\b|\ba tiempo\b|\btempran|\ben punto\b|\ba la hora\b'
                  r'|\bcumpl\w+ (?:con )?(?:la hora|la cita|las? fechas?|los? horarios?|los \w+ dias)'
                  r'|\bantes de (?:lo acordado|la hora|tiempo)|\bantes del plazo|\b(?:un dia|minutos) antes'
                  r'|\bdentro del (?:plazo|horario)|\ben (?:la fecha|el plazo)\b|\bel dia que (?:era|dijo)'
                  r'|\brespeta\w* (?:la hora|los horarios)|\btiempos de entrega|\bllego cuando dijo|\bllega cuando dice',
            BAD: r'(?<!\bla )\btarde\b|\btardisimo|\btardanza|\bimpuntual|\bincumpl|\bplantad[oa]\b'
                 r'|\besperando|\besperarlo\b|\blo espere\b|\bse (?:me )?(?:demor|atras|retras)\w+|\bdemoras?\b'
                 r'|\bretrasos?\b|\bcancel(?:o|aron)\b|\b(?:me|nos) (?:ha )?qued(?:o|ado) mal\b|\bfuera de tiempo'
                 r'|\b(?:horas?|dias?|semanas?|mes|meses) (?:despues de|tarde)\b|\bdespues de la hora|\bal otro dia\b'
                 r'|\bse alargo\b|\brogarle\b|\bcorrer la cita\b|\bfalto\b'
                 r'|\b(?:no|nunca|jamas) (?:vino|aparecio|se presento|llego\b(?! tarde| a))',
        },
    ],
    'limpieza': [
        {
            GOOD: r'\blimpi[oa]s?\b|(?<!que )(?<!para )\blimpiar\b|\bbarri(?:o|do|eron)\b|\btrape(?:o|aron)\b'
                  r'|\brecog(?:io|ida|ieron)\b|\basead[oa]\b|\bordenad[oa]\b|\borganizad[oa]\b|\bpulcr|\ben orden\b'
                  r'|\bcuidados[oa]\b|\b(?:cubri|tapo|protegi|empapel)\w* (?:\w+ ){0,2}(?:piso|muebles|sofa|piscina)'
                  r'|\bse llev(?:o|aron) (?:\w+ ){0,2}(?:escombros|basura|ramas|sobrantes|desechos)|\ben su sitio\b'
                  r'|\bbrillante\b|\bdespejad[oa]\b|\btrapo\b|\bescoba\b|\bno quedo ni un[ao]?\b',
            BAD: r'\bsuci[oa]s?\b|\bensuci|\breguer|\bmugr|\bcochin|\bchiquero|\basco\b|\bdesord|\bregad[oa]s?\b'
                 r'|\brego\b|\btirad[oa]s?\b|\bsalpic|\bpegajos|\bmanch(?:o|as?|ad[oa]s?)\b|\barrumad'
                 r'|\b(?:toco|hubo que|tuve que) (?:limpiar|barrer|trapear|lavar|contratar)',
        },
        {
            BAD: r'\bpolvo\b|\bbasura\b|\bescombros\b|\bgrasa\b|\baserrin\b|\bbarro\b|\bmezcla\b|\bgotas\b'
                 r'|\bdesechos\b|\bdesperdicios\b|\brastro\b',
        },
    ],
    'buen trato': [
        {
            GOOD: r'\bamab|\brespetuos|\brespeto\b(?! (?:el|la|los|las|lo)\b)|(?<!perdio la )\bpacien|\batent[oa]\b'
                  r'|\bquerid[oa]\b|\bcordial|\beducad[oa]\b|\bdecente|\bgentil|\bcarino|\bsonrisa|\bcaballero'
                  r'|\bsimpatic|\bservicial|\bcon calma\b|\bun amor\b|\bbuen(?:a|os)? (?:trato|atencion|disposicion)'
                  r'|\btrato excelente|\b(?:trata|trato|porto) (?:muy )?bien\b|\bpidio (?:disculpas|perdon)'
                  r'|\bsaluda\b|\bda gusto hablar\b',
            BAD: r'\bgroser|\bmaleducad|\bmalgeniad|\bmalacaros|\bmal (?:trato|genio|tono|caracter)\b'
                 r'|\bmalas? (?:cara|caras|manera|gana|actitud|palabra)\b|\bactitud pesima|\bgenio tan\b'
                 r'|\bgrito\b|\bgrita\b|\binsult|\birrespet|\bfalta de respeto|\bantipatic|\bprepotente|\baltaner'
                 r'|\bburl|\bagresiv|\bpatan\b|\batarban|\bcortante|\bvulgar|\bmal gusto|\bsec[oa] con\b'
                 r'|\btrato (?:muy )?mal\b|\btrato fue pesimo|\bporto (?:muy )?mal\b|\bhablando mal\b'
                 r'|\b(?:hablo|contesto|respondio) (?:muy )?(?:feo|mal|horrible)'
                 r'|\b(?:trat|habl|respondi|contest)\w+ como\b|\bperdio la (?:calma|paciencia)'
                 r'|\b(?:subio|levanto|alzo) la voz|\benoj|\bse rio de\b|\btiro el telefono',
        },
    ],
    'honradez': [
        {
            GOOD: r'\bhonrad|\bhonest[oa]s?\b|\bhonradez|\bde confianza\b|\bde confiar\b|\bconfiar en\b|\btransparen'
                  r'|\bsincer[oa]\b|\bfranqueza|\bintegro|\b(?:dijo|con) la verdad\b|\bfacturas?\b|\brecibos?\b'
                  r'|(?<!se )\bdevolvio\b|\bregreso\b|\bcobr\w+ lo (?:acordado|que (?:dijo|dice|es|habiamos|decia))'
                  r'|\brespet\w+ (?:el precio|la cotizacion)|\bcorrecto con|\bmism[oa] (?:precio|de la cotizacion)'
                  r'|\bcuentas,? clar',
            BAD: r'\brob(?:o|aron|ado)\b|\bladron|\bestaf|\bmentir|\bminti|\bengan|\btrampos|\bdeshonest'
                 r'|\bme (?:tumbo|clavo)\b|\b(?:cobr|factur)\w+ (?:\w+ ){0,2}(?:de mas|mas de|dos veces|extra)\b'
                 r'|\bcobros? (?:\w+ )?(?:extra|raros?|de mas)\b|\binflo\b|\b(?:subio|cambio) el precio'
                 r'|\bprecio subio|\botro precio|\b(?:se|me) (?:me )?perdi(?:o|eron)\b|\badelanto\b'
                 r'|\bcobr\w+ (?:\w+ ){1,4}que no\b|\bun vivo\b|\bmas plata\b|\bno puso\b|\bnunca l[oa]s? trajo\b',
        },
    ],
}
_CUES = {
    aspect: [{label: re.compile(pattern) for label, pattern in cues.items()} for cues in lists]
    for aspect, lists in _CUES.items()
}
# The subject of the sentence, without its article.
_SOMEBODY_ELSE = re.compile(
    r'(?:vecin[oa]s?|porter[oa]|almacen|ferreteria|administracion|inspector|suegra|dueno|anterior|vino antes'
    r'|mi (?:hij[oa]|herman[oa]|espos[oa])|mis (?:hijos|primos|papas)|yo llegue|antes me)\b'
)


def read(text):
    """The Reading of each aspect."""
    sentences = split_sentences(text)
    return {
        aspect: reading(sentences, [(sentence_answer(sentence, aspect), 1) for sentence in sentences])
        for aspect in ASPECTS
    }


def sentence_answer(sentence, aspect):
    plain = fold(sentence)
    if _SOMEBODY_ELSE.match(re.sub(r'^(?:el|la|los|las|un|una) ', '', plain)):
        return NONE
    for cues in _CUES[aspect]:
        answers = [
            _turned(label) if _negated(plain[:match.start()]) else label
            for label, pattern in cues.items()
            for match in pattern.finditer(plain)
        ]
        if answers:
            return overall(answers)
    return NONE


def _turned(label):
    return BAD if label == GOOD else GOOD


def _negated(before):
    """Is there a negation just before the cue, in the same clause?"""
    clause = NOT_NEGATIONS.sub('', re.split(r'[,;:(]', before)[-1])
    return any(word in NEGATIONS for word in clause.split()[-NEGATION_WORDS:])
