"""
The conversation, kept in PostgreSQL between one message of the person and the next.

The process cannot keep it: Render's free service sleeps after 15 minutes and starts
again with each deployment. It is not left at the model's provider either, in the
«threads» some of them offer: the gateway can answer one message with a model and the
next with another, and what a person tells is deleted here, when they ask or on time.

    with store.turn(conversation_id, client) as conversation:
        answer = run_turn(text, model, toolbox, conversation)

One turn at a time. The conversation is taken with one UPDATE and not with a lock of
the database, because a turn waits for a model for seconds and a transaction open all
that time would hold a connection. If the process dies, it is free again after LEASE.
A turn that raises an exception leaves nothing behind.
"""
from bisect import bisect_right
from contextlib import contextmanager
from dataclasses import asdict, fields
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from .asked import Asked
from .loop import Conversation
from .models import AgentConversation, AgentMessage
from .tools import Evidence, Review, Worker

# More than a turn can last: the web waits 60 seconds for an answer.
LEASE = timedelta(seconds=90)
RETENTION = timedelta(days=30)


class Busy(Exception):
    """Another message of this conversation is being answered."""


def start(client, now=None):
    return AgentConversation.objects.create(client=client, updated_at=now or timezone.now())


@contextmanager
def turn(conversation_id, client, clock=timezone.now):
    """
    The conversation of that client, taken for one turn and saved at the end.

    AgentConversation.DoesNotExist also when it is somebody else's: from outside
    there is no difference. Busy if another turn is under way.
    """
    row = _take(conversation_id, client, clock())
    try:
        conversation = _read(row)
        known = len(conversation.messages)
        yield conversation
        _save(row, conversation, known, clock())
    except BaseException:
        AgentConversation.objects.filter(pk=row.pk, busy_until=row.busy_until).update(busy_until=None)
        raise


def read(conversation_id, client):
    """Its row and the conversation, to show them: it is not taken and nothing is saved. DoesNotExist as in turn()."""
    row = AgentConversation.objects.get(pk=conversation_id, client=client)
    return row, _read(row)


def delete(conversation_id, client):
    """Also in the middle of a turn, which then finds nothing to save in. DoesNotExist as in turn()."""
    with transaction.atomic():
        # Locked: a turn that ends right now could leave its messages without a conversation.
        AgentConversation.objects.select_for_update().get(pk=conversation_id, client=client).delete()


def purge(now=None):
    """Deletes the conversations without messages in RETENTION. Returns how many."""
    old = AgentConversation.objects.filter(updated_at__lt=(now or timezone.now()) - RETENTION)
    _, deleted = old.delete()
    return deleted.get(AgentConversation._meta.label, 0)


def _take(conversation_id, client, now):
    mine = AgentConversation.objects.filter(pk=conversation_id, client=client)
    until = now + LEASE
    if not mine.filter(Q(busy_until=None) | Q(busy_until__lte=now)).update(busy_until=until):
        mine.get()  # DoesNotExist, if that is why
        raise Busy
    return mine.get()


def _save(row, conversation, known, now):
    """The messages after the ones already known, if the conversation is still ours."""
    rows = [
        AgentMessage(
            conversation=row, position=position, body=conversation.messages[position], created_at=now,
            turn=bisect_right(conversation.starts, position),
        )
        for position in range(known, len(conversation.messages))
    ]
    try:
        with transaction.atomic():
            ours = AgentConversation.objects.filter(pk=row.pk, busy_until=row.busy_until).update(
                busy_until=None, updated_at=now, evidence=_evidence_out(conversation),
                cleared=conversation.cleared, noted=conversation.noted, notes=conversation.notes,
            )
            if not ours:
                raise Busy
            AgentMessage.objects.bulk_create(rows)
    except IntegrityError:
        raise Busy from None


def _read(row):
    conversation = Conversation(cleared=row.cleared, noted=row.noted, notes=row.notes)
    last = 0
    for position, number, body in row.messages.order_by('position').values_list('position', 'turn', 'body'):
        if number != last:
            conversation.starts.append(position)
            last = number
        conversation.messages.append(body)
    # Not kept apart: it is in what the person wrote.
    conversation.asked = Asked.of(conversation.messages[position]['content'] for position in conversation.starts)
    conversation.evidence, conversation.proposed = _evidence_in(row.evidence)
    return conversation


def _evidence_out(conversation):
    """
    Without conversation.answers, the results already given: they save a repeated call inside
    a turn, but a day later the same search has to be made again.
    """
    evidence = conversation.evidence
    return {
        'workers': [asdict(worker) for worker in evidence.workers.values()],
        'reviews': {
            str(worker_id): [[review.rating, review.comment] for review in reviews]
            for worker_id, reviews in evidence.reviews.items()
        },
        'last_found': evidence.last_found,
        'questioned': sorted(map(list, evidence.questioned)),
        'proposed': sorted(conversation.proposed),
    }


def _evidence_in(data):
    """A worker kept by an older version of the code, without a field that is needed now, is found again by searching."""
    known, workers = {field.name for field in fields(Worker)}, {}
    for values in data.get('workers', ()):
        try:
            worker = Worker(**{name: value for name, value in values.items() if name in known})
        except TypeError:
            continue
        workers[worker.id] = worker
    reviews = {
        int(worker_id): [Review(rating, comment) for rating, comment in values]
        for worker_id, values in data.get('reviews', {}).items()
    }
    evidence = Evidence(
        workers=workers, reviews=reviews, last_found=data.get('last_found', []),
        questioned=set(map(tuple, data.get('questioned', ()))),
    )
    return evidence, set(data.get('proposed', ()))
