"""
model_calls_on(): las llamadas de un día de Colombia que gastaron cupo del
tope diario, contadas en IntakeLog (con base de datos).
"""
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.test import TestCase
from django.utils import timezone

from intake.models import IntakeLog
from intake.service import ASKED_REASONS, model_calls_on

BOGOTA = ZoneInfo('America/Bogota')


def log(created_at, source, fallback_reason='', provider='openai'):
    row = IntakeLog.objects.create(
        source=source, fallback_reason=fallback_reason, provider=provider,
        prompt_version='v-test', profession='PLUMBER', urgency='SOON',
    )
    # created_at is auto_now_add: the moment is set afterwards.
    IntakeLog.objects.filter(pk=row.pk).update(created_at=created_at)


class ModelCallsOnTests(TestCase):

    def setUp(self):
        self.today = timezone.localdate()
        self.midnight = datetime.combine(self.today, time.min, tzinfo=BOGOTA)

    def test_the_calls_that_asked_the_provider(self):
        noon = self.midnight + timedelta(hours=12)
        counted = [('model', '')] + [('rules', reason) for reason in sorted(ASKED_REASONS)]
        # Nobody was asked: cached answers, only orders to the assistant, and the rules on their own.
        not_counted = [('cache', ''), ('guard', '')] + [
            ('rules', reason) for reason in ('disabled', 'no_key', 'daily_limit', 'cooling_down')
        ]
        for source, reason in counted + not_counted:
            log(noon, source, reason)
        # The simulated provider replays recorded answers: it spends no quota.
        log(noon, 'model', provider='simulated')
        log(noon, 'rules', 'invalid_output', provider='simulated')
        log(noon, 'rules', 'not_recorded', provider='simulated')

        self.assertEqual(len(counted), 7)
        self.assertEqual(model_calls_on(self.today), 7)

    def test_a_colombian_day(self):
        self.assertEqual(self.midnight.astimezone(UTC).time(), time(5))
        log(self.midnight - timedelta(seconds=1), 'model')  # 23:59:59 yesterday, 04:59:59 UTC today
        log(self.midnight, 'model')
        log(self.midnight + timedelta(hours=23, minutes=59), 'model')  # 04:59 UTC tomorrow
        log(self.midnight + timedelta(days=1), 'model')

        self.assertEqual(model_calls_on(self.today), 2)
        self.assertEqual(model_calls_on(self.today - timedelta(days=1)), 1)
        self.assertEqual(model_calls_on(self.today + timedelta(days=1)), 1)

    def test_without_calls(self):
        self.assertEqual(model_calls_on(self.today), 0)
