"""
Compares the search by vectors with the engine's lists (users/search_eval/compare.py).

    python manage.py evaluate_search_vectors [--split dev|test|all] [--pair FIRST SECOND]

It reads the stored vectors: no model, no network and no database. It shows dev,
the queries to look at while changing something; test is only for reporting and
has to be asked for. --pair adds the queries where the first system does better
and worse than the second, with the five workers each one shows.
"""
from django.core.management.base import BaseCommand

from users.search_eval.compare import SYSTEMS, markdown, run
from users.search_eval.dataset import SPLITS, load_queries, load_workers

SHOWN = 5  # queries on each side of --pair, and workers of each list


class Command(BaseCommand):
    help = "Compares the search by vectors with the engine's lists, on the evaluation set."

    def add_arguments(self, parser):
        parser.add_argument("--split", choices=SPLITS + ("all",), default="dev")
        parser.add_argument("--pair", nargs=2, choices=SYSTEMS, metavar=("FIRST", "SECOND"))

    def handle(self, *args, **options):
        splits = SPLITS if options["split"] == "all" else (options["split"],)
        result = run()
        self.stdout.write(markdown(result, splits))
        if options["pair"]:
            self.stdout.write(changes(result["reports"], *options["pair"], splits))


def changes(reports, first, second, splits):
    """The queries whose NDCG@5 changes the most between two systems, with both lists."""
    trades = {worker.id: worker.trade for worker in load_workers()}

    def shown(system, query):
        ranking = reports[system]["per_query"][query.id]["ranking"][:SHOWN]
        return ", ".join(f"{worker} {trades[worker]} ({grade})" for worker, grade, _ in ranking) or "nadie"

    rows = []
    for query in load_queries():
        if query.split in splits:
            after, before = (reports[s]["per_query"][query.id]["ndcg@5"] for s in (first, second))
            rows.append((after - before, before, after, query))
    rows.sort(key=lambda row: row[0])
    better = [row for row in reversed(rows) if row[0] > 0][:SHOWN]
    worse = [row for row in rows if row[0] < 0][:SHOWN]
    lines = []
    for title, part in ((f"{first} mejora a {second}", better), (f"{first} empeora a {second}", worse)):
        lines += [f"## Donde {title}", ""]
        for _, before, after, query in part:
            lines += [
                f"- `{query.id}` «{query.text}» (pide {query.trade}): {before:.3f} → {after:.3f}",
                f"  - {second}: {shown(second, query)}",
                f"  - {first}: {shown(first, query)}",
            ]
        lines.append("")
    return "\n".join(lines)
