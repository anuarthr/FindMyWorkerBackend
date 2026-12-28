"""Las conversaciones de la evaluación están bien marcadas (sin red ni base)."""
from collections import Counter

from django.test import SimpleTestCase

from agreements.eval.dataset import load_chats

VALUES = {'price': {'amounts', 'per'}, 'date': {'date'}, 'time': {'kind', 'hours'}, 'materials': {'who'}}


class ConversationsTests(SimpleTestCase):

    def test_two_halves_of_twenty(self):
        chats = load_chats()
        self.assertEqual(len({chat.id for chat in chats}), 40)
        self.assertEqual(Counter(chat.split for chat in chats), {'dev': 20, 'test': 20})
        self.assertEqual({chat.split for chat in load_chats('test')}, {'test'})

    def test_an_agreement_has_both_sides_and_a_proposal_only_one(self):
        for chat in load_chats():
            for marks, sides in ((chat.agreed, 2), (chat.proposed, 1)):
                for mark in marks:
                    with self.subTest(chat=chat.id, topic=mark.topic):
                        self.assertEqual(set(mark.value), VALUES[mark.topic])
                        self.assertTrue(all(1 <= number <= len(chat.messages) for number in mark.messages))
                        self.assertEqual(len({chat.messages[number - 1].side for number in mark.messages}), sides)

    def test_the_messages_go_in_order(self):
        for chat in load_chats():
            with self.subTest(chat=chat.id):
                moments = [message.at for message in chat.messages]
                self.assertEqual(moments, sorted(moments))

    def test_the_personal_data_is_written_in_the_messages(self):
        for chat in load_chats():
            text = '\n'.join(message.text for message in chat.messages)
            for data in chat.personal:
                with self.subTest(chat=chat.id, data=data):
                    self.assertIn(data, text)
