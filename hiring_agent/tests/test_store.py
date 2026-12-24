"""The conversation between one message of the person and the next, in the database."""
from dataclasses import replace
from datetime import timedelta
from io import StringIO
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from hiring_agent import memory, store, tools
from hiring_agent.eval.memory import load, replay
from hiring_agent.eval.world import World
from hiring_agent.loop import run_turn
from hiring_agent.models import AgentConversation, AgentMessage

from .test_loop import SEARCH_PLUMBER, ScriptedModel, call, propose


class StoreTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.ana = users.create_user(email='ana.memoria@example.com', password='solo-para-esta-prueba', role='CLIENT')
        cls.pedro = users.create_user(email='pedro.memoria@example.com', password='solo-para-esta-prueba', role='CLIENT')

    def setUp(self):
        self.row = store.start(self.ana)

    def take(self, **options):
        return store.turn(self.row.id, self.ana, **options)

    def say(self, conversation, text='Se me tapó el sanitario'):
        script = [SEARCH_PLUMBER, propose((101, 'Cobra 45.000 pesos'))]
        self.assertEqual(run_turn(text, ScriptedModel(*script), World(), conversation).kind, 'proposal')

    def test_it_comes_back_as_it_was_after_every_message(self):
        """Also when the old turns have become notes: the budget here makes it happen many times."""
        # All of one person, as here: what they ask for adds up (load marks where each conversation starts).
        turns = [{**turn, 'first': False} for item in load() for turn in item['turns']][:25]
        for script in turns:
            with self.take() as conversation:
                replay([script], World(), conversation, context_tokens=1_600)
            with self.take() as again:
                # The reads already done are not kept: they are done again.
                self.assertEqual(again, replace(conversation, answers={}))
                self.assertEqual(list(again.evidence.workers), list(conversation.evidence.workers))
        self.assertGreater(again.noted, 0)
        self.assertEqual(self.row.messages.count(), len(again.messages) - 1)
        self.assertEqual(self.row.messages.last().turn, len(turns))

    def test_what_was_asked_for_and_what_was_doubted_count_in_the_next_message(self):
        """Without the first, the proposal would not be checked; without the second, the same doubt would go back again."""
        doubtful = call(tools.PROPOSE, descripcion='Arreglar una lámpara', opciones=[
            {'trabajador_id': 201, 'razon': '', 'cumple': 'si', 'prueba': 'Encontró el corto en diez minutos'},
        ])
        search = call(tools.SEARCH, consulta='lámpara', oficio='ELECTRICIAN')
        reviews = call(tools.REVIEWS, trabajador_ids=[201])
        with self.take() as conversation:
            model = ScriptedModel(search, reviews, doubtful, '¿Es urgente?')
            turn = run_turn('Quiero un electricista puntual de 4,5 estrellas', model, World(), conversation)
            self.assertEqual(turn.steps[-1].outcome, 'questioned')
            found = conversation.evidence.last_found
        with self.take() as conversation:
            self.assertEqual((conversation.asked.quality, conversation.asked.minimum), ('puntualidad', 4.5))
            self.assertEqual((len(found), conversation.evidence.last_found), (3, found))
            turn = run_turn('Sí, es urgente', ScriptedModel(doubtful), World(), conversation)
        self.assertEqual((turn.kind, turn.proposal.options[0].meets), ('proposal', 'si'))

    def test_one_message_at_a_time(self):
        with self.take() as conversation:
            self.say(conversation)
            with self.assertRaises(store.Busy), self.take():
                self.fail('two turns at once')
        with self.take() as conversation:
            self.assertEqual(len(conversation.starts), 1)

    def test_if_the_process_died_it_is_free_again_after_a_while(self):
        now = timezone.now()
        dead = self.take(clock=lambda: now)
        self.say(dead.__enter__())
        with self.assertRaises(store.Busy), self.take(clock=lambda: now + store.LEASE - timedelta(seconds=1)):
            self.fail('it was not free yet')
        with self.take(clock=lambda: now + store.LEASE) as conversation:
            self.say(conversation, 'Ahora sí')
            # The first one was only slow, and ends now: it may not write over this turn, nor free it.
            with self.assertRaises(store.Busy):
                dead.__exit__(None, None, None)
            with self.assertRaises(store.Busy), self.take(clock=lambda: now + store.LEASE):
                self.fail('the slow one freed it')
        said = [message.body['content'] for message in self.row.messages.all() if message.body['role'] == 'user']
        self.assertEqual(said, ['Ahora sí'])

    def test_two_answers_to_the_same_message_are_never_both_saved(self):
        """The last net, in the database, if the lease ever failed."""
        with self.assertRaises(store.Busy), self.take() as conversation:
            self.say(conversation)
            AgentMessage.objects.create(conversation=self.row, position=1, turn=1, body={}, created_at=timezone.now())
        self.assertEqual(self.row.messages.count(), 1)
        self.row.refresh_from_db()
        self.assertEqual((self.row.busy_until, self.row.evidence), (None, {}))

    def test_a_turn_that_breaks_leaves_nothing(self):
        with self.assertRaises(RuntimeError), self.take() as conversation:
            self.say(conversation)
            raise RuntimeError('boom')
        with self.take() as conversation:
            self.assertEqual((len(conversation.messages), conversation.evidence.workers), (1, {}))

    def test_the_conversation_of_somebody_else_does_not_exist(self):
        for conversation_id, client in ((self.row.id, self.pedro), (uuid4(), self.ana)):
            with self.assertRaises(AgentConversation.DoesNotExist), store.turn(conversation_id, client):
                self.fail('it is not theirs')
            for use in (store.read, store.delete):
                with self.subTest(use=use.__name__), self.assertRaises(AgentConversation.DoesNotExist):
                    use(conversation_id, client)
        with self.take():
            pass  # and trying did not take it

    def test_reading_it_does_not_take_it(self):
        with self.take() as conversation:
            self.say(conversation)
            row, seen = store.read(self.row.id, self.ana)
            # In the middle of a turn, what there was before it.
            self.assertEqual((row.busy_until > timezone.now(), seen.starts), (True, []))
        row, seen = store.read(self.row.id, self.ana)
        self.assertEqual((row.busy_until, seen), (None, replace(conversation, answers={})))

    def test_deleting_it_leaves_nothing_even_in_the_middle_of_a_turn(self):
        with self.take() as conversation:
            self.say(conversation)
        with self.assertRaises(store.Busy), self.take() as conversation:
            self.say(conversation, '¿Y otro?')
            store.delete(self.row.id, self.ana)
        self.assertFalse(AgentConversation.objects.exists() or AgentMessage.objects.exists())

    def test_what_is_kept_has_no_personal_data(self):
        with self.take() as conversation:
            self.say(conversation, 'Se me tapó el sanitario, mi celular es 300 555 0199')
        first = self.row.messages.first().body['content']
        self.assertIn('sanitario', first)
        self.assertNotIn('0199', first)

    def test_a_worker_kept_by_another_version_of_the_code(self):
        with self.take() as conversation:
            self.say(conversation)
        self.row.refresh_from_db()
        workers = {worker['id']: worker for worker in self.row.evidence['workers']}
        workers[102]['a_field_of_tomorrow'] = 1
        del workers[101]['profession']
        self.row.save()
        with self.take() as conversation:
            self.assertEqual(conversation.evidence.workers[102].name, 'Marta P.')
            self.assertNotIn(101, conversation.evidence.workers)
            # The person was shown 101: the notes still say so, without the data.
            notes = memory.write_notes(conversation, len(conversation.messages))
            self.assertIn('Propusiste a 101,', notes)
            self.assertEqual(notes.splitlines()[-1], '101')

    def test_it_goes_after_a_month_without_messages_and_with_the_account(self):
        now = timezone.now()
        old = store.start(self.ana, now - store.RETENTION - timedelta(minutes=1))
        AgentMessage.objects.create(conversation=old, position=1, turn=1, body={}, created_at=now)
        store.start(self.pedro, now - store.RETENTION + timedelta(minutes=1))
        out = StringIO()
        call_command('purge_agent_conversations', stdout=out)
        self.assertIn('deleted: 1', out.getvalue())
        self.assertFalse(AgentConversation.objects.filter(pk=old.pk).exists())
        self.assertEqual(AgentConversation.objects.count(), 2)
        self.pedro.delete()
        self.assertEqual(AgentConversation.objects.get(), self.row)

    def test_a_message_counts_as_the_last_one_and_taking_the_turn_does_not(self):
        before = self.row.updated_at
        later = before + timedelta(hours=1)
        with self.assertRaises(RuntimeError), self.take(clock=lambda: later):
            raise RuntimeError('boom')
        self.row.refresh_from_db()
        self.assertEqual(self.row.updated_at, before)
        with self.take(clock=lambda: later) as conversation:
            self.say(conversation)
        self.row.refresh_from_db()
        self.assertEqual(self.row.updated_at, later)
