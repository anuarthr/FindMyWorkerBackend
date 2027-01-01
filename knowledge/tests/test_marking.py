"""La página donde la gente marca si cada frase está en el texto que cita (sin red ni base)."""
import json
import re
from unittest.mock import patch

from django.test import SimpleTestCase

from knowledge.eval.sentences import MARK_WORDS, marking_page, read_marks, written_answers


class MarkingPageTests(SimpleTestCase):
    """Con las frases de ajuste: las otras no las lee nadie hasta que el revisor está elegido"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.answers = written_answers('dev')
        cls.page = marking_page('dev')
        data = re.search(r'<script type="application/json"[^>]*>(.*?)</script>', cls.page, re.DOTALL).group(1)
        cls.parts = json.loads(data)

    def test_each_sentence_once_and_each_answer_together(self):
        written = {sentence.id: sentence for answer in self.answers.values() for sentence in answer}
        shown = [item for part in self.parts for item in part]
        self.assertEqual(sorted(item['id'] for item in shown), sorted(written))
        for before, item in zip([None, *shown], shown):
            sentence = written[item['id']]
            self.assertEqual((item['text'], len(item['passages'])), (sentence.text, len(sentence.passages)))
            if sentence.number > 1:
                self.assertEqual((written[before['id']].question_id, item['before'][-1]), (sentence.question_id, before['text']))
        self.assertLessEqual(abs(len(self.parts[0]) - len(self.parts[1])), 4)

    def test_it_says_nothing_of_the_marks_nor_of_where_a_sentence_comes_from(self):
        for item in (item for part in self.parts for item in part):
            self.assertEqual(set(item), {'id', 'question', 'before', 'text', 'passages'})
        self.assertNotIn('"q0', self.page)

    def test_the_texts_cannot_break_the_page(self):
        self.assertNotIn('__DATA__', self.page)
        with patch('knowledge.eval.sentences.heading', return_value='</script><b>'):
            self.assertEqual(marking_page('dev').count('</script>'), self.page.count('</script>'))


class CopiedMarksTests(SimpleTestCase):
    """El texto que una persona copia de la página y manda por un chat"""

    def setUp(self):
        self.first, self.second, *_ = [sentence.id for answer in written_answers('dev').values() for sentence in answer]

    def test_the_marks_and_the_comments_come_back(self):
        text = f'Marcas de Ana, la de abajo, 2 frases\n{self.first} en parte 41s: falta decir 12s: eso\n\n {self.second} sí \n'
        self.assertEqual(read_marks(text, 'dev'), (
            {self.first: 'partly', self.second: 'yes'}, {self.first: 'falta decir 12s: eso'},
        ))

    def test_what_is_not_the_whole_text_is_not_read(self):
        for text in (
            f'Marcas de Ana, 2 frases\n{self.first} sí',  # cortado
            f'{self.first} sí\n{self.second} no',  # sin la primera línea
            f'Marcas de Ana, 1 frase\n{self.first} quizá',
            'Marcas de Ana, 1 frase\n000000 sí',  # no es una de las frases
            f'Marcas de Ana, 2 frases\n{self.first} sí\n{self.first} no',
        ):
            with self.subTest(text=text), self.assertRaises(ValueError):
                read_marks(text, 'dev')

    def test_the_words_are_the_ones_the_page_writes(self):
        written = re.search(r'const DICHO = \{(.*?)\}', marking_page('dev')).group(1)
        self.assertEqual({word: mark for mark, word in re.findall(r"(\w+): '([^']+)'", written)}, MARK_WORDS)
