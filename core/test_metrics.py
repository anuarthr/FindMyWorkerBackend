"""Las cuentas de core/metrics.py que no prueba el panel que las usa (intake/tests/test_monitoring.py)."""
from django.test import SimpleTestCase

from core.metrics import mcnemar


class McNemarTests(SimpleTestCase):

    def test_the_exact_p_worked_out_by_hand(self):
        """Una moneda por caso que cambia: dos veces la probabilidad de un reparto así de desigual, y 1 como mucho"""
        for better, worse, p in (
            (3, 0, 2 / 8), (4, 0, 2 / 16), (7, 0, 2 / 128), (6, 2, 2 * (1 + 8 + 28) / 256),
            (2, 2, 1), (1, 0, 1), (0, 0, 1),
        ):
            with self.subTest(better=better, worse=worse):
                self.assertEqual(mcnemar(better, worse), p)
                self.assertEqual(mcnemar(worse, better), p)
