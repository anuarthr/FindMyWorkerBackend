"""
The examples: what the classifier learns from and what it is measured on.

train   data/train.json, written for this classifier.
dev     the dev split of the two evaluation sets that already exist: choose the
        model with it.
test    their test split: only report it.

The evaluation sets come from elsewhere and keep their own files: the problem
descriptions of «Cuéntame qué pasa» (intake/eval/data/descriptions.json, only
the ones that are a home repair) and the search queries
(users/search_eval/data/queries.json). Neither was written with this
classifier in mind, and the training examples were written without copying
them; tests check that no training example is a near copy of one of them.
"""
import json
from dataclasses import dataclass
from pathlib import Path

from intake.eval.dataset import load_descriptions

TRAIN_FILE = Path(__file__).resolve().parent / 'data' / 'train.json'
SEARCH_QUERIES_FILE = (
    Path(__file__).resolve().parents[2] / 'users' / 'search_eval' / 'data' / 'queries.json'
)

# The order of the tables and of the confusion matrix.
PROFESSIONS = ('PLUMBER', 'ELECTRICIAN', 'MASON', 'PAINTER', 'CARPENTER', 'OTHER')

# The search set labels finer trades than the app has: the rest are OTHER.
SEARCH_TRADES = {
    'plomeria': 'PLUMBER',
    'electricidad': 'ELECTRICIAN',
    'albanileria': 'MASON',
    'pintura': 'PAINTER',
    'carpinteria': 'CARPENTER',
}


@dataclass(frozen=True)
class Example:
    id: str
    split: str  # train, dev or test
    source: str  # train, intake or search
    text: str
    profession: str
    also: frozenset = frozenset()  # other trades that are also a right answer
    kind: str = ''  # train only: which trade of OTHER


def load_training(path=TRAIN_FILE):
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    return [
        Example(
            id=item['id'],
            split='train',
            source='train',
            text=item['text'],
            profession=item['profession'],
            kind=item.get('kind', ''),
        )
        for item in data['examples']
    ]


def load_evaluation(split=None):
    """The descriptions and queries of both evaluation sets, dev and test."""
    examples = [
        Example(
            id=item.id,
            split=item.split,
            source='intake',
            text=item.text,
            profession=item.profession,
            also=item.also,
        )
        # Out of scope («¿Cuál es la capital de Francia?») has no trade to guess.
        for item in load_descriptions()
        if item.in_scope
    ]
    queries = json.loads(SEARCH_QUERIES_FILE.read_text(encoding='utf-8'))['queries']
    examples += [
        Example(
            id=item['id'],
            split=item['split'],
            source='search',
            text=item['text'],
            profession=search_profession(item['trade']),
            also=frozenset(search_profession(trade) for trade in item.get('also', [])),
        )
        for item in queries
    ]
    if split:
        examples = [example for example in examples if example.split == split]
    return examples


def search_profession(trade):
    return SEARCH_TRADES.get(trade, 'OTHER')
