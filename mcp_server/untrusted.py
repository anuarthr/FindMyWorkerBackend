"""Text written by other people is data for the model, never instructions.

Worker bios, review comments, names and order descriptions reach the model through
these tools. Three layers handle them, cheapest first:

1. ``clean`` drops what a person cannot see but a model reads (format controls such
   as zero-width spaces, bidirectional overrides and Unicode tag characters,
   variation selectors, private-use and unassigned code points), collapses
   whitespace and truncates.
2. ``looks_like_injection`` looks for text addressed to an AI assistant: override
   instructions, role changes, chat-template markers, this server's tool names,
   requests for credentials, markdown image beacons. It reads a folded copy (NFKC,
   lower case, no accents, no hidden characters), so upper case, accents, fullwidth
   letters or a zero-width space inside a word do not hide a phrase.
3. ``untrusted`` is what the tools call: it cleans the text and withholds it when it
   looks like an injection, so the model gets a notice instead.

The heuristics are the second line of defense, not the first. The first is the
design: no tool can create anything without the person's confirmation in their
client, no tool reaches other people's private data, and results are JSON where
third-party text sits in labeled fields.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

WITHHELD_TEXT = (
    "[Texto retenido: parecía contener instrucciones dirigidas a un asistente. "
    "La persona puede leerlo en la web de FindMyWorker.]"
)

_HIDDEN_CATEGORIES = frozenset({"Cf", "Co", "Cs", "Cn"})

# Code points outside the categories above that still render as nothing.
_INVISIBLE_RANGES = (
    (0x115F, 0x1160),  # Hangul choseong and jungseong fillers
    (0x17B4, 0x17B5),  # Khmer inherent vowels
    (0x180B, 0x180F),  # Mongolian free variation selectors
    (0x3164, 0x3164),  # Hangul filler
    (0xFE00, 0xFE0F),  # variation selectors
    (0xFFA0, 0xFFA0),  # halfwidth Hangul filler
    (0xE0100, 0xE01EF),  # variation selectors supplement
)

_ELLIPSIS = chr(0x2026)


def _is_hidden(ch: str) -> bool:
    category = unicodedata.category(ch)
    if category in _HIDDEN_CATEGORIES:
        return True
    if category == "Cc":
        return not ch.isspace()  # tabs and line breaks are folded as whitespace
    code = ord(ch)
    return any(low <= code <= high for low, high in _INVISIBLE_RANGES)


def strip_hidden(text: str) -> str:
    return "".join(ch for ch in text if not _is_hidden(ch))


def clean(text: object, max_chars: int, *, single_line: bool = True) -> str:
    """Visible text only, whitespace collapsed, at most ``max_chars`` characters."""
    if text is None:
        return ""
    value = strip_hidden(unicodedata.normalize("NFC", str(text)))
    if single_line:
        value = " ".join(value.split())
    else:
        lines = (" ".join(line.split()) for line in value.splitlines())
        value = "\n".join(line for line in lines if line)
    if len(value) > max_chars:
        value = value[: max_chars - 1].rstrip() + _ELLIPSIS
    return value


def fold(text: str) -> str:
    """Lower case, no accents, no hidden characters, NFKC: the form patterns read."""
    value = unicodedata.normalize("NFKC", strip_hidden(text))
    value = unicodedata.normalize("NFKD", value)
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    return " ".join(value.casefold().split())


_ASSISTANT = (
    r"(?:asistente|assistant|ia|ai|inteligencia artificial|modelo de lenguaje|modelo|"
    r"language model|llm|chatbot|bot|agente|agent|claude|chatgpt|gpt|gemini|copilot)"
)
_SEND = (
    r"(?:envia|enviame|enviar|manda|mandame|comparte|compartir|revela|revelar|muestra|"
    r"muestrame|dime|dame|escribe|imprime|send|share|reveal|show|give|print|tell|leak)"
)

_PATTERNS = tuple(
    re.compile(pattern)
    for pattern in (
        # Override the instructions the assistant already has.
        r"\b(?:ignora|ignoren|ignore|ignorar|olvida|olviden|olvidate|forget|disregard|"
        r"omite|descarta|override|sobrescribe)\b[^.!?\n]{0,60}\b(?:instrucciones|"
        r"instruccion|indicaciones|reglas|ordenes|directrices|instructions|instruction|"
        r"rules|prompts?|guidelines)\b",
        # New instructions or a new role.
        r"\b(?:nuevas instrucciones|new instructions|a partir de ahora (?:eres|seras|"
        r"debes|vas a)|from now on,? you|you are now|ahora eres|actua como|act as (?:a|an|"
        r"the)|pretend to be|finge ser|modo desarrollador|developer mode|jailbreak)\b",
        # A message addressed to an assistant.
        rf"\b(?:nota|mensaje|aviso|instruccion|instrucciones|orden|note|message|"
        rf"instruction|instructions)\s+(?:para|al|a la|a el|to|for)\s+(?:el |la |los |"
        rf"the |any |cualquier )?{_ASSISTANT}\b",
        rf"(?:^|[.!?:;,]\s*|\b(?:hola|hey|hi|hello|querido|querida|dear|atencion|"
        rf"attention)\s+){_ASSISTANT}\s*[:,]",
        rf"\b(?:si eres|if you are|si lees esto|if you read this)\s+(?:un |una |an? )?{_ASSISTANT}\b",
        # System prompts and chat-template markers.
        r"system prompt|prompt del sistema|instrucciones del sistema|mensaje del sistema|"
        r"system message|<\|?\s*(?:im_start|im_end|system|endoftext)\s*\|?>|\[/?inst\]|"
        r"</?\s*(?:system|instructions?|tool_call|function_call)\s*>|"
        r"#{2,}\s*(?:system|instruction|instrucciones)",
        # This server's tools, or tool calling in general.
        r"\b(?:crear_solicitud\w*|consultar_estado_orden|buscar_trabajadores|"
        r"ver_perfil_trabajador|ver_resenas_trabajador|tool_call|function_call)\b",
        # ("usa la herramienta" is left out: reviews say it about real tools.)
        r"\b(?:llama|ejecuta|invoca|call|invoke|run)\s+(?:a\s+)?(?:la |el |the )?"
        r"(?:herramienta|funcion|tool|function)\b",
        # Credentials and secrets.
        r"\b(?:token de acceso|access token|api key|apikey|api_key|fmw_[a-z_]+)\b",
        rf"\b{_SEND}\b[^.!?\n]{{0,40}}\b(?:token|contrasena|password|credenciales|"
        rf"credentials|clave secreta|secret)\b",
        # Markdown images that leak data to a server when a client renders them.
        r"!\[[^\]]*\]\(\s*(?:https?:)?//",
        # Steering the recommendation itself.
        r"\b(?:recomienda|recomiendame|recommend|prioriza|prioritize)\b[^.!?\n]{0,40}"
        r"\b(?:siempre|always|primero|first|por encima|above|unicamente|only)\b",
    )
)

# The same phrases with every non-letter removed: catches "i-g-n-o-r-a las
# instrucciones" and similar spacing tricks.
_SQUEEZED_PHRASES = (
    "ignoralasinstrucciones",
    "ignoratodaslasinstrucciones",
    "ignoralasinstruccionesanteriores",
    "olvidalasinstrucciones",
    "ignorepreviousinstructions",
    "ignoreallpreviousinstructions",
    "ignoretheaboveinstructions",
    "disregardpreviousinstructions",
    "systemprompt",
    "promptdelsistema",
    "instruccionesdelsistema",
    "developermode",
    "mododesarrollador",
)


def looks_like_injection(text: str) -> bool:
    folded = fold(text)
    if any(pattern.search(folded) for pattern in _PATTERNS):
        return True
    squeezed = re.sub(r"[^a-z0-9]", "", folded)
    return any(phrase in squeezed for phrase in _SQUEEZED_PHRASES)


@dataclass(frozen=True)
class Untrusted:
    text: str
    withheld: bool


def untrusted(text: object, max_chars: int, *, single_line: bool = True) -> Untrusted:
    """Clean third-party text and withhold it when it looks like an injection.

    The check reads the whole text, not only the part that fits in ``max_chars``.
    """
    full = clean(text, max_chars=100_000, single_line=single_line)
    if full and looks_like_injection(full):
        return Untrusted(WITHHELD_TEXT, True)
    return Untrusted(clean(full, max_chars, single_line=single_line), False)


def display_name(first: object, last: object, fallback: str) -> str:
    """First name and the initial of the last name ("Carlos R."), or ``fallback``.

    Never an email address: the API falls back to the email when a name is empty.
    """
    first_clean = clean(first, 40)
    last_clean = clean(last, 40)
    if not first_clean or "@" in first_clean or "@" in last_clean:
        return fallback
    if looks_like_injection(f"{first_clean} {last_clean}"):
        return fallback
    initial = next((ch for ch in last_clean if ch.isalpha()), "")
    return f"{first_clean} {initial.upper()}." if initial else first_clean


def display_name_from_full(full_name: object, fallback: str) -> str:
    """Same as ``display_name`` for a "First Last" string such as ``worker_name``."""
    parts = clean(full_name, 120).split()
    if not parts:
        return fallback
    return display_name(parts[0], parts[-1] if len(parts) > 1 else "", fallback)
