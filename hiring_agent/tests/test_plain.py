"""What the model writes, as the person reads it."""
from django.test import SimpleTestCase

from hiring_agent.plain import plain
from hiring_agent.tools import Worker

MARTA = Worker(2, 'Marta', 'Pérez', 'PLUMBER', True)


class PlainTests(SimpleTestCase):

    def test_names_instead_of_marks_and_numbers(self):
        cases = {
            # As gpt-oss-20b wrote it on 2026-12-23.
            'El que cobra menos por hora es **Marta P.** (trabajador_id 2), con una tarifa de **35 000 COP/hora**.':
                'El que cobra menos por hora es Marta P., con una tarifa de 35.000 COP/hora.',
            # And on 2026-12-24.
            '6 años de experiencia, tarifa 35,000 COP/hora': '6 años de experiencia, tarifa 35.000 COP/hora',
            'Entre 1,200,000 y 45.000.': 'Entre 1.200.000 y 45.000.',
            'La más barata (trabajador_id: 2)': 'La más barata (Marta P.)',
            'El trabajador_id 2 cobra menos': 'Marta P. cobra menos',
            'Te sirve el trabajador_id 2.': 'Te sirve Marta P.',
            '## Opciones\n* `Marta P.`\n* __Otra__': 'Opciones\n- Marta P.\n- Otra',
            # Nobody has that number: between brackets the sentence does without it.
            'Te sirve (trabajador_id 9)': 'Te sirve',
            'El trabajador_id 9 te sirve': 'El trabajador_id 9 te sirve',
            # What a person would also write stays.
            'El trabajador 2 está a 3 km (4,5 estrellas)': 'El trabajador 2 está a 3 km (4,5 estrellas)',
            'Un tubo de 0,125 y otro de 1,5; llama al 421 1234': 'Un tubo de 0,125 y otro de 1,5; llama al 421 1234',
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(plain(text, {MARTA.id: MARTA}), expected)
