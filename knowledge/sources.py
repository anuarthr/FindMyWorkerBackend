"""
The sources in corpus/, cut into passages. No database and no Django.

A source is a Markdown file with a header (title, kind, url, read_on) and one
or more sections. Each «## » section is a passage, or the whole text when it has
none: an article of a law, or a part of it, is the unit someone can cite and
check. A section's title is ours; the text under it is the literal one.
"""
import hashlib
from dataclasses import dataclass
from datetime import date
from pathlib import Path

CORPUS_DIR = Path(__file__).resolve().parent / 'corpus'

KINDS = ('app', 'ley')
REQUIRED = ('title', 'kind', 'url', 'read_on')


@dataclass(frozen=True)
class SourcePassage:
    key: str  # «ley-1480/articulo-08#3»: the file and the place of the section in it
    kind: str
    title: str
    section: str  # empty when the source is a single passage
    text: str
    url: str
    read_on: date

    @property
    def heading(self):
        """The path of titles down to the passage."""
        return ': '.join(part for part in (self.title, self.section) if part)

    @property
    def text_to_embed(self):
        return f'{self.heading}\n{self.text}'

    @property
    def content_hash(self):
        """Changes with anything that is stored or searched."""
        fields = (self.kind, self.title, self.section, self.text, self.url, self.read_on.isoformat())
        return hashlib.sha256('\x1f'.join(fields).encode('utf-8')).hexdigest()


def load_passages(folder=CORPUS_DIR):
    """Every passage, in the order of the files. Raises ValueError on a source it cannot read."""
    passages = []
    for path in sorted(folder.rglob('*.md')):
        name = path.relative_to(folder).with_suffix('').as_posix()
        passages += parse(name, path.read_text(encoding='utf-8'))
    return passages


def parse(name, content):
    header, body = _split_header(name, content)
    missing = [field for field in REQUIRED if not header.get(field)]
    if missing or header['kind'] not in KINDS:
        raise ValueError(f'{name}: header without {missing}' if missing else f'{name}: kind {header["kind"]}')
    passages = [
        SourcePassage(
            key=f'{name}#{number}', kind=header['kind'], title=header['title'], section=section, text=text,
            url=header['url'], read_on=date.fromisoformat(header['read_on']),
        )
        for number, (section, text) in enumerate(_sections(body), start=1)
    ]
    if not passages or not all(passage.text for passage in passages):
        raise ValueError(f'{name}: a section has no text')
    return passages


def _split_header(name, content):
    parts = content.split('---\n', 2)
    if len(parts) != 3 or parts[0].strip():
        raise ValueError(f'{name}: it does not start with a header between two lines of ---')
    pairs = (line.split(':', 1) for line in parts[1].splitlines() if ':' in line)
    return {field.strip(): value.strip() for field, value in pairs}, parts[2]


def _sections(body):
    """[(section title, text)]; text before the first «## » is a section without a title."""
    sections = [['', []]]
    for line in body.splitlines():
        if line.startswith('## '):
            sections.append([line[3:].strip(), []])
        else:
            sections[-1][1].append(line)
    found = [(title, '\n'.join(lines).strip()) for title, lines in sections]
    return found if found[0][1] else found[1:]
