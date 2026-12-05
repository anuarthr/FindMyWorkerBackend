"""Scores, averages and tables from the rankings. Pure functions, no database."""
import json
from statistics import mean

from .dataset import SPLITS, judgments
from .metrics import ndcg_at_k, precision_at_k, recall_at_k, reciprocal_rank

# Metric key -> column title in the tables.
METRICS = {
    "ndcg@5": "NDCG@5",
    "mrr@10": "MRR@10",
    "p@5": "P@5",
    "recall@10": "Recall@10",
    "zero_results": "Sin resultados",
}


def score_query(ranking, judged):
    return {
        "ndcg@5": ndcg_at_k(ranking, judged, 5),
        "mrr@10": reciprocal_rank(ranking, judged, 10),
        "p@5": precision_at_k(ranking, judged, 5),
        "recall@10": recall_at_k(ranking, judged, 10),
        "zero_results": 0.0 if ranking else 1.0,
    }


def summarize(queries, workers, results):
    """
    Scores of one strategy: per query, and their means over all the queries,
    dev and test. results is {query id: [(worker id, engine score), ...]}, in
    the order the engine returned them. Each query keeps its ranking as
    [worker id, grade, engine score] rows.
    """
    per_query = {}
    for query in queries:
        judged = judgments(query, workers)
        ranking = [worker for worker, _ in results[query.id]]
        per_query[query.id] = {
            **score_query(ranking, judged),
            "ranking": [
                [worker, judged.get(worker, 0), round(score, 4)] for worker, score in results[query.id]
            ],
        }
    summary = {}
    for split in ("all",) + SPLITS:
        ids = [query.id for query in queries if split == "all" or query.split == split]
        summary[split] = {"queries": len(ids)}
        summary[split].update({metric: mean(per_query[i][metric] for i in ids) for metric in METRICS})
    return {"summary": summary, "per_query": per_query}


def markdown_table(reports, split="all"):
    """One row per strategy; reports is {strategy: summarize(...)}."""
    lines = [
        "| Estrategia | " + " | ".join(METRICS.values()) + " |",
        "|" + "---|" * (len(METRICS) + 1),
    ]
    for strategy, report in reports.items():
        scores = report["summary"][split]
        cells = [
            f"{scores[metric]:.0%}" if metric == "zero_results" else f"{scores[metric]:.3f}"
            for metric in METRICS
        ]
        lines.append(f"| {strategy} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def write_report(path, reports, top_n):
    """Markdown tables at path and the detail per query next to it, as JSON."""
    any_report = next(iter(reports.values()))
    sections = [
        "# Evaluación de la búsqueda",
        "",
        f"Cada consulta pide top_n={top_n}. Detalle por consulta: {path.with_suffix('.json').name}.",
    ]
    for split, title in (("all", "Todas"), ("dev", "dev"), ("test", "test")):
        count = any_report["summary"][split]["queries"]
        sections += ["", f"## {title} ({count} consultas)", "", markdown_table(reports, split)]
    path.write_text("\n".join(sections) + "\n", encoding="utf-8")
    path.with_suffix(".json").write_text(
        json.dumps({"top_n": top_n, "strategies": reports}, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
