"""What the person saw, and what changed since they saw it. No network and no database."""
from dataclasses import replace

from django.test import SimpleTestCase

from hiring_agent import memory, tools
from hiring_agent.eval.world import World
from hiring_agent.loop import Conversation, run_turn
from hiring_agent.transcript import transcript

from .test_loop import SEARCH_PLUMBER, ScriptedModel, call, propose


class Kept(SimpleTestCase):

    def setUp(self):
        self.conversation = Conversation()

    def say(self, text, *script):
        self.model = ScriptedModel(*script)
        return run_turn(text, self.model, World(), self.conversation)

    def change(self, worker_id, **values):
        """The database, a day later: the same workers, except for what changed in one. Without values, it is gone."""
        now = dict(self.conversation.evidence.workers)
        worker = now.pop(worker_id)
        if values:
            # The database does not know the distance to the place of a search.
            now[worker_id] = replace(worker, distance_km=None, **values)
        memory.catch_up(self.conversation, now)


class TranscriptTests(Kept):

    def seen(self):
        return [(entry.role, entry.kind, entry.text) for entry in transcript(self.conversation)]

    def test_messages_and_proposals_in_order(self):
        self.say('Se me tapó el sanitario', '¿Desde cuándo?')
        self.say('Desde ayer', SEARCH_PLUMBER, propose((102, 'Cobra 35.000 pesos'), (101, 'Tiene 40 años de experiencia')))
        self.assertEqual(self.seen(), [
            ('client', 'message', 'Se me tapó el sanitario'), ('agent', 'message', '¿Desde cuándo?'),
            ('client', 'message', 'Desde ayer'), ('agent', 'proposal', ''),
        ])
        proposal = transcript(self.conversation)[-1].proposal
        self.assertEqual(proposal.description, 'Destapar el sanitario del baño')
        # The same reasons they saw: the one with an invented number had already been replaced.
        self.assertEqual([(option.worker.id, option.reason) for option in proposal.options], [
            (102, 'Cobra 35.000 pesos'), (101, 'Calificación 4,8, 45.000 pesos por hora, 12 años de experiencia.'),
        ])

    def test_what_nobody_saw_is_not_there(self):
        """A refused proposal, a text sent back to the model, the text next to a call and the application's warnings."""
        self.say('Se me tapó el sanitario', SEARCH_PLUMBER, propose((999, 'El mejor')), 'Te sirve Carlos R.', '¿Es urgente?')
        self.change(101, hourly_rate=50_000)
        self.assertEqual(self.seen(), [
            ('client', 'message', 'Se me tapó el sanitario'), ('agent', 'message', '¿Es urgente?'),
        ])

    def test_an_old_proposal_shows_the_workers_as_they_are_today(self):
        self.say('Un plomero', SEARCH_PLUMBER, propose((101, 'Cobra 45.000 pesos'), (102, 'Cobra 35.000 pesos'), (103, '')))
        self.change(101, hourly_rate=50_000)
        self.change(102, verified=False)
        self.change(103)
        first, second = transcript(self.conversation)[-1].proposal.options
        self.assertEqual(first.reason, 'Calificación 4,8, 50.000 pesos por hora, 12 años de experiencia.')
        self.assertEqual((second.worker.id, second.worker.can_take_orders), (102, False))

    def test_the_proposal_is_the_one_they_saw(self):
        """Moved by the code, with who meets what was asked for, the review that shows it and the warning."""
        search, reviews = SEARCH_PLUMBER, call(tools.REVIEWS, trabajador_ids=[103, 102])
        verdicts = call(tools.PROPOSE, descripcion='Arreglar una fuga', opciones=[
            {'trabajador_id': 103, 'razon': 'La tarifa más baja', 'cumple': 'no', 'prueba': 'nunca llega a la hora'},
            {'trabajador_id': 102, 'razon': 'La tarifa más baja', 'cumple': 'sin_datos'},
        ])
        punctual = self.say('Una fuga, y quiero un plomero puntual', search, reviews, verdicts, verdicts).proposal
        self.assertEqual([option.worker.id for option in punctual.options], [102, 103])
        self.assertTrue(punctual.options[1].review and punctual.notice)
        # Only one of the two is the cheapest.
        self.assertEqual([option.reason_kept for option in punctual.options], [True, False])
        # What they ask for later does not change what they saw.
        self.say('Mejor uno de 4,5 estrellas y limpio', '¿Algo más?')
        self.assertEqual(transcript(self.conversation)[1].proposal, punctual)

    def test_who_was_left_out_is_not_in_it(self):
        turn = self.say('Un plomero de 4,5 estrellas', SEARCH_PLUMBER, propose((102, ''), (101, '')))
        self.assertEqual([option.worker.id for option in turn.proposal.options], [101])
        self.assertEqual(transcript(self.conversation)[-1].proposal, turn.proposal)

    def test_a_proposal_kept_by_another_version_of_the_code(self):
        """If its arguments no longer pass the checks, nothing goes in its place."""
        self.say('Un plomero', SEARCH_PLUMBER, propose((101, '')))
        self.conversation.messages[-2]['tool_calls'][0]['function']['arguments'] = '{"opciones": []}'
        self.assertEqual(self.seen(), [('client', 'message', 'Un plomero')])


class CatchUpTests(Kept):

    def setUp(self):
        super().setUp()
        self.say(
            'Se me tapó el sanitario en Gaira', call(tools.SEARCH, consulta='sanitario', oficio='PLUMBER', zona='gaira'),
            propose((101, 'Cobra 45.000 pesos')),
        )

    def test_a_new_rate(self):
        distance = self.conversation.evidence.workers[101].distance_km
        self.assertIsNotNone(distance)
        self.change(101, hourly_rate=50_000)
        turn = self.say('¿Y solo Carlos?', propose((101, 'Cobra 45.000 pesos')))
        # The model reads it before the person's message, and the old rate no longer passes for a fact.
        warning = self.model.seen[0][-2]
        self.assertEqual(warning['role'], 'user')
        self.assertEqual(warning['content'].splitlines()[1:], [
            '- 101 Carlos R., PLUMBER. Calificación 4,8, 50.000 pesos por hora, 12 años de experiencia.',
        ])
        option = turn.proposal.options[0]
        self.assertFalse(option.reason_kept)
        self.assertEqual((option.worker.hourly_rate, option.worker.distance_km), (50_000, distance))

    def test_who_cannot_be_hired_any_more_cannot_be_proposed(self):
        self.change(101, verified=False)
        self.assertIn('Ya no puede recibir solicitudes', self.conversation.messages[-1]['content'])
        turn = self.say('Me quedo con Carlos', propose((101, 'El mejor')), 'Ya no está disponible.')
        self.assertEqual((turn.proposal, turn.steps[0].outcome), (None, 'rejected'))

    def test_who_closed_the_account_is_not_there(self):
        self.change(101)
        self.assertIn('- 101 Carlos R.: ya no está en la aplicación.', self.conversation.messages[-1]['content'])
        turn = self.say('Me quedo con Carlos', propose((101, 'El mejor')), 'Ya no está.')
        self.assertIn('no salió en ninguna búsqueda', turn.steps[0].detail)

    def test_without_changes_nothing_is_said(self):
        """Nor with one that nobody would notice, such as a rating that moves from 4.80 to 4.81."""
        log = len(self.conversation.messages)
        self.change(101, rating=4.81)
        self.assertEqual(len(self.conversation.messages), log)
        self.assertEqual(self.conversation.evidence.workers[101].rating, 4.81)

    def test_the_notes_are_written_again(self):
        self.conversation.noted = len(self.conversation.messages)
        self.conversation.notes = memory.write_notes(self.conversation, self.conversation.noted)
        self.assertIn('45.000', self.conversation.notes)
        self.change(101, hourly_rate=50_000)
        self.assertNotIn('45.000', self.conversation.notes)
        self.assertIn('101 Carlos R., PLUMBER. Calificación 4,8, 50.000', self.conversation.notes)

    def test_the_question_that_the_person_is_answering_stays_in_the_notes(self):
        self.say('No, otro', '¿De qué precio?')
        self.change(101, hourly_rate=50_000)
        self.say('Barato', 'Bueno.')
        notes = memory.write_notes(self.conversation, len(self.conversation.messages))
        self.assertIn('- Dijo: «No, otro»\n- Preguntaste: «¿De qué precio?»\n- Dijo: «Barato»', notes)
        self.assertNotIn('Aviso', notes)
