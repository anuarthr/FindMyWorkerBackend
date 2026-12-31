"""
The trade classifier (IA-08, intake/classifier): its data, its scores and the
baseline CI holds it to. No database and no network.
"""
from collections import Counter
from dataclasses import replace

from django.test import SimpleTestCase

from intake.classifier.dataset import PROFESSIONS, load_evaluation, load_training, search_profession
from intake.classifier.evaluate import load_baseline, near_copies, paired_bootstrap, run, scores
from intake.classifier.model import CONFIGS, train


class TrainingDataTests(SimpleTestCase):
    def setUp(self):
        self.examples = load_training()

    def test_every_example_has_a_trade_of_the_app(self):
        self.assertEqual({e.profession for e in self.examples}, set(PROFESSIONS))

    def test_ids_and_texts_are_unique(self):
        ids = Counter(e.id for e in self.examples)
        texts = Counter(e.text.strip().lower() for e in self.examples)
        self.assertEqual([i for i, n in ids.items() if n > 1], [])
        self.assertEqual([t for t, n in texts.items() if n > 1], [])

    def test_every_trade_has_enough_examples(self):
        counts = Counter(e.profession for e in self.examples)
        self.assertGreaterEqual(min(counts.values()), 40, counts)

    def test_other_says_which_trade_it_is(self):
        self.assertEqual([e.id for e in self.examples if e.profession == 'OTHER' and not e.kind], [])

    def test_no_training_example_is_a_near_copy_of_an_evaluation_one(self):
        pairs = near_copies(self.examples, load_evaluation())
        self.assertEqual(
            [f'{s} {t.id} «{t.text}» / {e.id} «{e.text}»' for s, t, e in pairs], [],
            'Rewrite these training examples: the score would measure memory, not the model.',
        )


class EvaluationDataTests(SimpleTestCase):
    def test_splits_are_the_ones_of_both_evaluation_sets(self):
        examples = load_evaluation()
        self.assertEqual(Counter(e.split for e in examples), {'dev': 97, 'test': 63})
        self.assertEqual(Counter(e.source for e in examples), {'search': 100, 'intake': 60})

    def test_out_of_scope_descriptions_are_left_out(self):
        self.assertNotIn('out-01', {e.id for e in load_evaluation()})

    def test_finer_search_trades_are_other(self):
        self.assertEqual(search_profession('plomeria'), 'PLUMBER')
        self.assertEqual(search_profession('cerrajeria'), 'OTHER')


class ScoreTests(SimpleTestCase):
    def test_scores_by_hand(self):
        gold = ['PLUMBER', 'PLUMBER', 'MASON', 'OTHER']
        predicted = ['PLUMBER', 'MASON', 'MASON', 'PLUMBER']
        also = [frozenset(), frozenset({'MASON'}), frozenset(), frozenset()]
        result = scores(gold, predicted, also)
        # PLUMBER: P 1/2, R 1/2, F1 0.5. MASON: P 1/2, R 1, F1 0.667. OTHER: 0.
        # The three trades without examples count 0 too: (0.5 + 0.667) / 6.
        self.assertEqual(result['macro_f1'], 0.194)
        self.assertEqual(result['accuracy'], 0.5)
        self.assertEqual(result['accuracy_with_also'], 0.75)

    def test_bootstrap_of_the_same_answers_is_zero(self):
        gold = ['PLUMBER', 'MASON', 'OTHER', 'PAINTER']
        self.assertEqual(paired_bootstrap(gold, gold, gold, samples=50), (0.0, 0.0))

    def test_the_model_learns_from_its_labels(self):
        """Trained on shuffled labels, the same model falls apart: the score is not luck."""
        examples = load_training()
        labels = [e.profession for e in examples]
        # 7 and 291 have no common factor: every label moves, and the blocks of
        # each trade end up mixed.
        shuffled = [replace(e, profession=labels[(i * 7) % len(labels)]) for i, e in enumerate(examples)]
        dev = load_evaluation('dev')
        model = train(shuffled, CONFIGS[-1])
        result = scores([e.profession for e in dev], list(model.predict([e.text for e in dev])))
        self.assertLess(result['macro_f1'], 0.4)


class QualityTests(SimpleTestCase):
    """The baseline: fails if a change to the data or the model makes it worse."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.report = run()
        cls.baseline = load_baseline()

    def test_the_chosen_configuration_is_the_baseline_one(self):
        self.assertEqual(self.report['chosen'], self.baseline['config'])

    def test_macro_f1_does_not_drop(self):
        for split in ('dev', 'test'):
            with self.subTest(split=split):
                measured = self.report['splits'][split]['all']['classifier']['macro_f1']
                self.assertGreaterEqual(
                    measured, self.baseline['macro_f1'][split] - self.baseline['tolerance'],
                )

    def test_what_the_baseline_says_of_the_rules(self):
        """The admin panel shows them next to the classifier, with the interval of the difference."""
        baseline, tolerance = self.baseline, self.baseline['tolerance']
        for split, part in self.report['splits'].items():
            with self.subTest(split=split):
                rules = part['all']['rules']
                self.assertEqual(rules['n'], baseline['texts'][split])
                self.assertAlmostEqual(rules['macro_f1'], baseline['rules_macro_f1'][split], delta=tolerance)
                for edge, value in zip(part['classifier_minus_rules'], baseline['classifier_minus_rules'][split]):
                    self.assertAlmostEqual(edge, value, delta=tolerance)
