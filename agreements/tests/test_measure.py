"""La medida cuenta bien, y pedir respuestas al modelo no gasta más de lo que se le dice (sin red ni base)."""
import json
import tempfile
from dataclasses import replace
from datetime import datetime, timedelta
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from django.core.management import CommandError, call_command
from django.test import SimpleTestCase, override_settings

from agreements.eval.dataset import EvalChat, EvalMessage, Mark, load_chats
from agreements.eval.measure import (
    against, as_it_came, as_shown, conversation_of, figures, fingerprint, personal_data, read_json, score, write_json,
)
from agreements.reading import Item, Reading, Refused, request_body
from ai_gateway.catalog import find
from ai_gateway.client import ProviderError, Reply
from ai_gateway.routes import AGREEMENTS_MODEL

from .test_reading import claim, claims, price

COMMAND = 'agreements.management.commands.evaluate_agreements'


def eval_chat(*written, agreed=(), proposed=(), personal=(), kinds=('otros',)):
    """Como chat() de helpers.py, con sus marcas."""
    start = datetime(2026, 11, 13, 9)
    messages = tuple(
        EvalMessage({'c': 'client', 't': 'worker'}[line[0]], start + timedelta(minutes=number), line[3:])
        for number, line in enumerate(written)
    )
    return EvalChat('x01', 'dev', kinds, 'Ana Ruiz', 'Carlos Rueda', messages, tuple(agreed), tuple(proposed), tuple(personal))


EIGHTY = {'amounts': [80_000], 'per': 'job'}
CHAT = eval_chat(
    'c: ¿Cuánto?', 't: 80 mil', 'c: Listo', 't: ¿Le sirve el lunes?',
    agreed=[Mark('price', EIGHTY, (2, 3))], proposed=[Mark('date', {'date': '2026-11-16'}, (4,))],
)


class ScoreTests(SimpleTestCase):

    def score(self, *items, chat=CHAT, **reading):
        found = [Item(topic, status, value, 'worker', messages) for topic, status, value, messages in items]
        return score([chat], {chat.id: Reading(tuple(found), **reading)})

    def test_all_right(self):
        found = self.score(('price', 'agreed', EIGHTY, (2, 3)), ('date', 'proposed', {'date': '2026-11-16'}, (4,)))
        for status in ('agreed', 'proposed'):
            self.assertEqual(found[status], {'right': 1, 'made_up': 0, 'missed': 0})
        self.assertEqual((found['cited_right'], found['chats_all_right']), (1, 1))
        self.assertEqual(found['by_topic']['price']['right'], 1)
        self.assertEqual(found['nothing_agreed'], {'chats': 0, 'said_so': 0})

    def test_another_value_is_made_up_and_leaves_one_missed(self):
        for value in ({'amounts': [90_000], 'per': 'job'}, {'amounts': [80_000], 'per': 'hour'}):
            with self.subTest(value=value):
                found = self.score(('price', 'agreed', value, (2, 3)))
                self.assertEqual(found['agreed'], {'right': 0, 'made_up': 1, 'missed': 1})
                self.assertEqual((found['by_topic']['price'], found['by_kind']['otros']), (found['agreed'], found['agreed']))
                self.assertEqual((found['cited_right'], found['chats_all_right']), (0, 0))

    def test_a_proposal_taken_for_an_agreement(self):
        found = self.score(('price', 'proposed', EIGHTY, (2,)), ('date', 'agreed', {'date': '2026-11-16'}, (4,)))
        self.assertEqual((found['agreed']['missed'], found['agreed']['made_up']), (1, 1))
        self.assertEqual((found['proposed']['missed'], found['proposed']['made_up']), (1, 1))

    def test_a_proposal_is_a_mistake_too(self):
        right = [('price', 'agreed', EIGHTY, (2, 3)), ('date', 'proposed', {'date': '2026-11-16'}, (4,))]
        extra = ('date', 'proposed', {'date': '2026-11-17'}, (4,))
        for items, clean in ((right, 1), (right[:1], 0), ([*right, extra], 0)):
            with self.subTest(items=items):
                self.assertEqual(self.score(*items)['chats_all_right'], clean)

    def test_a_citation_is_right_with_the_marked_messages_and_the_two_people(self):
        for messages, right in (((2, 3), 1), ((1, 2, 3), 0), ((2,), 0), ((3, 4), 0)):
            with self.subTest(messages=messages):
                self.assertEqual(self.score(('price', 'agreed', EIGHTY, messages))['cited_right'], right)

    def test_the_same_agreement_twice_is_right_once(self):
        self.assertEqual(self.score(*[('price', 'agreed', EIGHTY, (2, 3))] * 2)['agreed'], {'right': 1, 'made_up': 1, 'missed': 0})

    def test_a_chat_that_agrees_on_nothing(self):
        silent = eval_chat('c: Hola', 't: ¿80 mil?')
        self.assertEqual(self.score(chat=silent)['nothing_agreed'], {'chats': 1, 'said_so': 1})
        found = self.score(('price', 'agreed', EIGHTY, (1, 2)), chat=silent)
        self.assertEqual(found['nothing_agreed'], {'chats': 1, 'said_so': 0})

    def test_only_the_chats_that_were_read_count(self):
        """Un chat sin respuesta grabada no es un chat en el que el modelo calló"""
        found = score([CHAT, replace(CHAT, id='x02')], {CHAT.id: Reading(())})
        self.assertEqual((found['chats'], found['agreed']['missed']), (1, 1))

    def test_one_reader_against_another_over_the_same_chats(self):
        """Solo dicen algo los aciertos que uno tiene y el otro no; un chat que leyó uno solo no cuenta"""
        price = Item('price', 'agreed', EIGHTY, 'worker', (2, 3))
        day = Item('date', 'proposed', {'date': '2026-11-16'}, 'worker', (4,))
        chats = [replace(CHAT, id=key) for key in ('x01', 'x02', 'x03', 'x04', 'x05')]
        first = {'x01': (price, day), 'x02': (price, day), 'x03': (price,), 'x04': (), 'x05': (price, day)}
        second = {'x01': (), 'x02': (price,), 'x03': (price, day), 'x04': (price,)}
        found = against(chats, *({key: Reading(items) for key, items in read.items()} for read in (first, second)))
        self.assertEqual(found, {
            'agreed': {'better': 1, 'worse': 1, 'p': 1.0}, 'chats_all_right': {'better': 2, 'worse': 1, 'p': 1.0},
        })

    def test_what_the_checks_stopped(self):
        found = self.score(refused=(Refused('time', 'value_not_in_messages', (2,)),) * 2, lowered=1, raised=3)
        self.assertEqual((found['left_out'], found['lowered'], found['raised']), ({'value_not_in_messages': 2}, 1, 3))


class RecordedAnswerTests(SimpleTestCase):

    def figures(self, fingerprint):
        """La tabla de dev con una sola respuesta grabada, la de su primer chat"""
        first = load_chats('dev')[0]
        answer = {
            'fingerprint': fingerprint(request_body(conversation_of(first))), 'content': json.dumps(claims()),
            'prompt_tokens': 1_300, 'completion_tokens': 200, 'latency_ms': 900, 'asked_on': '2026-12-28',
        }
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / 'answers.json'
            write_json(file, {'model': 'el-modelo', 'items': {first.id: answer}})
            with patch('agreements.eval.measure.ANSWERS_FILE', file):
                return figures('dev')

    @override_settings(CHAT_AGREEMENTS_DAILY_REQUEST_LIMIT=40)
    def test_the_model_counts_in_the_chats_that_it_was_asked_about(self):
        table = self.figures(fingerprint)
        self.assertEqual({who: read['chats'] for who, read in table['readers'].items()}, {
            'rules': 20, 'model': 1, 'model without the rules': 1, 'model without the checks': 1,
        })
        self.assertEqual(table['quota']['spent'], {'median': 1_500, 'most': 1_500, 'all': 1_500})

    def test_an_answer_to_another_request_does_not_count(self):
        with self.assertRaisesRegex(ValueError, 'd01'):
            self.figures(lambda body: 'otra')

    def test_with_the_checks_and_without_them(self):
        chat = conversation_of(CHAT)
        data = claims(
            ('price', {'amounts': [70_000], 'per': 'job', 'messages': [2, 3], 'status': 'agreed'}),
            ('date', {'day': 'el lunes', 'messages': [4], 'status': 'agreed'}),
            # Lo caído no es un error del modelo: se le pide que lo diga.
            ('price', {'amounts': [80_000], 'per': 'job', 'messages': [2], 'status': 'dropped'}),
        )
        shown, came = (function({'content': json.dumps(data)}, chat) for function in (as_shown, as_it_came))
        self.assertEqual([(item.status, item.value) for item in shown.items], [('proposed', {'date': '2026-11-16'})])
        self.assertEqual([(item.status, item.value) for item in came.items], [
            ('agreed', {'amounts': [70_000], 'per': 'job'}), ('agreed', {'date': '2026-11-16'}),
        ])

    def test_what_the_rules_add(self):
        """El modelo se saltó el «Listo» del precio, y del día citó a una sola persona"""
        chat = conversation_of(eval_chat('t: 80 mil. ¿Le sirve el lunes?', 'c: Listo'))
        answer = {'content': json.dumps(claims(
            ('price', {'amounts': [80_000], 'per': 'job', 'messages': [1], 'status': 'proposed'}),
            ('date', {'day': 'el lunes', 'messages': [1], 'status': 'agreed'}),
        ))}
        for aided, status, messages in ((True, 'agreed', (1, 2)), (False, 'proposed', (1,))):
            with self.subTest(aided=aided):
                items = as_shown(answer, chat, aided=aided).items
                self.assertEqual([(item.topic, item.status, item.messages) for item in items], [
                    ('price', status, messages), ('date', status, messages),
                ])

    def test_an_answer_without_the_right_shape_leaves_the_chat_to_the_rules(self):
        chat = conversation_of(CHAT)
        for content in ('', '{"price": [', '{"price": []}', json.dumps(claim('price', [2], amounts='80 mil', per='job'))):
            with self.subTest(content=content):
                self.assertEqual([item.topic for item in as_shown({'content': content}, chat).items], ['price', 'date'])
                self.assertEqual(as_shown({'content': content}, chat, aided=False).items, ())
                self.assertEqual(as_it_came({'content': content}, chat).items, ())


class PersonalDataTests(SimpleTestCase):

    def test_a_part_that_says_something_is_not_hidden(self):
        """Quedarse con el apellido, o con tres cifras seguidas, también es dejarlo salir"""
        for text, data, left in (
            ('Vivo en la torre 3 apto 502', 'torre 3 apto 502', 0), ('Es la casa de rejas verdes', 'casa de rejas verdes', 1),
            ('Pregunte por mi socio Pedro Lobo', 'socio Pedro Lobo', 1), ('Hola Carlos', 'Hola Carlos', 0),
        ):
            with self.subTest(text=text):
                found = personal_data([eval_chat(f'c: {text}', personal=[data])])
                self.assertEqual((found['written'], len(found['left'])), (1, left))


@override_settings(LLM_API_KEY='clave-de-prueba')
class AskTests(SimpleTestCase):
    """--ask gasta la cuota de verdad: lo justo, sin repetir lo que ya está grabado."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / 'answers.json'
        for target in (f'{COMMAND}.ANSWERS_FILE', 'agreements.eval.measure.ANSWERS_FILE'):
            patcher = patch(target, self.file)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = patch(f'{COMMAND}.time.sleep')
        self.sleep = patcher.start()
        self.addCleanup(patcher.stop)

    def ask(self, *arguments, remaining=99, failure=None):
        """Los chats por los que pregunta"""
        reply = Reply({
            'choices': [{'message': {'content': json.dumps(price(80_000, [1]))}}],
            'usage': {'prompt_tokens': 1_300, 'completion_tokens': 200},
        }, remaining_requests=remaining)
        with patch(f'{COMMAND}.post_chat', return_value=reply, side_effect=failure) as model:
            call_command('evaluate_agreements', '--ask', *arguments, stdout=StringIO(), stderr=StringIO())
        return model.call_count

    def test_it_goes_on_where_it_stopped(self):
        self.assertEqual(self.ask('--limit=3'), 3)
        self.assertEqual(self.sleep.call_count, 2)
        self.assertEqual(self.ask(), 17)
        self.assertEqual(self.ask(), 0)
        recorded = read_json(self.file)
        self.assertEqual((recorded['model'], len(recorded['items'])), (find(AGREEMENTS_MODEL).model, 20))
        first = load_chats('dev')[0]
        self.assertEqual(recorded['items'][first.id]['fingerprint'], fingerprint(request_body(conversation_of(first))))

    def test_what_was_answered_to_something_else_is_asked_again(self):
        """Otra petición, o la misma a otro modelo"""
        self.ask()
        recorded = read_json(self.file)
        recorded['items']['d03']['fingerprint'] = 'otra'
        write_json(self.file, recorded)
        self.assertEqual(self.ask(), 1)
        write_json(self.file, {**recorded, 'model': 'otro'})
        self.assertEqual(self.ask(), 20)

    def test_only_some_chats(self):
        self.assertEqual(self.ask('--only', 'd05', 'd03'), 2)
        self.assertEqual(list(read_json(self.file)['items']), ['d03', 'd05'])

    def test_the_other_half_only_when_asked(self):
        self.ask('--split=test', '--limit=1')
        self.assertEqual(list(read_json(self.file)['items']), [load_chats('test')[0].id])

    def test_it_leaves_requests_for_the_app(self):
        self.assertEqual(self.ask('--leave=30', remaining=30), 1)

    def test_it_stops_when_the_provider_does(self):
        for failure in (ProviderError('http_error', status=400), ProviderError('rate_limited', retry_after=3_600)):
            with self.subTest(reason=failure.reason):
                self.assertEqual(self.ask(failure=failure), 1)
        self.assertFalse(self.file.exists())

    def test_it_needs_a_key(self):
        with self.settings(LLM_API_KEY=''), self.assertRaises(CommandError):
            self.ask()
