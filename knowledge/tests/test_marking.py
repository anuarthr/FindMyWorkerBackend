"""La página donde la gente marca si cada frase está en el texto que cita (sin red ni base)."""
import json
import re
from unittest.mock import patch

from django.test import SimpleTestCase

from knowledge.eval.sentences import marking_page, written_answers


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
