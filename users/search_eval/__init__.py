"""
Offline evaluation of the worker search (IA-01 in the AI plan).

A fixed set of synthetic workers and Colombian Spanish queries with graded
relevance (dataset.py and data/), the ranking metrics (metrics.py), the code
that sends every query through the real RecommendationEngine in a test
database (runner.py) and the tables (report.py). compare.py sets the engine's
lists against a search by vectors, without a database. How to run it and the
results: users/search_eval/README.md.
"""
