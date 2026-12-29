"""Conversaciones de una línea por mensaje, para las pruebas."""
from datetime import datetime, timedelta

from agreements.conversation import CLIENT, WORKER, Message, prepare

FRIDAY = datetime(2026, 11, 13, 9)  # un viernes
SIDES = {'c': CLIENT, 't': WORKER}


def chat(*written, names=('Ana Ruiz', 'Carlos Rueda'), at=FRIDAY, every=timedelta(minutes=5)):
    """
    chat('c: ¿Cuánto cobra?', 't: 80 mil'): lo que escriben el cliente y el trabajador, en orden.

    Los id van de 101 en adelante y las líneas desde 1, para que confundirlos se note.
    """
    return prepare([
        Message(100 + number, SIDES[line[0]], at + every * number, line[3:]) for number, line in enumerate(written, start=1)
    ], names)
