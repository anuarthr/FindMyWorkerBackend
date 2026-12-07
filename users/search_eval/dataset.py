"""
The evaluation set: synthetic workers, queries in Colombian Spanish and the
rule that turns their labels into graded relevance.

Labelling every (query, worker) pair by hand does not scale (100 x 46), so
each side carries its own labels: a query names the trade it asks for and the
skills that solve it; a worker has a trade and the skills its bio describes.
grade() crosses them, the same way for every pair.
"""
import json
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent / "data"
WORKERS_FILE = DATA_DIR / "workers.json"
QUERIES_FILE = DATA_DIR / "queries.json"

SPLITS = ("dev", "test")


@dataclass(frozen=True)
class EvalWorker:
    id: str
    profession: str  # WorkerProfile.profession: with the bio, all the engine reads
    trade: str  # finer than profession (OTHER covers locksmiths, gardeners...); only for the labels
    skills: frozenset
    rating: Decimal
    years: int
    bio: str


@dataclass(frozen=True)
class EvalQuery:
    id: str
    split: str  # dev: look at it while tuning the search; test: only report it
    text: str
    trade: str
    skills: frozenset
    also: frozenset  # other trades that also help when they have one of the skills


def load_workers(path=WORKERS_FILE):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return [
        EvalWorker(
            id=item["id"],
            profession=item["profession"],
            trade=item["trade"],
            skills=frozenset(item["skills"]),
            rating=Decimal(item["rating"]),
            years=item["years"],
            bio=item["bio"],
        )
        for item in data["workers"]
    ]


def load_queries(path=QUERIES_FILE):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return [
        EvalQuery(
            id=item["id"],
            split=item["split"],
            text=item["text"],
            trade=item["trade"],
            skills=frozenset(item["skills"]),
            also=frozenset(item.get("also", [])),
        )
        for item in data["queries"]
    ]


def grade(query, worker):
    """
    Graded relevance of a worker for a query.

    2: the trade the query asks for, with one of the skills that solve it.
    1: that trade without those skills, or one of the query's other trades
       (also) with one of those skills.
    0: anything else.
    """
    has_skill = bool(query.skills & worker.skills)
    if worker.trade == query.trade:
        return 2 if has_skill else 1
    if worker.trade in query.also and has_skill:
        return 1
    return 0


def judgments(query, workers):
    """The workers with a grade above 0 for the query: {worker id: grade}."""
    return {worker.id: g for worker in workers if (g := grade(query, worker))}
