"""
What a review says of the worker (IA-06, orders/review_aspects): its reviews,
how it splits them and the baseline CI holds it to. No database and no network.
"""
from collections import Counter
from dataclasses import replace

from django.test import SimpleTestCase

from orders.review_aspects import rules
from orders.review_aspects.aspects import (
    ASPECTS, BAD, GOOD, NONE, Reading, overall, reading, split_sentences, together,
)
from orders.review_aspects.dataset import KINDS, SPLITS, Example, Mention, fingerprint, load
from orders.review_aspects.evaluate import (
    ALL, METHODS, MODEL, RULES, answers, load_baseline, macro_f1, markdown, measure, near_copies,
    paired_bootstrap, right_sentences, run,
)
from orders.review_aspects.model import CONFIGS, mark_negation, train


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


class TogetherTests(SimpleTestCase):
    good, bad, nothing = Reading(GOOD, 'Muy puntual.'), Reading(BAD, 'Llegó tarde.'), Reading(NONE)

    def test_badly_if_either_says_so(self):
        for first, second in ((self.good, self.bad), (self.bad, self.nothing), (self.bad, self.bad)):
            with self.subTest(first=first, second=second):
                self.assertEqual(together(first, second), self.bad)
                self.assertEqual(together(second, first), self.bad)

    def test_well_only_if_both_do(self):
        self.assertEqual(together(self.good, self.good), self.good)
        self.assertEqual(together(self.good, self.nothing), self.nothing)
        self.assertEqual(together(self.nothing, self.good), self.nothing)
        self.assertEqual(together(self.nothing, self.nothing), self.nothing)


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
        self.assertEqual(fingerprint('test'), load_baseline()['test_fingerprint'])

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


class ModelTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.training, cls.dev = load('train'), load('dev')

    def test_a_negation_marks_the_words_after_it(self):
        self.assertEqual(mark_negation('Nunca llegó tarde, muy amable.'), 'nunca no_llego no_tarde muy amable')
        self.assertEqual(mark_negation('Sin embargo llegó tarde'), 'sin_embargo llego tarde')
        self.assertEqual(
            mark_negation('no uno dos tres cuatro cinco seis'),
            'no no_uno no_dos no_tres no_cuatro no_cinco seis',
        )

    def test_the_sentence_it_shows_is_copied_from_the_review(self):
        reader = train(self.training, CONFIGS[0])
        for example in self.dev:
            for read in (reader.read(example.text), rules.read(example.text)):
                self.assertEqual(set(read), set(ASPECTS))
                for aspect, (label, sentence) in ((a, (r.label, r.sentence)) for a, r in read.items()):
                    with self.subTest(id=example.id, aspect=aspect):
                        self.assertEqual(label == NONE, sentence == '')
                        self.assertIn(sentence, example.text)
        self.assertEqual(reader.read('👍'), {aspect: Reading(NONE) for aspect in ASPECTS})

    def test_it_learns_from_its_labels(self):
        """Trained with the labels of other reviews, the same model falls apart: the score is not luck."""
        shuffled = [
            replace(example, mentions=tuple(
                replace(mention, quote=split_sentences(example.text)[0])
                # 5 and 486 have no common factor: all the reviews but two get the labels of another one.
                for mention in self.training[i * 5 % len(self.training)].mentions
            ))
            for i, example in enumerate(self.training)
        ]
        scores = {
            name: measure(self.dev, train(examples, CONFIGS[-1]))['macro_f1'][MODEL][ALL]
            for name, examples in (('right', self.training), ('shuffled', shuffled))
        }
        self.assertLess(scores['shuffled'], 0.4, scores)
        self.assertGreater(scores['right'], 0.7, scores)


class ScoresTests(SimpleTestCase):
    gold = [[BAD, NONE, NONE, GOOD], [BAD, NONE, NONE, GOOD], [GOOD, NONE, NONE, NONE], [NONE] * 4]
    predicted = [[BAD, NONE, NONE, GOOD], [GOOD, NONE, NONE, GOOD], [GOOD, NONE, NONE, NONE], [NONE] * 4]

    def test_macro_f1_by_hand(self):
        self.assertEqual(macro_f1(self.gold, self.predicted), {
            'puntualidad': 0.778,  # GOOD and BAD: one right and one wrong, 0.667 each. NONE: 1.
            'limpieza': 0.333,  # NONE: 1. Nobody says well or badly: 0 each.
            'buen trato': 0.333,
            'honradez': 0.667,  # GOOD and NONE: 1 each. BAD: 0.
            ALL: 0.528,
        })

    def test_the_complaint_read_as_praise_is_counted(self):
        counts = answers(self.gold, self.predicted)
        self.assertEqual(counts['puntualidad'][BAD], {GOOD: 1, BAD: 1, NONE: 0})
        self.assertEqual(counts['honradez'][BAD], {GOOD: 0, BAD: 0, NONE: 0})
        self.assertEqual(counts[ALL], {
            GOOD: {GOOD: 3, BAD: 0, NONE: 0}, BAD: {GOOD: 1, BAD: 1, NONE: 0}, NONE: {GOOD: 0, BAD: 0, NONE: 11},
        })

    def test_the_bootstrap_of_the_same_answers_is_zero(self):
        intervals = paired_bootstrap(self.gold, self.predicted, self.predicted, samples=50)
        self.assertEqual(set(map(tuple, intervals.values())), {(0.0, 0.0)})

    def test_the_bootstrap_by_hand(self):
        """With five equal reviews every resample is the same, and the interval is the difference."""
        gold = [[BAD, GOOD, NONE, NONE]] * 5
        wrong = [[GOOD, GOOD, NONE, NONE]] * 5
        self.assertEqual(paired_bootstrap(gold, gold, wrong, samples=50), {
            'puntualidad': [0.333, 0.333],  # BAD is right, 1/3, against nothing right, 0.
            'limpieza': [0.0, 0.0],
            'buen trato': [0.0, 0.0],
            'honradez': [0.0, 0.0],
            ALL: [0.083, 0.083],
            'bad_as_bad': [1.0, 1.0],
            'bad_as_good': [-1.0, -1.0],
        })

    def test_a_right_answer_can_show_the_wrong_sentence(self):
        example = Example(
            'x', 'dev', 'directa', 'Llegó tarde. Cobró caro.', (Mention('puntualidad', BAD, 'Llegó tarde'),),
        )
        nothing = {aspect: Reading(NONE) for aspect in ASPECTS}
        readings = [
            {**nothing, 'puntualidad': Reading(BAD, sentence)} for sentence in ('Llegó tarde.', 'Cobró caro.')
        ]
        self.assertEqual(right_sentences([example] * 2, readings), {'right': 1, 'of': 2})


class QualityTests(SimpleTestCase):
    """The baseline: fails if a change to the reviews, the word lists or the model makes a method worse."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.report, cls.baseline = run(), load_baseline()

    def test_the_chosen_configuration_is_the_baseline_one(self):
        self.assertEqual(self.report['chosen'], self.baseline['config'])

    def test_macro_f1_does_not_drop(self):
        for split in ('dev', 'test'):
            for method in METHODS:
                with self.subTest(split=split, method=method):
                    self.assertGreaterEqual(
                        self.report['splits'][split]['macro_f1'][method][ALL],
                        self.baseline['macro_f1'][split][method] - self.baseline['tolerance'],
                    )

    def test_no_more_complaints_are_read_as_praise(self):
        for split in ('dev', 'test'):
            for method in METHODS:
                with self.subTest(split=split, method=method):
                    self.assertLessEqual(
                        self.report['splits'][split]['answers'][method][ALL][BAD][GOOD],
                        self.baseline['complaints_read_as_praise'][split][method],
                    )

    def test_what_the_baseline_says_of_the_reviews_and_of_the_rules(self):
        """The admin panel shows how many reviews there are and whether each method can be told from the rules."""
        for split, part in self.report['splits'].items():
            self.assertEqual(part['reviews'], self.baseline['reviews'][split])
            self.assertEqual(sum(part['answers'][RULES][ALL][BAD].values()), self.baseline['complaints'][split])
            for metric, name in (('macro_f1', ALL), ('complaints_read_as_praise', 'bad_as_good')):
                for method, expected in self.baseline['minus_rules'][metric][split].items():
                    with self.subTest(split=split, metric=metric, method=method):
                        for edge, value in zip(part['minus_rules'][method][name], expected):
                            self.assertAlmostEqual(edge, value, delta=self.baseline['tolerance'])

    def test_the_report_has_the_splits_and_the_failures(self):
        text = markdown(self.report)
        self.assertIn(f"**{self.report['chosen']}**", text)
        for split, part in self.report['splits'].items():
            self.assertIn(f"## {split} ({part['reviews']} reseñas)", text)
            for error in part['errors']:
                self.assertIn(f"`{error['id']}`", text)
