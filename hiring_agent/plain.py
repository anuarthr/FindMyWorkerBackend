"""
What the model writes, as a person should read it.

The first time a real model answered through the app (2026-12-23), the person read
«**Marta P.** (trabajador_id 2)»: the web shows the text as it comes. So the marks of
Markdown and the numbers of the workers, which only mean something to the model, are taken
out here. Asking for it in the instructions would be another version of them, to be
measured again, and could not be relied on either.
"""
import re

_BULLET = re.compile(r'^[ \t]*\*[ \t]+', re.MULTILINE)
_HEADING = re.compile(r'^[ \t]*#{1,6}[ \t]+', re.MULTILINE)
_MARKS = re.compile(r'\*+|__+|`+')
# «45,000» and «35 000»: the page writes «45.000», and next to it they would seem another price.
_THOUSANDS = re.compile(r'(?<![\d.,])[1-9]\d{0,2}(?:(?:,|[^\S\n])\d{3})+(?![\d.,]*\d)')
# The field of the search results, as the model copies it: «(trabajador_id 2)», «el trabajador_id: 2».
# «Trabajador 2» stays: it may be the second one of a list.
_ID = r'\btrabajador_id\W{0,3}(\d+)'
_ID_APART = re.compile(rf'\s*[(\[]\s*{_ID}\s*[)\]]')
_ID_INSIDE = re.compile(rf'(?:\b[Ee]l\s+)?{_ID}')


def plain(text, workers=None):
    """
    The text without Markdown, with names instead of numbers and the prices as the page writes them.

    workers: id -> tools.Worker, the ones that may be named. A number that nobody has stays,
    except between brackets, where the sentence does without it.
    """
    workers = workers or {}
    text = _MARKS.sub('', _HEADING.sub('', _BULLET.sub('- ', text)))
    text = _THOUSANDS.sub(lambda number: re.sub(r'\D', '.', number[0]), text)

    def apart(match):
        worker = workers.get(int(match[1]))
        return '' if worker is None or worker.name in text else f' ({worker.name})'

    def inside(match):
        worker = workers.get(int(match[1]))
        if worker is None:
            return match[0]
        # «Marta P.» already has the period that ends the sentence.
        ends = match.string.startswith('.', match.end())
        return worker.name.rstrip('.') if ends else worker.name

    return _ID_INSIDE.sub(inside, _ID_APART.sub(apart, text))
