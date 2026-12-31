"""Lo que contestan las reglas, sin modelo: qué quedó acordado y qué sigue propuesto (sin red ni base)."""
import random
from datetime import timedelta

from django.test import SimpleTestCase

from agreements import messages
from agreements.rules import answer, read
from agreements.values import MATERIALS

from .helpers import chat

PINTADA = ('c: ¿Cuánto me cobra por pintar la sala?', 't: 250 mil')


def found(*written, **options):
    """[(tema, estado, valor, mensajes)], con el valor en corto"""
    reading = read(chat(*written, **options))
    # Las comprobaciones son la red: lo que las reglas entienden bien no tiene que caer en ella.
    assert (reading.refused, reading.lowered) == ((), 0), reading
    return [
        (item.topic, item.status, *(tuple(value) if isinstance(value, list) else value for value in item.value.values()),
         item.messages)
        for item in reading.items
    ]


class AgreedOrProposedTests(SimpleTestCase):

    def test_an_offer_that_nobody_takes_is_a_proposal(self):
        """Una pregunta y una propuesta, sin nadie que conteste"""
        self.assertEqual(found(
            'c: Hola, ¿cuándo podría venir a revisar el trabajo?',
            't: Buenos días, puedo ir mañana en la mañana entre 9 y 11. ¿Le queda bien?',
        ), [
            ('date', 'proposed', '2026-11-14', (2,)), ('time', 'proposed', 'between', ('09:00', '11:00'), (2,)),
        ])

    def test_it_takes_the_two_of_them(self):
        offer = 't: Son 90 mil y voy el sábado a las 8'
        self.assertEqual({status for _, status, *_ in found(offer)}, {'proposed'})
        self.assertEqual(found(offer, 'c: Listo'), [
            ('price', 'agreed', (90_000,), 'job', (1, 2)), ('date', 'agreed', '2026-11-14', (1, 2)),
            ('time', 'agreed', 'at', ('08:00',), (1, 2)),
        ])
        # Quien lo propuso no lo puede aceptar por el otro.
        self.assertEqual({status for _, status, *_ in found(offer, 't: Listo, entonces así queda')}, {'proposed'})

    def test_what_is_not_a_yes(self):
        for answer in ('gracias', 'lo pienso y le aviso', '¿90 mil?', '¿Y cuánto se demora?', 'buenas tardes'):
            with self.subTest(answer=answer):
                self.assertEqual(
                    [(topic, status) for topic, status, *_ in found('t: Son 90 mil', f'c: {answer}')], [('price', 'proposed')],
                )

    def test_an_offer_turned_down_does_not_stand(self):
        for answer in ('No señor', 'Uy, muy caro', 'por ese precio no puedo', '90 no'):
            with self.subTest(answer=answer):
                self.assertEqual(found('t: Son 90 mil', f'c: {answer}'), [])

    def test_a_yes_to_another_question(self):
        for answer in ('Sí', 'No'):
            with self.subTest(answer=answer):
                self.assertEqual(
                    found('t: Son 90 mil. ¿Vive en Gaira?', f'c: {answer}'), [('price', 'proposed', (90_000,), 'job', (1,))],
                )
        self.assertEqual(found('t: Son 90 mil. ¿Le parece?', 'c: Sí')[0][1], 'agreed')

    def test_several_prices_in_a_message(self):
        """A «con material 200 mil y sin material 120», un «listo» no dice cuál: mejor callar que inventar"""
        two = 't: Con material son 200 mil y sin material 120 mil'
        for written in (
            [two, 'c: Listo'], ['t: Son 90 mil', two, 'c: Listo'], ['c: ¿Me lo deja en 100 mil?', two, 'c: Listo'],
            ['t: Son 60 mil la mano de obra y 25 mil la pieza', 'c: Listo'],
            ['t: Con material son 200 mil, 120 mil sin material', 'c: Listo'],
        ):
            with self.subTest(written=written):
                self.assertEqual(found(*written), [])
        # Lo que ya estaba acordado sigue estándolo.
        self.assertEqual(found('t: Son 120 mil', 'c: Listo', two, 'c: Listo'), [('price', 'agreed', (120_000,), 'job', (1, 2))])
        self.assertEqual(found(two, 'c: Listo, los 200 mil', 't: Perfecto'), [('price', 'agreed', (200_000,), 'job', (2, 3))])

    def test_the_price_among_other_amounts(self):
        for written, pesos in (
            (['t: El tubo solo vale 25 mil. En 90 mil se lo hago', 'c: Listo'], 90_000),
            (['t: Son 100 mil, 50 mil para empezar y 50 mil al terminar', 'c: Listo'], 100_000),
            (['t: Son 100 mil', 'c: Listo, 50 ahora y 50 al terminar'], 100_000),
            (['t: Son 90 mil, sí señora, 90 mil', 'c: Listo'], 90_000),
        ):
            with self.subTest(written=written):
                self.assertEqual(found(*written), [('price', 'agreed', (pesos,), 'job', (1, 2))])
        self.assertEqual(
            found('t: Son 100 mil', 'c: 100 mil es mucho, le doy 80 mil', 't: Listo'),
            [('price', 'agreed', (80_000,), 'job', (2, 3))],
        )

    def test_a_yes_that_comes_too_late(self):
        """Tras tres turnos hablando de otra cosa, un «listo» ya no es para el precio"""
        talk = ('t: Son 90 mil', 'c: ¿Vive lejos?', 't: En Gaira', 'c: ¿Trabaja los domingos?', 't: No, ese día descanso')
        self.assertEqual(found(*talk, 'c: Ah, listo'), [('price', 'proposed', (90_000,), 'job', (1,))])
        self.assertEqual(found(*talk[:3], 'c: Ah, listo'), [('price', 'agreed', (90_000,), 'job', (1, 4))])

    def test_a_no_to_the_day_says_nothing_of_the_price(self):
        self.assertEqual(found('t: Son 90 mil y voy el sábado', 'c: No, el domingo'), [
            ('price', 'proposed', (90_000,), 'job', (1,)), ('date', 'proposed', '2026-11-15', (2,)),
        ])

    def test_who_put_it_off_has_to_say_it_clearly(self):
        put_off = ('t: Son 90 mil', 'c: déjeme pensarlo', 't: Listo, me avisa')
        self.assertEqual(found(*put_off, 'c: Ok')[0][1], 'proposed')
        self.assertEqual(found(*put_off, 'c: Hagámosle')[0][1], 'agreed')

    def test_who_repeats_it_does_not_agree_it_again(self):
        self.assertEqual(
            found('t: Son 90 mil', 'c: Listo', 't: Entonces los 90 mil', 'c: Sí señor'),
            [('price', 'agreed', (90_000,), 'job', (1, 2))],
        )

    def test_a_chat_that_agrees_on_nothing(self):
        self.assertEqual(found('c: Hola', 't: Buenas, ¿en qué le ayudo?', 'c: Se dañó la chapa', 't: Mándeme una foto'), [])
        self.assertEqual(found(), [])

    def test_who_proposed_it(self):
        items = read(chat('c: ¿Puede venir el lunes?', 't: Claro que sí. Son 90 mil', 'c: Dale')).items
        self.assertEqual([(item.topic, item.side) for item in items], [('price', 'worker'), ('date', 'client')])


class HagglingTests(SimpleTestCase):

    def test_only_the_price_that_both_took(self):
        self.assertEqual(found(
            *PINTADA, 'c: Uy no, muy caro. ¿Me lo deja en 180?', 't: No me da. En 220 se lo hago', 'c: 200', 't: Dale, 200',
        ), [('price', 'agreed', (200_000,), 'job', (5, 6))])

    def test_a_price_without_an_answer(self):
        self.assertEqual(found(*PINTADA, 'c: ¿Y en 180?'), [('price', 'proposed', (180_000,), 'job', (3,))])

    def test_millions_said_in_short(self):
        self.assertEqual(
            found('t: 2.500.000', 'c: dos trescientos', 't: dos cuatrocientos', 'c: listo'),
            [('price', 'agreed', (2_400_000,), 'job', (3, 4))],
        )
        # «$2.300», al lado de dos millones y medio, no son dos mil pesos.
        self.assertEqual(found('t: 2.500.000', 'c: $2.300', 't: Listo'), [('price', 'agreed', (2_300_000,), 'job', (2, 3))])

    def test_a_number_that_is_not_a_price(self):
        self.assertEqual(found('t: 40 mil', 'c: Listo, ¿a qué hora viene?', 't: 10', 'c: ok'), [
            ('price', 'agreed', (40_000,), 'job', (1, 2)), ('time', 'agreed', 'at', ('10:00',), (3, 4)),
        ])
        # Ni 9.000 ni nueve millones están cerca de los 80 mil que se hablaban.
        self.assertEqual(found('t: 80 mil', 'c: Listo', 't: Bueno 9'), [('price', 'agreed', (80_000,), 'job', (1, 2))])
        self.assertEqual(found('t: ¿Cuántos puntos son?', 'c: 12'), [])

    def test_what_the_price_is_for_can_be_in_the_question(self):
        self.assertEqual(
            found('c: ¿Cuánto cobra la hora?', 't: 35 mil', 'c: ¿Y cuántas horas serían?', 't: Unas 4', 'c: Me parece'),
            [('price', 'agreed', (35_000,), 'hour', (2, 5))],
        )


class ChangesTests(SimpleTestCase):
    booked = ('t: Voy el jueves a las 7', 'c: Listo')

    def test_the_last_day_that_both_took(self):
        moved = (*self.booked, 't: Qué pena, el jueves no alcanzo. ¿Lo pasamos para el viernes?')
        self.assertEqual(
            [item for item in found(*moved) if item[0] == 'date'],
            [('date', 'agreed', '2026-11-19', (1, 2)), ('date', 'proposed', '2026-11-20', (3,))],
        )
        self.assertEqual(
            [item for item in found(*moved, 'c: Bueno') if item[0] == 'date'], [('date', 'agreed', '2026-11-20', (3, 4))],
        )

    def test_the_visit_is_moved_and_not_called_off(self):
        moved = found(*self.booked, 't: Qué pena, no voy a poder ir el jueves. ¿Le sirve el viernes?')
        self.assertEqual(
            [item for item in moved if item[0] == 'date'],
            [('date', 'agreed', '2026-11-19', (1, 2)), ('date', 'proposed', '2026-11-20', (3,))],
        )

    def test_a_change_that_is_turned_down(self):
        self.assertEqual(
            [item for item in found(*self.booked, 't: ¿Lo pasamos para el viernes?', 'c: No, el jueves') if item[0] == 'date'],
            [('date', 'agreed', '2026-11-19', (1, 2))],
        )

    def test_what_is_called_off_is_no_longer_agreed(self):
        self.assertEqual(found('t: 80 mil', 'c: Listo', *self.booked, 't: Qué pena, no voy a poder ir'), [
            ('price', 'agreed', (80_000,), 'job', (1, 2)),
        ])
        self.assertEqual(found('t: 80 mil', 'c: Listo', *self.booked, 'c: Ya conseguí a otro'), [])

    def test_two_visits(self):
        self.assertEqual(
            [item[2] for item in found('t: Voy mañana a mirar y el martes empiezo', 'c: Listo')], ['2026-11-14', '2026-11-17'],
        )

    def test_two_days_to_choose_from(self):
        offer = 't: Puedo el sábado o el domingo'
        self.assertEqual({status for _, status, *_ in found(offer, 'c: Listo')}, {'proposed'})
        self.assertEqual(found(offer, 'c: El domingo mejor'), [('date', 'agreed', '2026-11-15', (1, 2))])
        self.assertEqual(found('t: Puedo el lunes, el martes o el jueves'), [])

    def test_the_part_of_the_day_and_the_hour(self):
        self.assertEqual(found('c: ¿Puede en la noche, tipo 8?'), [('time', 'proposed', 'at', ('20:00',), (1,))])
        self.assertEqual(found('t: Llego a las 9', 'c: Perfecto, en la mañana'), [('time', 'agreed', 'at', ('09:00',), (1, 2))])
        self.assertEqual(found('c: ¿Puede el viernes?', 't: Antes del viernes no puedo'), [('date', 'proposed', '2026-11-20', (1,))])
        self.assertEqual(found('c: ¿Puede antes de las 10?', 't: Antes de las 10 no puedo'), [])


class MaterialsTests(SimpleTestCase):

    def who(self, *written):
        return [item for item in found(*written) if item[0] == MATERIALS]

    def test_who_puts_them(self):
        self.assertEqual(self.who('t: 90 mil con materiales', 'c: Listo'), [('materials', 'agreed', 'included', (1, 2))])
        self.assertEqual(
            self.who('c: ¿Los materiales van incluidos?', 't: No, eso va aparte', 'c: ok'),
            [('materials', 'agreed', 'apart', (2, 3))],
        )
        self.assertEqual(
            self.who('c: ¿La pintura la compro yo o la trae usted?', 't: La compra usted', 'c: Bueno'),
            [('materials', 'agreed', 'client', (2, 3))],
        )

    def test_without_materials_leaves_two_ways_open(self):
        self.assertEqual(self.who('t: 90 mil la mano de obra', 'c: Listo'), [])


class ShapeTests(SimpleTestCase):

    def test_the_same_shape_that_the_model_is_asked_for(self):
        conversation = chat('t: Son 80 mil', 'c: Listo. ¿Puede mañana?')
        said = answer(conversation, messages.read(conversation))
        self.assertEqual(said, {
            'price': [{'amounts': [80_000], 'per': 'job', 'said_in': [1], 'accepted_in': [2], 'status': 'agreed'}],
            'date': [{'day': '2026-11-14', 'said_in': [2], 'accepted_in': [], 'status': 'proposed'}],
            'time': [], 'materials': [],
        })


class AnyTextTests(SimpleTestCase):

    def test_no_text_breaks_it(self):
        """Lo escribe cualquiera: aquí, piezas de las que se leen, puestas al azar"""
        pieces = (
            "0 1 8 12 24 31 45 80 300 2300 10000 1.200.000 1'200.000 80,5 1.2.3 99999999999999999999 $0 $80 % / 31/11 29/2 12/13 "
            '2026-13-40 24:00 8:61 : , . ; ? ¿ " - … 👍 M3 M12 trabajador: cliente: mil k lucas millon y medio media un una '
            'veinte cien doscientos ochenta la el las a en por de entre hasta desde antes no sí o pero hoy mañana lunes otro '
            'semana ocho días primero febrero tarde mediodía pm a.m. listo ok gracias me parece voy pensar caro materiales '
            'incluidos aparte sin usted yo compro hora el metro cada punto cobro son cuánto qué'
        ).split()
        chance = random.Random(7)
        for _ in range(80):
            written = [
                f'{chance.choice("ct")}: ' + ' '.join(chance.choices(pieces, k=chance.randint(1, 14)))
                for _ in range(chance.randint(1, 12))
            ]
            with self.subTest(written=written):
                read(chat(*written, every=timedelta(hours=7)))
