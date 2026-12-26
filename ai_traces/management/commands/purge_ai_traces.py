"""Deletes the traces of the AI older than two weeks (docs/AI_TRACES.md)."""
from django.core.management.base import BaseCommand

from ai_traces.models import purge


class Command(BaseCommand):
    help = 'Deletes the traces of the AI older than two weeks.'

    def handle(self, *args, **options):
        self.stdout.write(f'Old traces deleted: {purge()}')
