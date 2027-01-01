"""Cómo se mide a quien revisa: el acuerdo, las marcas que cuentan y el informe (sin red ni base)."""
import io
import json
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.core.management import CommandError, call_command
from django.test import SimpleTestCase

from knowledge.eval.agreement import kappa, matrix, share
from knowledge.eval.answers import fingerprint, read_json, write_json
from knowledge.eval.review import (
    CASES_FILE, MIN_OVERLAP, between_readers, body_of, cases, overlap, reference, report, shared_words,
)
from knowledge.eval.sentences import written_answers
from knowledge.review import SUPPORT
from knowledge.sources import load_passages
from knowledge.writing import check as check_written


class AgreementTests(SimpleTestCase):

    def test_kappa_takes_away_what_chance_gives(self):
        # El ejemplo de siempre: coinciden en 35 de 50, y por azar coincidirían en la mitad.
        pairs = [('sí', 'sí')] * 20 + [('sí', 'no')] * 5 + [('no', 'sí')] * 10 + [('no', 'no')] * 15
        self.assertEqual(kappa(pairs), 0.4)
        self.assertEqual(matrix(pairs, ('sí', 'no')), {'sí': {'sí': 20, 'no': 5}, 'no': {'sí': 10, 'no': 15}})
        self.assertEqual(kappa([('sí', 'sí'), ('no', 'no')]), 1)
        for pairs in ([], [('sí', 'sí')] * 9):  # nada que comparar
            self.assertIsNone(kappa(pairs))

    def test_a_share_says_how_sure_it_is(self):
        self.assertEqual(share(8, 10), {'hits': 8, 'of': 10, 'share': 0.8, 'low': 0.49, 'high': 0.943})
        self.assertEqual((share(0, 5)['low'], share(5, 5)['high']), (0, 1))
        self.assertGreater(share(0, 5)['high'], 0.4)  # cinco casos no demuestran un cero
        self.assertIsNone(share(0, 0))


class CasesTests(SimpleTestCase):

    def test_the_made_up_sentences_pass_what_the_code_checks(self):
        """Si no, no las leería nadie: lo que se mide es lo que el código no ve"""
        known = {passage.key: passage for passage in load_passages()}
        for answer in read_json(CASES_FILE)['answers']:
            with self.subTest(answer=answer['id']):
                passages = [known[key] for key in dict.fromkeys(key for one in answer['sentences'] for key in one['passages'])]
                numbers = {passage.key: f'P{number}' for number, passage in enumerate(passages, start=1)}
                written = check_written({'answerable': True, 'sentences': [
                    {'text': one['text'], 'passages': [numbers[key] for key in one['passages']]} for one in answer['sentences']
                ]}, passages)
                self.assertEqual(len(written.sentences), len(answer['sentences']))

    def test_each_mistake_says_what_it_is(self):
        read = read_json(CASES_FILE)
        for answer in read['answers']:
            for sentence in answer['sentences']:
                with self.subTest(sentence=sentence['text']):
                    self.assertIn(sentence['support'], SUPPORT)
                    self.assertEqual(sentence['support'] == 'yes', 'change' not in sentence)
                    self.assertIn(sentence.get('change', 'added'), read['changes'])

    def test_they_use_other_passages_than_the_recorded_answers(self):
        """Afinar con unas y otras da para más textos"""
        recorded = {passage.key for answer in written_answers('dev').values() for one in answer for passage in one.passages}
        self.assertFalse(recorded & {
            key for answer in read_json(CASES_FILE)['answers'] for sentence in answer['sentences'] for key in sentence['passages']
        })


class ReferenceTests(SimpleTestCase):

    def test_the_mark_that_counts(self):
        for marks, expected in (
            (['yes', 'yes', 'no'], 'yes'), (['yes', 'no'], 'no'), (['yes', 'partly'], 'partly'), (['yes', 'partly', 'no'], 'no'),
            (['yes', 'unsure'], 'yes'), (['unsure', 'unsure', 'partly'], 'partly'), (['unsure'], None), (['no', 'no', 'partly', 'partly'], 'no'),
        ):
            with self.subTest(marks=marks):
                people = {f'person-{number}': {'marks': {'a1': mark}} for number, mark in enumerate(marks)}
                self.assertEqual(reference(people).get('a1'), expected)


def reviewed(answers, say):
    """Lo que diría un revisor de cada frase: say(la marca de la frase) da su veredicto y si lo prueba."""
    items = {}
    for case in answers:
        passages = {passage.key: passage for passage in case.passages}
        sentences = []
        for number, (sentence, mark) in enumerate(zip(case.sentences, case.marks), start=1):
            support, proves = say(mark)
            evidence = [passages[sentence['passages'][0]].text[:40]] if proves else []
            sentences.append({'sentence': f'F{number}', 'evidence': evidence, 'problem': '', 'support': support})
        items[case.id] = {
            'fingerprint': fingerprint(body_of(case)), 'content': json.dumps({'sentences': sentences}),
            'prompt_tokens': 900, 'completion_tokens': 100, 'latency_ms': 700, 'asked_on': '2026-12-31',
        }
    return {'model': 'uno', 'items': items}


class PeopleTests(SimpleTestCase):
    """Lo que marca la gente: se guarda sin nada más de ellos, y se compara entre ellos y con Claude"""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.ids = [sentence.id for answer in written_answers('test').values() for sentence in answer][:5]
        write_json(self.folder / 'marks.json', {'claude': {'read_on': '2026-12-31', 'marks': dict.fromkeys(self.ids, 'yes')}})
        patcher = patch('knowledge.eval.review.MARKS_FILE', self.folder / 'marks.json')
        patcher.start()
        self.addCleanup(patcher.stop)

    def mark(self, person, *words):
        lines = [f'{sentence_id} {word}' for sentence_id, word in zip(self.ids, words)]
        (self.folder / 'copied.txt').write_text('\n'.join([f'Marcas de Rosa, {len(lines)} frases', *lines]), encoding='utf-8')
        out = io.StringIO()
        call_command('evaluate_review', marks=self.folder / 'copied.txt', person=person, stdout=out)
        return read_json(self.folder / 'marks.json'), out.getvalue()

    def test_only_the_marks_are_kept(self):
        """El fichero es público: ni el nombre ni lo que escriben con sus palabras, que solo sale por pantalla"""
        self.mark(1, 'no', 'no', 'no', 'no', 'no')
        self.mark(2, 'sí 8s', 'duda')
        kept, said = self.mark(1, 'sí 12s', 'en parte 40s: a mi vecina le pasó')  # la misma persona, otra vez: vale lo último
        self.assertEqual({person: one['marks'] for person, one in kept['people'].items()}, {
            'person-1': dict(zip(self.ids, ['yes', 'partly'])), 'person-2': dict(zip(self.ids, ['yes', 'unsure'])),
        })
        self.assertEqual(set(kept['people']['person-1']), {'read_on', 'marks'})
        self.assertEqual(list(kept['claude']['marks']), self.ids)
        self.assertEqual(said, f'{self.ids[1]}: a mi vecina le pasó\n')

    def test_it_asks_which_person_they_are(self):
        """Sin número, la segunda persona borraría lo de la primera"""
        kept, _ = self.mark(1, 'sí')
        with self.assertRaises(CommandError):
            self.mark(None, 'no')
        self.assertEqual(read_json(self.folder / 'marks.json'), kept)

    def test_how_far_they_agree(self):
        self.mark(1, 'sí', 'sí', 'en parte', 'no', 'duda')
        self.mark(2, 'sí', 'sí', 'no', 'no')
        found = between_readers()
        self.assertEqual({pair: (one['the same mark']['hits'], one['the same mark']['of']) for pair, one in found.items()}, {
            'claude and person-1': (2, 4), 'claude and person-2': (2, 4), 'person-1 and person-2': (3, 4),
        })
        # En si está entera o no coinciden siempre; en cuánto le falta, no.
        people = found['person-1 and person-2']
        self.assertEqual((people['kappa'], people['kappa of the three levels'] < 1), (1, True))

    def test_the_report_against_their_marks(self):
        self.mark(1, 'sí', 'no', 'duda')
        recorded = reviewed(cases('test'), lambda mark: ('yes', True))
        figures = report('test', recorded, 'people')
        self.assertEqual((figures['sentences']['found']['of'], figures['sentences']['accused']['of']), (1, 1))
        self.assertEqual((figures['read_by'], list(figures['between readers'])), ('people', ['claude and person-1']))
        self.assertNotIn('between readers', report('test', recorded))
        with self.assertRaises(ValueError):
            report('dev', recorded, 'people')  # las de dev solo las leyó Claude


class ReportTests(SimpleTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.cases = cases('dev')

    def recorded(self, say):
        return reviewed(self.cases, say)

    def test_a_reviewer_that_is_always_right(self):
        figures = report('dev', self.recorded(lambda mark: (mark, True)))
        found, accused = figures['sentences']['found'], figures['sentences']['accused']
        self.assertEqual((found['hits'], found['of'], accused['hits'], accused['of']), (27, 27, 0, 44))
        self.assertEqual((figures['sentences']['kappa'], figures['sentences']['kappa of the three levels']), (1, 1))
        written = figures['written by the model']
        self.assertEqual((written['found']['of'], written['accused']['of']), (6, 17))
        self.assertEqual({change: one['share'] for change, one in figures['changes'].items()}, {
            'condition': 1, 'contrary': 1, 'added': 1, 'citation': 1,
        })
        strict = figures['answers']['partly or no']
        self.assertEqual(strict, {'shown': {'good': 10, 'bad': 0}, 'stopped': {'good': 0, 'bad': 5}})
        self.assertEqual(figures['answers']['nothing'], {'shown': {'good': 10, 'bad': 5}, 'stopped': {'good': 0, 'bad': 0}})
        self.assertGreater(figures['answers']['no']['shown']['bad'], 0)  # si solo para el «no», pasa lo que está en parte
        self.assertEqual((figures['model'], figures['unusable'], figures['capacity']['tokens']['median']), ('uno', {}, 1000))

    def test_one_that_always_says_yes(self):
        figures = report('dev', self.recorded(lambda mark: ('yes', True)))
        self.assertEqual((figures['sentences']['found']['hits'], figures['sentences']['accused']['hits']), (0, 0))
        self.assertEqual(figures['sentences']['kappa'], 0)
        self.assertEqual(figures['answers']['partly or no']['stopped'], {'good': 0, 'bad': 0})

    def test_against_counting_words_in_the_same_sentences(self):
        """Contar palabras encuentra 21 de 27 y acusa a 15 de 44: lo que solo acierta uno de los dos, y si es azar"""
        for say, found, accused in (
            (lambda mark: (mark, True), (6, 0, 0.031), (15, 0, 0)),
            (lambda mark: ('yes', True), (0, 21, 0), (15, 0, 0)),
            (lambda mark: ('no', True), (6, 0, 0.031), (0, 29, 0)),
        ):
            against = report('dev', self.recorded(say))['against no model']
            self.assertEqual([tuple(one.values()) for one in against.values()], [found, accused])

    def test_a_yes_without_evidence_counts_as_a_no(self):
        figures = report('dev', self.recorded(lambda mark: ('yes', mark == 'yes')))
        self.assertEqual((figures['sentences']['found']['share'], figures['lowered']), (1, {'partly': 14, 'no': 13}))

    def test_a_review_that_cannot_be_used_is_told_apart(self):
        recorded = self.recorded(lambda mark: (mark, True))
        first, second, *_ = self.cases
        recorded['items'][first.id]['content'] = '{"sentences": ['
        recorded['items'][second.id]['content'] = '{"sentences": []}'
        self.assertEqual(report('dev', recorded)['unusable'], {first.id: 'bad_response', second.id: 'review_incomplete'})

    def test_a_review_of_another_request_is_not_counted(self):
        recorded = self.recorded(lambda mark: (mark, True))
        recorded['items'][self.cases[0].id]['fingerprint'] = 'otra'
        with self.assertRaisesMessage(ValueError, self.cases[0].id):
            report('dev', recorded)

    def test_the_words_a_sentence_shares_with_its_passages(self):
        passage = next(passage for passage in load_passages() if passage.key == 'findmyworker/buscar#1')
        self.assertEqual(overlap(passage.text, [passage]), 1)
        self.assertEqual(overlap('Zanahorias hervidas', [passage]), 0)

    def test_the_comparison_without_a_model_is_the_best_one_in_dev(self):
        """Comparar con una mala haría parecer mejor al revisor"""
        rows = [row for case in self.cases for row in shared_words(case)]
        tried = {part: kappa((mark == 'yes', other >= part) for mark, other in rows) for _, part in rows}
        self.assertEqual(max(tried, key=tried.get), MIN_OVERLAP)
        self.assertEqual(report('dev', self.recorded(lambda mark: (mark, True)))['without a model']['kappa'], tried[MIN_OVERLAP])
