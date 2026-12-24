"""
What the person asked for that the code can check, read from their own words.

minimum   «mínimo 4,5 estrellas», «de 5 estrellas»: compared with the rating.
quality   «puntual», «que no deje basura»: only the reviews say it.

The model reads the same words, but in the evaluation it proposed first a
plumber who is always late (d06) and did not say that nobody had the stars
requested (t05). With this, tools.build_proposal() can refuse or warn. Word
lists miss other ways of asking; there the model is on its own, as before.
"""
import re
from dataclasses import dataclass

from mcp_server.untrusted import fold

# What counts as each quality, for the model. It is the guide the reviews of
# orders/review_aspects were labelled with, so both readers look for the same.
MEANING = {
    'puntualidad': 'Puntualidad es llegar o entregar cuando se acordó, no trabajar rápido.',
    'limpieza': 'Limpieza es cómo deja el sitio, no el acabado del trabajo.',
    'buen trato': 'Buen trato es cómo trata a la gente, no si trabaja bien.',
    'honradez': 'Honradez es ser de fiar con el dinero, las cosas y la verdad, no cobrar poco.',
}
_STARS = re.compile(r'(\d(?:[.,]\d)?)\s*(?:estrellas?|de calificacion)')
_QUALITIES = {
    'puntualidad': r'\bpuntual|\bcumplid[oa]|\blleg\w+ (?:a la hora|a tiempo|temprano)|\bdejen? esperando',
    'limpieza': r'\blimpi[oa]s?\b|\bordenad[oa]s?\b|\b(?:deje|deja|dejar|sin) (?:basura|reguero|sucio)',
    'buen trato': r'\bamables?\b|\bbuen trato\b|\brespetuos[oa]|\bpaciencia\b',
    'honradez': r'\bde confianza\b|\bhonrad[oa]|\bhonest[oa]',
}
_QUALITIES = {quality: re.compile(pattern) for quality, pattern in _QUALITIES.items()}


@dataclass
class Asked:
    minimum: float | None = None
    quality: str = ''

    def listen(self, text):
        """Adds what a message asks for; the last mention wins."""
        plain = fold(text)
        stars = _STARS.findall(plain)
        if stars:
            self.minimum = min(float(stars[-1].replace(',', '.')), 5.0)
        self.quality = next(
            (quality for quality, pattern in _QUALITIES.items() if pattern.search(plain)), self.quality,
        )
        return self

    @classmethod
    def of(cls, messages):
        """What a conversation asks for, out of the person's messages in order."""
        asked = cls()
        for text in messages:
            asked.listen(text)
        return asked
