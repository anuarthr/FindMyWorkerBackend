"""
A trade classifier of our own (IA-08): which trade a request in Colombian
Spanish asks for, learned from examples instead of word lists.

Today the trade comes from a model of a provider (intake/providers.py) or,
when there is none, from the search engine's word lists
(users/services/trade_detection.py). This package trains a small model on
data/train.json and measures it against both on the evaluation sets that
already exist (intake/eval and users/search_eval). Nothing uses it yet.
See README.md in this folder.
"""
