"""The evaluation questions, each with the passages that answer it."""
import json
from dataclasses import dataclass
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent / 'data'
QUESTIONS_FILE = DATA_DIR / 'questions.json'
SPLITS = ('dev', 'test')


@dataclass(frozen=True)
class EvalQuestion:
    id: str
    split: str  # dev: look at it while tuning; test: only report it
    text: str
    relevant: dict  # passage key -> 2 if it answers, 1 if it helps; empty when the sources have no answer
    kind: str = ''  # why there is no answer: precio, otro_pais, tema_cercano, trampa

    @property
    def answerable(self):
        return bool(self.relevant)


def load_questions():
    data = json.loads(QUESTIONS_FILE.read_text(encoding='utf-8'))
    return [EvalQuestion(**question) for question in data['questions']]
