"""Qué precios, días, horas y materiales se leen en un texto de chat (sin red ni base)."""
from datetime import date

from django.test import SimpleTestCase

from agreements.values import (
    AFTER, AFTERNOON, APART, AT, BEFORE, BETWEEN, CLIENT, DAY, EVENING, HOUR, INCLUDED, JOB, METER, MORNING, UNIT,
    amounts, charged_by, days, moments, names_materials, plain, supplied_by,
)

FRIDAY = date(2026, 11, 13)


class PlainTests(SimpleTestCase):

    def test_numbers_in_words_become_digits(self):
        for text, expected in (
            ('Doscientos ochenta mil', '280 mil'), ('ÓSCAR, mañana', 'oscar, manana'), ('a la una y media', 'a la 1 y media'),
            ('un millón', '1 millon'), ('una puerta', 'una puerta'), ('9 a. m.', '9 am.'), ('veinte por ciento', '20 %'),
        ):
            with self.subTest(text=text):
                self.assertEqual(plain(text), expected)

    def test_twice_is_the_same_as_once(self):
        """Los trozos de un mensaje ya pasaron por aquí cuando se vuelven a leer"""
        for text in ('Doscientos ochenta mil', 'a la una y media', 'un millón y medio, a las 9 a. m.'):
            self.assertEqual(plain(plain(text)), plain(text))


class AmountsTests(SimpleTestCase):

    def read(self, text):
        return amounts(plain(text))

    def test_money_as_it_is_written_in_a_chat(self):
        for text, pesos in (
            ('80 mil', 80_000), ('80k', 80_000), ('80.000', 80_000), ('$ 80.000', 80_000), ('80000 pesos', 80_000),
            ('ochenta mil', 80_000), ('doscientos ochenta mil', 280_000), ('60 lucas', 60_000), ('1.200.000', 1_200_000),
            ("1'200.000", 1_200_000), ('un millón doscientos', 1_200_000), ('un millón y medio', 1_500_000),
            ('medio millón', 500_000), ('2,5 millones', 2_500_000), ('dos palos', 2_000_000), ('$80', 80_000),
            ('Le doy 50', 50_000), ('me lo deja en 70', 70_000), ('son los 230', 230_000),
        ):
            with self.subTest(text=text):
                self.assertEqual([amount.pesos for amount in self.read(text) if amount.clear], [pesos])

    def test_a_bare_number_may_be_money(self):
        """«80» pueden ser 80 mil, y «uno ochenta», 180 mil: se lee, pero no está claro"""
        for text, pesos in (('80', 80_000), ('dos trescientos', 2_300_000), ('uno ochenta', 180_000), ('2.300', 2_300_000)):
            with self.subTest(text=text):
                found = self.read(text)
                self.assertIn(pesos, [amount.pesos for amount in found])
                self.assertFalse(any(amount.clear for amount in found))

    def test_a_range_is_one_price_with_two_ends(self):
        for text in ('entre 60 y 80 mil', 'de 60 mil a 80 mil', '60 a 80 mil'):
            with self.subTest(text=text):
                self.assertEqual([amount.pesos_said for amount in self.read(text)], [[60_000, 80_000]])
        self.assertEqual([amount.pesos_said for amount in self.read('60 mil y 80 mil')], [[60_000], [80_000]])

    def test_what_is_not_money(self):
        for text in (
            '4 ventanas', 'un cuarto de 3x4', '15 metros', 'a las 8', 'el 5 de diciembre', 'tubo de 1/2', 'un 20 %', '8:30',
            'gratis, 0 pesos', '40 de materiales', '99999999999999999999',
        ):
            with self.subTest(text=text):
                self.assertEqual(self.read(text), [])

    def test_what_the_price_is_for(self):
        for text, per in (
            ('35 mil la hora', HOUR), ('la hora a 35 mil', HOUR), ('120 mil el día', DAY), ('20 mil el metro', METER),
            ('cada punto le sale en 45 mil', UNIT), ('45 mil por punto', UNIT), ('45 mil c/u', UNIT), ('90 mil', JOB),
            ('cada vez que voy son 30 mil', JOB),
        ):
            with self.subTest(text=text):
                self.assertEqual({amount.per for amount in self.read(text)}, {per})
        self.assertEqual(charged_by(plain('¿Y cuánto la hora?')), {HOUR})
        self.assertEqual(charged_by(plain('¿Y cuánto es?')), set())


class DaysTests(SimpleTestCase):

    def read(self, text, said_on=FRIDAY):
        return [day.date.isoformat() for day in days(plain(text), said_on)]

    def test_a_day_counted_from_the_message(self):
        for text, expected in (
            ('hoy', '2026-11-13'), ('esta tarde', '2026-11-13'), ('mañana', '2026-11-14'), ('pasado mañana', '2026-11-15'),
            ('el sábado', '2026-11-14'), ('el lunes', '2026-11-16'), ('el otro lunes', '2026-11-23'),
            ('el viernes', '2026-11-20'), ('el otro viernes', '2026-11-20'), ('el martes de la otra semana', '2026-11-17'),
            ('en 3 días', '2026-11-16'), ('en ocho días', '2026-11-20'), ('en quince días', '2026-11-27'),
            ('en dos semanas', '2026-11-27'), ('el 20', '2026-11-20'), ('el 5', '2026-12-05'), ('el lunes 16', '2026-11-16'),
            ('5 de diciembre', '2026-12-05'), ('7 de enero', '2027-01-07'), ('primero de diciembre', '2026-12-01'),
            ('15/12', '2026-12-15'), ('2026-12-15', '2026-12-15'),
        ):
            with self.subTest(text=text):
                self.assertEqual(self.read(text), [expected])

    def test_what_is_not_a_day(self):
        for text in (
            'la otra semana', 'los lunes', 'de lunes a viernes', 'el viernes pasado', 'en la mañana', 'hoy en día',
            'tubo de 1/2', '31 de noviembre', 'el lunes 17', 'el 8 mil', 'el 40',
        ):
            with self.subTest(text=text):
                self.assertEqual(self.read(text), [])

    def test_a_date_that_already_passed_is_not_a_plan(self):
        self.assertEqual(self.read('el 5 de diciembre le pagué', date(2026, 12, 20)), [])

    def test_the_end_of_the_year(self):
        self.assertEqual(self.read('el 2', date(2026, 12, 30)), ['2027-01-02'])
        self.assertEqual(self.read('el 31', date(2026, 11, 13)), ['2026-12-31'])


class MomentsTests(SimpleTestCase):

    def read(self, text):
        return [
            (moment.kind, [[f'{minute // 60}:{minute % 60:02d}' for minute in sorted(hour)] for hour in moment.hours])
            for moment in moments(plain(text))
        ]

    def test_an_hour(self):
        for text, expected in (
            ('a las 8', (AT, [['8:00', '20:00']])), ('a las 8 am', (AT, [['8:00']])), ('8 de la noche', (AT, [['20:00']])),
            # A las cuatro de la madrugada no va nadie.
            ('a las 4', (AT, [['16:00']])), ('a la una y media', (AT, [['13:30']])), ('3:15 pm', (AT, [['15:15']])),
            ('al mediodía', (AT, [['12:00']])), ('a las 14', (AT, [['14:00']])), ('tipo 11', (AT, [['11:00', '23:00']])),
            ('entre 2 y 4', (BETWEEN, [['14:00'], ['16:00']])), ('de 2 a 4', (BETWEEN, [['14:00'], ['16:00']])),
            ('después de las 2', (AFTER, [['14:00']])), ('a partir de las 2', (AFTER, [['14:00']])),
            ('de las 2 en adelante', (AFTER, [['14:00']])), ('antes de las 3', (BEFORE, [['15:00']])),
            ('en la mañana', (MORNING, [])), ('temprano', (MORNING, [])), ('por la tarde', (AFTERNOON, [])),
            ('esta noche', (EVENING, [])),
        ):
            with self.subTest(text=text):
                self.assertEqual(self.read(text), [expected])

    def test_what_is_not_an_hour(self):
        for text in ('80 mil', '3 horas', '4 ventanas', 'el viernes 18', '40', 'el 5 de enero', 'a las 25'):
            with self.subTest(text=text):
                self.assertEqual(self.read(text), [])


class MaterialsTests(SimpleTestCase):

    def test_who_puts_them(self):
        for text, by_client, expected in (
            ('90 con los materiales', False, {INCLUDED}), ('a todo costo', False, {INCLUDED}),
            ('los materiales aparte', False, {APART}), ('se los pago con factura', True, {APART}),
            ('la pintura la pone usted', False, {CLIENT}), ('la pintura la compro yo', True, {CLIENT}),
            ('las baldosas ya las tengo', True, {CLIENT}), ('la pintura la compro yo', False, {INCLUDED, APART}),
            ('solo la mano de obra', False, {APART, CLIENT}), ('¿la pintura la compro yo o la trae usted?', True,
                                                              {INCLUDED, APART, CLIENT}),
            ('se lo doy al llegar', True, set()), ('80 mil', False, set()),
        ):
            with self.subTest(text=text, by_client=by_client):
                self.assertEqual(supplied_by(plain(text), by_client), expected)

    def test_an_answer_does_not_repeat_what_it_talks_about(self):
        asked = plain('¿Los materiales van incluidos?')
        self.assertEqual(supplied_by('no, eso va aparte', False), set())
        self.assertEqual(supplied_by('no, eso va aparte', False, asked), {APART})
        self.assertEqual(supplied_by('los compro yo', True, asked), {CLIENT})
        self.assertTrue(names_materials(asked))
