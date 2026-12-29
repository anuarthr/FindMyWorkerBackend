"""Qué hace un mensaje en la conversación: acepta, rechaza, lo deja para luego u ofrece otra cosa (sin red ni base)."""
from django.test import SimpleTestCase

from agreements.messages import DEAL, FINE, NO_ANSWER, YES, read
from agreements.values import DATE, MATERIALS, PRICE, TIME, TOPICS

from .helpers import chat


def said(*written):
    """Lo que dice el último mensaje"""
    conversation = chat(*written)
    return read(conversation)[len(conversation.lines)]


class YesAndNoTests(SimpleTestCase):

    def test_how_much_a_yes_takes(self):
        for text, expected in (
            ('sí', YES), ('Sí señora', YES), ('claro que sí', YES), ('ajá', YES), ('listo', FINE), ('Uff bueno, dale', FINE),
            ('ok', FINE), ('👍', FINE), ('Vale', FINE), ('me parece', DEAL), ('Listo, hagámosle', DEAL), ('lo espero', DEAL),
            ('de una', DEAL), ('gracias', NO_ANSWER), ('no', NO_ANSWER), ('buenas tardes', NO_ANSWER), ('¿listo?', NO_ANSWER),
            ('vale 80 mil', NO_ANSWER), ('me parece caro', NO_ANSWER), ('no me parece', NO_ANSWER),
            ('no me sirve', NO_ANSWER), ('de una vez le digo', NO_ANSWER), ('si puede', NO_ANSWER),
        ):
            with self.subTest(text=text):
                self.assertEqual(said(f'c: {text}').yes, expected)

    def test_a_no(self):
        for text in ('no', 'No señor', 'no gracias'):
            with self.subTest(text=text):
                self.assertTrue(said(f'c: {text}').no)
        for text in ('Uy, muy caro', 'no me sirve', 'por ese precio no', 'imposible', 'no puedo'):
            with self.subTest(text=text):
                self.assertTrue(said(f'c: {text}').refuses)

    def test_a_no_that_turns_nothing_down(self):
        for text in (
            'no hay problema', '55 y no se hable más', 'menos de 80 no puedo', 'el sábado, si no llueve', 'no se preocupe',
            '¿no puede antes?', 'cómo no',
        ):
            with self.subTest(text=text):
                message = said(f't: {text}')
                self.assertFalse(message.no or message.refuses)
                self.assertEqual(message.denied, ())

    def test_leaving_it_for_later_is_not_a_yes(self):
        for text in ('Listo, lo pienso y le aviso', 'voy a consultarlo con mi esposo', 'déjeme ver', 'depende', 'ok, me avisa'):
            with self.subTest(text=text):
                message = said(f'c: {text}')
                self.assertTrue(message.later)
                self.assertEqual(message.yes, NO_ANSWER)
        self.assertFalse(said('t: le aviso cuando llegue').later)

    def test_taking_back_an_agreement(self):
        for text, topics in (
            ('qué pena, no voy a poder ir', (DATE, TIME)), ('toca cancelar la visita', (DATE, TIME)),
            ('ya no lo necesito', TOPICS), ('ya conseguí a otro', TOPICS),
            # En Colombia, cancelar también es pagar.
            ('¿cómo le cancelo?', ()), ('no puedo contestar ahora', ()),
        ):
            with self.subTest(text=text):
                self.assertEqual(said(f'c: {text}').calls_off, topics)


class OffersTests(SimpleTestCase):

    def offered(self, *written):
        return [(offer.topic, offer.asked) for offer in said(*written).offers]

    def test_what_a_message_puts_on_the_table(self):
        self.assertEqual(
            self.offered('t: Son 80 mil con los materiales. ¿Puede el sábado a las 8?'),
            [(PRICE, False), (DATE, True), (TIME, True), (MATERIALS, True)],
        )

    def test_a_value_with_a_no_is_not_an_offer(self):
        message = said('t: Hoy no puedo, mañana sí')
        self.assertEqual([offer.reading.date.isoformat() for offer in message.offers], ['2026-11-14'])
        self.assertEqual([reading.date.isoformat() for reading in message.denied], ['2026-11-13'])

    def test_a_question_with_a_no_is_still_an_offer(self):
        self.assertEqual(self.offered('c: ¿No puede el sábado?'), [(DATE, True)])

    def test_a_limit_is_not_a_no_to_its_day(self):
        for text, denied in (('antes del viernes no puedo', 0), ('antes de las 10 no puedo', 1), ('el viernes no puedo', 1)):
            with self.subTest(text=text):
                message = said(f't: {text}')
                self.assertEqual((len(message.denied), message.refuses), (denied, False))

    def test_days_and_amounts_of_other_things(self):
        for text in (
            'le pago el viernes', 'le escribo mañana', 'le hago la orden esta noche', 'trabajo hasta las 12',
            'le adelanto 50 mil', 'el domicilio son 10 mil', 'somos 4',
        ):
            with self.subTest(text=text):
                self.assertEqual(self.offered(f'c: {text}'), [])

    def test_two_days_to_choose_from(self):
        self.assertTrue(said('t: Puedo el sábado o el domingo').either)
        self.assertFalse(said('t: Voy mañana a mirar y el martes empiezo').either)
        self.assertFalse(said('t: ¿Lo hago yo o llama a otro? Voy el martes').either)


class TurnsTests(SimpleTestCase):

    def test_what_the_other_person_said_before(self):
        conversation = chat('c: ¿Cuánto cobra?', 'c: ¿La hora?', 't: 35 mil', 't: ¿Tiene escalera?', 'c: Sí')
        messages = read(conversation)
        self.assertEqual([messages[number].turn for number in range(1, 6)], [0, 0, 1, 1, 2])
        self.assertEqual([messages[number].before for number in (1, 3, 4)], ['', *['¿cuanto cobra? ¿la hora?'] * 2])
        self.assertEqual([messages[number].asked for number in (1, 3, 5)], [False, True, True])

    def test_asking_what_the_person_thinks_is_not_another_question(self):
        self.assertTrue(said('t: Son 80 mil. ¿Es en el centro?', 'c: sí').asked)
        for question in ('¿Le parece?', '¿Le queda bien?', '¿Listo?'):
            with self.subTest(question=question):
                self.assertFalse(said(f't: Son 80 mil. {question}', 'c: sí').asked)
