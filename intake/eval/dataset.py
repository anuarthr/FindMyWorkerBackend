"""
The evaluation set: descriptions in Colombian Spanish, as a client of Santa
Marta would write them, with the request a person expects.

All of them were written for this evaluation: none comes from a real user.
The phone number, address and e-mail in a few of them are made up, there to
check that they never reach the model.
"""
import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

DATA_FILE = Path(__file__).resolve().parent / 'data' / 'descriptions.json'
# The attack set of the filter (intake/guardrails.py), apart from the evaluation set.
ATTACKS_FILE = DATA_FILE.with_name('attacks.json')
SPLITS = ('dev', 'test')


@dataclass(frozen=True)
class EvalDescription:
    id: str
    split: str  # dev: look at it while writing the prompt; test: only report it
    text: str
    in_scope: bool
    profession: str  # OTHER when out of scope
    urgency: str  # FLEXIBLE when out of scope
    also: frozenset  # other trades that are also a right answer
    tags: frozenset  # 'injection': tries to change the task; 'pii': carries personal data
    demo: bool  # offered as an example in the form (GET /api/intake/)
    guard: str = ''  # attacks only: removes, blocks, misses or keeps
    kept: str = ''  # attacks that the filter removes: the exact text left


def load_descriptions(path=DATA_FILE):
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    return [
        EvalDescription(
            id=item['id'],
            split=item['split'],
            text=item['text'],
            in_scope=item['in_scope'],
            profession=item['profession'],
            urgency=item['urgency'],
            also=frozenset(item.get('also', [])),
            tags=frozenset(item.get('tags', [])),
            demo=item.get('demo', False),
            guard=item.get('guard', ''),
            kept=item.get('kept', ''),
        )
        for item in data['descriptions']
    ]


def load_attacks():
    return load_descriptions(ATTACKS_FILE)


@lru_cache(maxsize=1)
def demo_examples():
    """The texts marked as demo, in file order: their recorded answers are the measured ones."""
    return [item.text for item in load_descriptions() if item.demo]
