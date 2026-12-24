"""
What a review says of the worker (IA-06): punctuality, cleanliness, manners and
honesty, each one well, badly or not at all, and the sentence that says it.

A small model trained on data/train.json, measured against word lists with
negation (rules.py). The agent that proposes who to hire (hiring_agent/) uses
the lists as a second opinion, because its model has put first a worker whose
reviews say is always late. Nothing uses the trained model yet. See README.md
in this folder.
"""
