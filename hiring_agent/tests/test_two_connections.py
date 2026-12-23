"""
Two requests at the same time, each with its own connection to the database, as in the app.

The other tests have only one connection. These need PostgreSQL: SQLite has no row locks.
"""
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from unittest import mock

from django.core.cache import cache
from django.db import connection
from django.test import TransactionTestCase, override_settings, skipUnlessDBFeature
from rest_framework.test import APIClient

from hiring_agent import store
from hiring_agent.loop import run_turn
from hiring_agent.models import AgentConversation, AgentMessage

from .helpers import make_person, make_worker
from .test_api import TEXT, URL

# What one waits for another. It only runs out when the test fails.
SECONDS = 10


@skipUnlessDBFeature('has_select_for_update')
@override_settings(HIRING_AGENT_ENABLED=True, LLM_PROVIDER='off')
class TwoConnectionsTests(TransactionTestCase):

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.ana = make_person('Ana')
        make_worker('Carlos')
        self.id = store.start(self.ana).pk
        self.url = f'{URL}{self.id}/'
        self.others = ThreadPoolExecutor(8)
        self.addCleanup(self.others.shutdown)

    def web(self):
        client = APIClient()
        client.force_authenticate(self.ana)
        return client

    def say(self):
        return self.web().post(f'{self.url}messages/', {'text': TEXT}, format='json').status_code

    def delete(self):
        return self.web().delete(self.url).status_code

    def meanwhile(self, work):
        """Another request. Its connection is closed at the end, or the test database could not be deleted."""
        def request():
            try:
                return work()
            finally:
                connection.close()

        return self.others.submit(request)

    def while_answering(self, work):
        """The status of a message, and what `work` returns while that message is being answered."""
        started, finish = Event(), Event()

        def slow(*arguments):
            started.set()
            finish.wait(SECONDS)
            return run_turn(*arguments)

        with mock.patch('hiring_agent.service.run_turn', slow):
            message = self.meanwhile(self.say)
            self.assertTrue(started.wait(SECONDS))
            result = work()
            finish.set()
            return message.result(SECONDS), result

    def test_a_second_message_is_refused_and_the_first_one_is_saved(self):
        self.assertEqual(self.while_answering(self.say), (200, 409))
        self.assertEqual(set(AgentMessage.objects.values_list('turn', flat=True)), {1})
        self.assertEqual(self.say(), 200)
        self.assertEqual(set(AgentMessage.objects.values_list('turn', flat=True)), {1, 2})

    def test_reading_does_not_wait_for_the_answer(self):
        status, kept = self.while_answering(lambda: self.web().get(self.url).data)
        self.assertEqual((status, kept['busy'], kept['messages']), (200, True, []))

    def test_eight_messages_at_the_same_instant(self):
        """The database decides which one takes the conversation, and it is only one."""
        together = Barrier(8)

        def take():
            together.wait(SECONDS)
            try:
                with store.turn(self.id, self.ana):
                    together.wait(SECONDS)  # until the others have been refused
                    return 'taken'
            except store.Busy:
                together.wait(SECONDS)
                return 'busy'

        results = [self.meanwhile(take) for _ in range(8)]
        self.assertEqual(sorted(result.result(SECONDS) for result in results), ['busy'] * 7 + ['taken'])

    def test_deleted_while_it_is_being_answered(self):
        self.assertEqual(self.while_answering(self.delete), (404, 204))
        self.assertFalse(AgentConversation.objects.exists() or AgentMessage.objects.exists())

    def test_deleted_while_it_is_being_saved(self):
        """The delete waits for the messages that are on their way, and takes them with it."""
        saving, save = Event(), AgentMessage.objects.bulk_create

        def slow(rows):
            # The row of the conversation is already changed, in a transaction that is still open.
            saving.set()
            self.assertTrue(self.somebody_waits_for_a_lock())
            return save(rows)

        with mock.patch.object(AgentMessage.objects, 'bulk_create', slow):
            message = self.meanwhile(self.say)
            self.assertTrue(saving.wait(SECONDS))
            deletion = self.meanwhile(self.delete)
            self.assertEqual((message.result(SECONDS), deletion.result(SECONDS)), (200, 204))
        self.assertFalse(AgentConversation.objects.exists() or AgentMessage.objects.exists())

    @staticmethod
    def somebody_waits_for_a_lock():
        until = time.monotonic() + SECONDS
        while time.monotonic() < until:
            with connection.cursor() as cursor:
                cursor.execute('SELECT EXISTS (SELECT 1 FROM pg_locks WHERE NOT granted)')
                if cursor.fetchone()[0]:
                    return True
            time.sleep(0.05)
        return False
