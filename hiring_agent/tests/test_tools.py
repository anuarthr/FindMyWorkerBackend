"""The arguments the model writes and the numbers in its reasons."""
from dataclasses import replace

from django.test import SimpleTestCase

from hiring_agent.asked import _QUALITIES, MEANING, Asked
from hiring_agent.tools import (
    PROPOSE,
    REVIEWS,
    SEARCH,
    Evidence,
    Review,
    SecondLook,
    ToolInputError,
    Worker,
    build_proposal,
    compares_well,
    facts_line,
    is_grounded,
    parse,
    workers_for_model,
)
from orders.review_aspects.aspects import ASPECTS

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
            (REVIEWS, {'trabajador_ids': ['7']}), (REVIEWS, {'trabajador_ids': [True]}), (REVIEWS, {'trabajador_ids': [0]}),
            (REVIEWS, {'trabajador_ids': 7}), (REVIEWS, {'trabajador_ids': []}), (REVIEWS, {'trabajador_ids': [1, 2, 3, 4]}),
            (PROPOSE, {'descripcion': 'Pintar la sala', 'opciones': [{**OPTION, 'cumple': 'tal vez'}]}),
            (PROPOSE, {'descripcion': 'Pintar la sala', 'opciones': [{**OPTION, 'nota': 'x'}]}),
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

    def test_the_model_does_not_know_who_is_a_sample(self):
        sample = replace(WORKER, is_demo=True)
        self.assertEqual(workers_for_model([sample]), workers_for_model([WORKER]))
        self.assertEqual(facts_line(sample), facts_line(WORKER))


def plumber(worker_id, rating, rate, years):
    return Worker(worker_id, 'A', 'B', 'PLUMBER', True, rating=rating, hourly_rate=rate, years=years)


class ComparisonTests(SimpleTestCase):

    shown = [plumber(1, 4.9, 60000, 20), plumber(2, 4.8, 45000, 12), plumber(3, 4.2, 35000, 6)]

    def test_comparisons_among_the_options_shown(self):
        cases = [
            (0, 'El mejor calificado y con más experiencia', True),
            (2, 'Tarifa más baja, pero menos experiencia', True),
            (1, 'Buena calificación y tarifa media', True),
            (1, 'Tarifa más baja (45,000 COP/h)', False),
            (1, 'El que cobra menos', False),
            (2, 'La calificación más alta', False),
            (2, 'Más experiencia que los demás', False),
            (0, 'El más cercano', False),
        ]
        for index, reason, expected in cases:
            with self.subTest(reason=reason):
                self.assertEqual(compares_well(reason, self.shown[index], self.shown), expected)

    def test_a_tie_counts(self):
        shown = [plumber(1, 4.9, 35000, 20), plumber(2, 4.8, 35000, 12)]
        self.assertTrue(compares_well('La tarifa más baja', shown[0], shown))

    def test_a_false_comparison_becomes_the_facts(self):
        evidence = Evidence(workers={worker.id: worker for worker in self.shown})
        proposal = build_proposal({'descripcion': 'Destapar', 'opciones': [
            {'trabajador_id': 2, 'razon': 'Tarifa más baja'}, {'trabajador_id': 3, 'razon': 'Tarifa más baja'},
        ]}, evidence)
        self.assertEqual([option.reason_kept for option in proposal.options], [False, True])


class AskedTests(SimpleTestCase):

    def test_what_the_code_understands(self):
        cases = {
            'Un plomero puntual': (None, 'puntualidad'), 'Que llegue a la hora': (None, 'puntualidad'),
            'el último me dejó esperando': (None, ''), '¿Quién deja todo más limpio?': (None, 'limpieza'),
            'Que no deje basura': (None, 'limpieza'), 'Alguien amable': (None, 'buen trato'),
            'Una persona de confianza': (None, 'honradez'), 'De 5 estrellas': (5.0, ''),
            'mínimo 4,5 estrellas y ordenado': (4.5, 'limpieza'), 'Limpiar el tanque del agua': (None, ''),
            'Se dañó un enchufe': (None, ''),
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                asked = Asked().listen(text)
                self.assertEqual((asked.minimum, asked.quality), expected)

    def test_the_qualities_are_the_ones_the_word_lists_read(self):
        self.assertEqual(set(_QUALITIES), set(ASPECTS))
        self.assertEqual(set(MEANING), set(ASPECTS))

    def test_it_stays_in_the_conversation_and_the_last_mention_wins(self):
        asked = Asked().listen('Mínimo 4 estrellas y puntual').listen('Mejor de 4,5 estrellas')
        self.assertEqual((asked.minimum, asked.quality), (4.5, 'puntualidad'))


class RequestTests(SimpleTestCase):

    def setUp(self):
        workers = [plumber(1, 4.9, 60000, 20), plumber(2, 4.8, 45000, 12), plumber(3, 4.2, 35000, 6)]
        self.evidence = Evidence(
            workers={worker.id: worker for worker in workers}, last_found=[1, 2, 3],
            reviews={1: [Review(5, 'El mejor, aunque llegó tarde.')], 2: [Review(5, '¡Muy puntual!')], 3: []},
        )

    def build(self, asked, *options, **extra):
        options = [
            {'trabajador_id': worker, 'razon': '', 'cumple': meets, 'prueba': quote} for worker, meets, quote in options
        ]
        return build_proposal(
            {'descripcion': 'Destapar el sanitario', 'opciones': options}, self.evidence, asked, **extra,
        )

    def ids(self, proposal):
        return [option.worker.id for option in proposal.options]

    def test_who_reaches_the_minimum_stays(self):
        proposal = self.build(Asked(minimum=4.5), (3, None, ''), (2, None, ''), (1, None, ''))
        self.assertEqual((self.ids(proposal), proposal.notice), ([2, 1], ''))

    def test_nobody_reaches_the_minimum(self):
        proposal = self.build(Asked(minimum=5.0), (1, None, ''), (2, None, ''))
        self.assertEqual(self.ids(proposal), [1, 2])
        self.assertEqual(
            proposal.notice,
            'Nadie de los que encontré llega a 5 estrellas. El mejor calificado de estas opciones tiene 4,9.',
        )

    def test_a_better_one_was_found_and_not_proposed(self):
        with self.assertRaisesMessage(ToolInputError, 'o más y 1, 2 sí llegan'):
            self.build(Asked(minimum=4.5), (3, None, ''))
        # Between two messages, one of them closed the account (memory.catch_up).
        del self.evidence.workers[1]
        with self.assertRaisesMessage(ToolInputError, 'o más y 2 sí llegan'):
            self.build(Asked(minimum=4.5), (3, None, ''))

    def test_the_verdict_orders_the_options(self):
        proposal = self.build(
            Asked(quality='puntualidad'), (1, 'no', 'llego tarde'), (3, 'sin_datos', ''), (2, 'si', 'muy puntual'),
        )
        self.assertEqual((self.ids(proposal), proposal.notice, proposal.quality), ([2, 3, 1], '', 'puntualidad'))
        self.assertEqual(proposal.options[2].review, 'El mejor, aunque llegó tarde.')

    def test_nobody_meets_the_quality(self):
        proposal = self.build(Asked(quality='puntualidad'), (3, 'sin_datos', ''), (1, 'no', 'llegó tarde'))
        self.assertEqual(proposal.notice, 'No encontré reseñas que confirmen puntualidad en estas opciones.')

    def test_the_verdict_needs_words_from_the_reviews(self):
        for option in ((2, None, ''), (2, 'si', ''), (2, 'si', 'siempre llega a la hora'), (3, 'si', 'puntual')):
            with self.subTest(option=option), self.assertRaises(ToolInputError):
                self.build(Asked(quality='puntualidad'), option)

    def test_a_doubtful_verdict_goes_back_once(self):
        """The failure of d15: «punctual» of whoever found the fault in ten minutes."""
        self.evidence.reviews[3] = [Review(5, 'Encontró el corto en diez minutos.')]
        options = [(3, 'si', 'en diez minutos'), (1, 'si', 'el mejor'), (2, 'sin_datos', '')]
        with self.assertRaises(SecondLook) as look:
            self.build(Asked(quality='puntualidad'), *options)
        doubts = ('de 3 no parece hablar', 'de 1 parece decir lo contrario', 'de 2 parece hablar', 'no trabajar rápido')
        for doubt in doubts:
            self.assertIn(doubt, str(look.exception))
        # Other people's words do not go inside a message of the application.
        self.assertNotIn('corto', str(look.exception))
        # The lists miss a lot: what the model says the second time stands.
        self.assertEqual(self.ids(self.build(Asked(quality='puntualidad'), *options)), [3, 1, 2])

    def test_a_complaint_left_out_goes_back_too(self):
        self.evidence.reviews[2].append(Review(4, 'Buen trabajo, pero la segunda vez llegó tarde.'))
        with self.assertRaisesMessage(SecondLook, 'una reseña de 2 parece decir lo contrario'):
            self.build(Asked(quality='puntualidad'), (2, 'si', 'muy puntual'))

    def test_each_quality_is_questioned_apart(self):
        self.evidence.questioned.add((3, 'puntualidad'))
        self.evidence.reviews[3] = [Review(5, 'Buen trabajo.')]
        option = (3, 'si', 'buen trabajo')
        self.assertEqual(self.ids(self.build(Asked(quality='puntualidad'), option)), [3])
        with self.assertRaises(SecondLook):
            self.build(Asked(quality='limpieza'), option)

    def test_what_is_not_questioned(self):
        self.evidence.reviews[3] = [Review(4, 'Buen trabajo.')]
        cases = [
            ((2, 'si', 'muy puntual'), {}), ((3, 'sin_datos', ''), {}),
            ((3, 'no', 'buen trabajo'), {}),  # half of the right ones would go back
            ((3, 'si', 'buen trabajo'), {'second_look': False}),  # no step left to answer
        ]
        for option, extra in cases:
            with self.subTest(option=option):
                self.assertEqual(self.build(Asked(quality='puntualidad'), option, **extra).options[0].meets, option[1])
        self.assertEqual(self.evidence.questioned, set())

    def test_a_verdict_nobody_asked_for_is_ignored(self):
        proposal = self.build(Asked(), (1, 'no', 'inventado'), (2, 'si', 'inventado'))
        self.assertEqual((self.ids(proposal), proposal.options[0].meets), ([1, 2], ''))
