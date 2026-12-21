"""The arguments the model writes and the numbers in its reasons."""
from django.test import SimpleTestCase

from hiring_agent.tools import PROPOSE, REVIEWS, SEARCH, Review, ToolInputError, Worker, facts_line, is_grounded, parse

WORKER = Worker(
    id=7, first_name='Ana', last_name='Paz', profession='PAINTER', verified=True,
    rating=4.8, hourly_rate=45000, years=12, distance_km=2.3,
)
OPTION = {'trabajador_id': 7, 'razon': 'Buena'}


class ParseTests(SimpleTestCase):

    def test_a_search(self):
        self.assertEqual(
            parse(SEARCH, '{"consulta": " pintar  la sala ", "oficio": "PAINTER", "zona": null, "calificacion_minima": 4}'),
            {'consulta': 'pintar la sala', 'oficio': 'PAINTER', 'zona': None, 'calificacion_minima': 4.0},
        )

    def test_an_empty_choice_is_no_choice(self):
        self.assertIsNone(parse(SEARCH, {'consulta': 'pintar', 'zona': ''})['zona'])

    def test_bad_arguments(self):
        cases = [
            ('contratar', {}), (SEARCH, 'no es json'), (SEARCH, '[]'), (SEARCH, {}), (SEARCH, {'consulta': ' '}),
            (SEARCH, {'consulta': 3}), (SEARCH, {'consulta': 'x', 'ciudad': 'Bogotá'}),
            (SEARCH, {'consulta': 'x', 'oficio': 'PLOMERO'}), (SEARCH, {'consulta': 'x', 'zona': ['gaira']}),
            (SEARCH, {'consulta': 'x', 'calificacion_minima': 6}), (SEARCH, {'consulta': 'x', 'calificacion_minima': True}),
            (REVIEWS, {'trabajador_id': '7'}), (REVIEWS, {'trabajador_id': True}), (REVIEWS, {'trabajador_id': 0}),
            (PROPOSE, {'descripcion': 'corta', 'opciones': [OPTION]}),
            (PROPOSE, {'descripcion': 'Pintar la sala', 'opciones': []}),
            (PROPOSE, {'descripcion': 'Pintar la sala', 'opciones': [OPTION, OPTION]}),
            (PROPOSE, {'descripcion': 'Pintar la sala', 'opciones': [{'trabajador_id': 7}]}),
            (PROPOSE, {'descripcion': 'Pintar la sala', 'opciones': [{**OPTION, 'trabajador_id': n} for n in range(1, 5)]}),
        ]
        for name, arguments in cases:
            with self.subTest(name=name, arguments=arguments), self.assertRaises(ToolInputError):
                parse(name, arguments)

    def test_a_proposal_carries_no_personal_data(self):
        parsed = parse(PROPOSE, {'descripcion': 'Pintar la sala, llamar al 300 123 4567', 'opciones': [OPTION]})
        self.assertEqual(parsed['descripcion'], 'Pintar la sala, llamar al [teléfono]')


class GroundedTests(SimpleTestCase):

    def test_numbers_of_the_worker(self):
        for reason in (
            'Muy buena calificación', '4,8 de calificación', '4.8 estrellas', 'Cobra 45.000 pesos', 'Cobra 45,000',
            'Cobra 45000', 'Tiene 4.8 y cobra 45 000 COP', '12 años de experiencia', 'Está a 2,3 km',
        ):
            with self.subTest(reason=reason):
                self.assertTrue(is_grounded(reason, WORKER))

    def test_numbers_out_of_nowhere(self):
        for reason in ('4,9 de calificación', '15 años', 'Cobra 40.000', 'Cobra 40 000', '45 000 000 pesos', 'Llega en 10 minutos', '100% recomendado'):
            with self.subTest(reason=reason):
                self.assertFalse(is_grounded(reason, WORKER))

    def test_numbers_of_the_reviews_count_once_they_were_read(self):
        reviews = [Review(5, ''), Review(4, ''), Review(5, '')]
        self.assertFalse(is_grounded('Sus 3 reseñas son buenas', WORKER))
        self.assertTrue(is_grounded('Sus 3 reseñas son buenas', WORKER, reviews))

    def test_facts_line(self):
        self.assertEqual(facts_line(WORKER), 'Calificación 4,8, 45.000 pesos por hora, 12 años de experiencia, a 2,3 km.')
        self.assertEqual(facts_line(Worker(1, 'A', 'B', 'OTHER', True)), 'Sin datos todavía.')
