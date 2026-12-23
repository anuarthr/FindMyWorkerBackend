"""
Measures the search with the questions of knowledge/eval, on the current database. It
loads the corpus and the stored vectors in a transaction that is undone at the end, so
the passages in the table stay as they were.

    python manage.py evaluate_knowledge                       # dev, with e5-small
    python manage.py evaluate_knowledge --test                # dev and test
    python manage.py evaluate_knowledge --fetch --model bge-m3

--fetch asks Cloudflare for the vectors of every passage and question (it needs
CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN, and spends free quota) and saves them in
knowledge/eval/data: from then on the measurement needs no network.
"""
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from knowledge.embeddings import EmbeddingError, get_embedder
from knowledge.eval.compare import SIGNALS, choose_minimum, markdown, rank_questions, report
from knowledge.eval.dataset import load_questions
from knowledge.eval.stored import StoredEmbedder
from knowledge.eval.vectors import PREFIXES, save, texts_to_embed, vectors_file
from knowledge.loading import embed_missing, load_corpus


def evaluate(name, splits):
    """{split: figures}, with the minimums chosen on dev."""
    embedder = StoredEmbedder(name)
    questions = {
        split: [question for question in load_questions() if question.split == split]
        for split in {'dev', *splits}
    }
    with transaction.atomic():
        load_corpus()
        embed_missing(embedder)
        rankings = {split: rank_questions(asked, embedder) for split, asked in questions.items()}
        transaction.set_rollback(True)
    minimums = {signal: choose_minimum(questions['dev'], rankings['dev'], signal) for signal in SIGNALS}
    return {split: report(questions[split], rankings[split], minimums) for split in splits}


class Command(BaseCommand):
    help = 'Measures the search of the knowledge base with the evaluation questions.'

    def add_arguments(self, parser):
        parser.add_argument('--model', choices=sorted(PREFIXES), default='e5-small')
        parser.add_argument('--test', action='store_true', help='also the test questions, only to report them')
        parser.add_argument('--fetch', action='store_true', help='ask Cloudflare for the vectors first (bge-m3)')

    def handle(self, *args, **options):
        name = options['model']
        if options['fetch']:
            self.fetch(name)
        if not vectors_file(name).exists():
            raise CommandError(f'there is no {vectors_file(name).name}: write it with --fetch')
        for split, figures in evaluate(name, ('dev', 'test') if options['test'] else ('dev',)).items():
            self.stdout.write(markdown(name, split, figures))

    def fetch(self, name):
        embedder = get_embedder()
        if name != 'bge-m3' or embedder is None:
            raise CommandError('--fetch is for --model bge-m3, with the two variables of Cloudflare')
        texts = texts_to_embed(name)
        try:
            vectors = embedder.embed_passages(list(texts.values()))
        except EmbeddingError as error:
            raise CommandError(f'Cloudflare gave no vectors: {error}') from None
        save(name, dict(zip(texts, vectors)), texts, model=embedder.model)
        self.stdout.write(f'{len(vectors)} vectors in {vectors_file(name).name}')
