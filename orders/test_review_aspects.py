"""
What a review says of the worker (IA-06, orders/review_aspects): its reviews,
how it splits them and the baseline CI holds it to. No database and no network.
"""
import json
from collections import Counter
from pathlib import Path

from django.test import SimpleTestCase

from orders.review_aspects import rules
from orders.review_aspects.aspects import ASPECTS, BAD, GOOD, NONE, Reading, overall, reading, split_sentences
from orders.review_aspects.dataset import KINDS, SPLITS, fingerprint, load
from orders.review_aspects.evaluate import near_copies

BASELINE_FILE = Path(__file__).resolve().parent / 'review_aspects' / 'baseline.json'


class SplitSentencesTests(SimpleTestCase):
    def test_a_turn_is_two_pieces(self):
        self.assertEqual(
            split_sentences('Trabaja muy bien, pero llegó dos horas tarde.'),
            ['Trabaja muy bien', 'pero llegó dos horas tarde.'],
        )
        self.assertEqual(
            split_sentences('Aunque llegó tarde, el techo quedó perfecto.'),
            ['Aunque llegó tarde', 'el techo quedó perfecto.'],
        )

    def test_numbers_and_times_stay_whole(self):
        text = 'Le doy 4.5 estrellas. Cobró 45.000 pesos y llegó a las 8.30.'
        self.assertEqual(split_sentences(text), ['Le doy 4.5 estrellas.', 'Cobró 45.000 pesos y llegó a las 8.30.'])

    def test_text_typed_in_a_hurry(self):
        self.assertEqual(
            split_sentences('llego tarde.No aviso\n\nbuen trabajo... 👍'),
            ['llego tarde.', 'No aviso', 'buen trabajo...'],
        )

    def test_a_connector_inside_a_word_does_not_split(self):
        self.assertEqual(split_sentences('El perol y la puerta'), ['El perol y la puerta'])

    def test_nothing_to_read(self):
        for text in ('', '   ', '...', '👍👍'):
            with self.subTest(text=text):
                self.assertEqual(split_sentences(text), [])


class OneAnswerTests(SimpleTestCase):
    def test_bad_wins_over_good(self):
        self.assertEqual(overall([GOOD, BAD, NONE]), BAD)
        self.assertEqual(overall([NONE, GOOD]), GOOD)
        self.assertEqual(overall([NONE]), NONE)
        self.assertEqual(overall([]), NONE)

    def test_it_shows_the_surest_sentence_with_the_answer(self):
        sentences = ['Siempre puntual.', 'Un día llegó tarde.', 'El lunes no vino.']
        answers = [(GOOD, 0.99), (BAD, 0.6), (BAD, 0.8)]
        self.assertEqual(reading(sentences, answers), Reading(BAD, 'El lunes no vino.'))
        self.assertEqual(reading(sentences, [(NONE, 0.9)] * 3), Reading(NONE))


class ReviewsTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.examples = {split: load(split) for split in SPLITS}
        cls.everything = [example for examples in cls.examples.values() for example in examples]

    def test_ids_and_texts_are_unique(self):
        for values in ([e.id for e in self.everything], [e.text.strip().lower() for e in self.everything]):
            self.assertEqual([value for value, count in Counter(values).items() if count > 1], [])

    def test_kinds_aspects_and_labels_are_known(self):
        self.assertEqual({e.kind for e in self.everything}, set(KINDS))
        mentions = [mention for e in self.everything for mention in e.mentions]
        self.assertEqual({mention.aspect for mention in mentions}, set(ASPECTS))
        self.assertEqual({mention.label for mention in mentions}, {GOOD, BAD})

    def test_every_quote_is_inside_one_sentence(self):
        """Without it, no sentence would have the label and the model would learn that nothing is said."""
        for example in self.everything:
            sentences = split_sentences(example.text)
            for mention in example.mentions:
                with self.subTest(id=example.id, quote=mention.quote):
                    self.assertTrue(any(mention.quote in sentence for sentence in sentences), sentences)

    def test_the_kind_says_if_an_aspect_is_mentioned(self):
        for example in self.everything:
            with self.subTest(id=example.id):
                if example.kind == 'general':
                    self.assertEqual(example.mentions, ())
                elif example.kind != 'ajena':
                    self.assertNotEqual(example.mentions, ())

    def test_every_answer_has_enough_reviews(self):
        for split, least in {'train': 40, 'dev': 10, 'test': 20}.items():
            counts = Counter((aspect, e.answer(aspect)) for e in self.examples[split] for aspect in ASPECTS)
            for aspect in ASPECTS:
                for label in (GOOD, BAD):
                    with self.subTest(split=split, aspect=aspect, label=label):
                        self.assertGreaterEqual(counts[aspect, label], least)

    def test_the_test_split_is_the_one_that_was_fixed(self):
        """Fixing a label of test after seeing a score would make the score worthless."""
        baseline = json.loads(BASELINE_FILE.read_text(encoding='utf-8'))
        self.assertEqual(fingerprint('test'), baseline['test_fingerprint'])

    def test_no_training_review_is_a_near_copy_of_an_evaluation_one(self):
        pairs = near_copies(self.examples['train'], self.examples['dev'] + self.examples['test'])
        self.assertEqual(
            pairs, [], 'Rewrite the training review, never the evaluation one: the score would measure memory.',
        )


class RulesTests(SimpleTestCase):
    def answer(self, text, aspect):
        return rules.read(text)[aspect].label

    def test_a_negation_turns_a_cue_around(self):
        self.assertEqual(self.answer('Llegó tarde.', 'puntualidad'), BAD)
        self.assertEqual(self.answer('Nunca llegó tarde.', 'puntualidad'), GOOD)
        self.assertEqual(self.answer('No fue puntual.', 'puntualidad'), BAD)
        self.assertEqual(self.answer('No vino.', 'puntualidad'), BAD)

    def test_a_negation_stops_at_the_comma(self):
        self.assertEqual(self.answer('No llegó tarde, amable y todo.', 'buen trato'), GOOD)

    def test_not_every_no_is_a_negation(self):
        self.assertEqual(self.answer('Es no solo puntual sino rápido.', 'puntualidad'), GOOD)
        self.assertEqual(self.answer('Sin embargo fue grosero.', 'buen trato'), BAD)

    def test_what_was_done_with_the_dirt_counts_more_than_the_dirt(self):
        self.assertEqual(self.answer('Recogió la basura.', 'limpieza'), GOOD)
        self.assertEqual(self.answer('No recogió la basura.', 'limpieza'), BAD)
        self.assertEqual(self.answer('Quedó polvo en la sala.', 'limpieza'), BAD)

    def test_somebody_else_does_not_count(self):
        self.assertEqual(self.answer('El vecino fue grosero.', 'buen trato'), NONE)

    def test_it_shows_the_sentence(self):
        text = 'Trabaja muy bien, pero llegó dos horas tarde. Cobró lo acordado.'
        self.assertEqual(rules.read(text), {
            'puntualidad': Reading(BAD, 'pero llegó dos horas tarde.'),
            'limpieza': Reading(NONE),
            'buen trato': Reading(NONE),
            'honradez': Reading(GOOD, 'Cobró lo acordado.'),
        })
