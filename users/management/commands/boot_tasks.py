"""
Run the boot's best-effort steps in one Django process.

entrypoint.sh used to start one `python manage.py <step>` per step. On Render's
free plan (0.1 CPU) each of those processes took about 20 s to load Django and
the recommendation engine's libraries before doing any work (boot log of
2026-12-08), and the free instance runs the whole boot again every time it
wakes up. Here Django loads once for all the steps.

Each step keeps the time limit it had in entrypoint.sh. A step that fails or
runs out of time gets a WARN line, as before, and the steps after it still run.
The limit works with SIGALRM, which cannot interrupt a call blocked inside C
code (psycopg2 waiting on the database, for instance), so entrypoint.sh also
runs this whole command under `timeout`: whatever happens here, the server
starts.

Usage:
    python manage.py boot_tasks
"""

import os
import signal
import threading
import traceback
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Callable

from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError

from core.log_format import without_emails

# Limits in seconds: the ones the first steps had in entrypoint.sh, and those of the steps added later.
CHECK_S3_SECONDS = 90
CREATE_SUPERUSER_SECONDS = 60
SEED_DEMO_SECONDS = 240
LOAD_KNOWLEDGE_SECONDS = 60
FLUSH_TOKENS_SECONDS = 60
PURGE_CONVERSATIONS_SECONDS = 30
PURGE_TRACES_SECONDS = 30
CLEAN_PHOTOS_SECONDS = 240


class StepTimeout(BaseException):
    """A step ran out of time.

    A BaseException, like KeyboardInterrupt, so that a step's own
    `except Exception` cannot swallow it.
    """


@dataclass(frozen=True)
class Step:
    title: str
    seconds: float
    warning: str
    run: Callable[[], None]


def limit_label(seconds):
    """90 -> '90s', 240 -> '4m': the way entrypoint.sh wrote its limits."""
    if seconds >= 120 and seconds % 60 == 0:
        return f"{int(seconds // 60)}m"
    return f"{seconds:g}s"


@contextmanager
def time_limit(seconds):
    """Raise StepTimeout inside the block once `seconds` have passed.

    Needs SIGALRM and the main thread. Without them (Windows, a worker thread)
    the block runs without a limit, and entrypoint.sh's `timeout` still bounds
    the whole command.
    """
    if not hasattr(signal, "SIGALRM") or threading.current_thread() is not threading.main_thread():
        yield
        return

    def expired(signum, frame):
        raise StepTimeout

    previous = signal.signal(signal.SIGALRM, expired)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        try:
            signal.setitimer(signal.ITIMER_REAL, 0)
        finally:
            signal.signal(signal.SIGALRM, signal.SIG_DFL if previous is None else previous)


class Command(BaseCommand):
    help = (
        "Run the boot's best-effort steps (media storage check, superuser, demo "
        "seed, knowledge base, cleanup of expired tokens, old conversations and old "
        "traces, and of stored photos on the day it is asked for) in one process, each "
        "with its time limit."
    )

    # No system checks: they import the URLs, the views and, with them, the
    # recommendation engine (scikit-learn), which none of these steps uses. CI
    # runs them on every change (manage.py test).
    requires_system_checks = []

    def handle(self, *args, **options):
        for step in self.steps():
            self.stdout.write(f"==> {step.title} (best-effort)")
            self.run_step(step)

    def steps(self):
        steps = [
            # Render's free plan has no shell, so the boot log is where the media
            # storage check shows up: it writes a small file, reads it back,
            # fetches its public URL and deletes it.
            Step(
                "Checking media storage",
                CHECK_S3_SECONDS,
                "media storage check failed, uploads or images may not work",
                lambda: self.call("check_s3"),
            ),
        ]
        # One-time bootstrap: createsuperuser --noinput takes the email and the
        # password from DJANGO_SUPERUSER_EMAIL and DJANGO_SUPERUSER_PASSWORD.
        if os.environ.get("DJANGO_SUPERUSER_EMAIL"):
            steps.append(Step(
                "Creating superuser",
                CREATE_SUPERUSER_SECONDS,
                "superuser already exists or creation skipped",
                lambda: self.call("createsuperuser", interactive=False),
            ))
        # SEED_DEMO_RESET=YYYY-MM-DD resets the demo data once, on the first boot
        # of that day, unless the data was already created that day: Render's
        # free plan has no shell to run "seed_demo --reset". Later boots, wake-ups
        # included, and any other day leave it alone (seed_demo --reset-on).
        steps.append(Step(
            "Seeding demo data",
            SEED_DEMO_SECONDS,
            "demo seed skipped",
            lambda: self.call("seed_demo", reset_on=os.environ.get("SEED_DEMO_RESET", "")),
        ))
        # A failure leaves the passages of the last boot that loaded them, or none on
        # the first one: the questions get «not in the sources» until the next boot.
        steps.append(Step(
            "Loading the knowledge base",
            LOAD_KNOWLEDGE_SECONDS,
            "knowledge base not up to date",
            lambda: self.call("load_knowledge"),
        ))
        # Render's free plan has no shell, so expired refresh tokens are cleaned
        # up here.
        steps.append(Step(
            "Flushing expired refresh tokens",
            FLUSH_TOKENS_SECONDS,
            "token cleanup skipped",
            lambda: self.call("flushexpiredtokens"),
        ))
        # The conversations with the hiring agent are kept for a month.
        steps.append(Step(
            "Deleting old conversations with the agent",
            PURGE_CONVERSATIONS_SECONDS,
            "conversation cleanup skipped",
            lambda: self.call("purge_agent_conversations"),
        ))
        # And the traces of the AI, for two weeks.
        steps.append(Step(
            "Deleting old traces of the AI",
            PURGE_TRACES_SECONDS,
            "trace cleanup skipped",
            lambda: self.call("purge_ai_traces"),
        ))
        # CLEAN_STORED_PHOTOS=YYYY-MM-DD cleans, once, the photos that were already
        # stored: Render's free plan has no shell to run it. The other boots of that
        # day, wake-ups included, only read a note that says it is done, and on any
        # other day nothing is read (clean_stored_photos --rewrite-on). It goes last,
        # so that no other step waits for it.
        if os.environ.get("CLEAN_STORED_PHOTOS"):
            steps.append(Step(
                "Cleaning stored photos",
                CLEAN_PHOTOS_SECONDS,
                "stored photos not all cleaned",
                lambda: self.call("clean_stored_photos", rewrite_on=os.environ["CLEAN_STORED_PHOTOS"]),
            ))
        return steps

    def call(self, name, **options):
        call_command(name, stdout=self.stdout, stderr=self.stderr, **options)

    def run_step(self, step):
        try:
            with time_limit(step.seconds):
                step.run()
            return
        except StepTimeout:
            self.stdout.write(f"WARN: stopped after {limit_label(step.seconds)}: {step.warning}")
        except CommandError as exc:
            # The line the step printed when it ran as its own `manage.py` process.
            self.stderr.write(f"CommandError: {exc}")
            self.stdout.write(f"WARN: {step.warning}")
        except (Exception, SystemExit):  # noqa: BLE001 - one step must not stop the others
            self.stderr.write(without_emails(traceback.format_exc()))
            self.stdout.write(f"WARN: {step.warning}")
