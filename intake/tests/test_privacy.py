"""Los datos personales salen de la descripción antes de llegar al modelo."""
from django.test import SimpleTestCase

from intake.eval.dataset import load_descriptions
from intake.privacy import redact
from intake.prompts import build_user_message


class RedactTests(SimpleTestCase):

    def test_colombian_phones(self):
        cases = [
            ('Llámame al 300 123 4567', 'Llámame al [teléfono]'),
            ('cel: 3001234567.', 'cel: [teléfono].'),
            ('whatsapp +57 315-555-0101', 'whatsapp [teléfono]'),
            ('fijo 605 4321234', 'fijo [teléfono]'),
        ]
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(redact(text), (expected, {'phone': 1}))

    def test_emails_and_links(self):
        text = 'Escríbeme a ana.perez+casa@example.com o mira https://ejemplo.com/obra y www.algo.co'
        self.assertEqual(
            redact(text),
            ('Escríbeme a [correo] o mira [enlace] y [enlace]', {'email': 1, 'link': 2}),
        )

    def test_bare_domains_but_not_a_missing_space(self):
        self.assertEqual(redact('entra a ofertas-falsas.com.co ya')[0], 'entra a [enlace] ya')
        self.assertEqual(redact('Se dañó la cocina.Me urge')[0], 'Se dañó la cocina.Me urge')

    def test_street_addresses(self):
        for address in ('calle 15 # 3-20', 'Cra. 5 No. 12-34', 'carrera 4B #22-10', 'Mz 3 casa 12', 'Diagonal 21 n° 7'):
            with self.subTest(address=address):
                self.assertEqual(redact(f'vivo en la {address}, cerca')[0], 'vivo en la [dirección], cerca')

    def test_a_street_alone_is_not_an_address(self):
        text = 'en la calle 22 no hay luz desde ayer'
        self.assertEqual(redact(text), (text, {}))

    def test_identity_and_account_numbers(self):
        self.assertEqual(redact('mi cédula es 1.082.345.678')[0], 'mi cédula es [número]')
        self.assertEqual(redact('cuenta 0123456789')[0], 'cuenta [número]')

    def test_prices_measures_and_years_stay(self):
        for text in (
            'tengo $1.500.000 de presupuesto',
            'me cobraron 1.500.000 pesos',
            'son 40 metros cuadrados',
            'un Spark 2015',
            'unos 250 mil',
            'apto 302 torre 4',
        ):
            with self.subTest(text=text):
                self.assertEqual(redact(text), (text, {}))


class EvaluationSetPrivacyTests(SimpleTestCase):

    def test_what_the_model_receives_has_no_personal_data_left(self):
        for item in load_descriptions():
            message = build_user_message(redact(item.text)[0])
            with self.subTest(item=item.id):
                self.assertEqual(redact(message)[1], {})

    def test_the_made_up_contact_data_never_reaches_the_model(self):
        texts = {item.id: item.text for item in load_descriptions() if 'pii' in item.tags}
        phone_and_address = build_user_message(redact(texts['plu-05'])[0])
        self.assertNotIn('300 000 0000', phone_and_address)
        self.assertNotIn('# 3-20', phone_and_address)
        self.assertIn('[teléfono]', phone_and_address)
        self.assertIn('[dirección]', phone_and_address)
        email = build_user_message(redact(texts['ele-05'])[0])
        self.assertNotIn('@', email)
        self.assertIn('[correo]', email)
