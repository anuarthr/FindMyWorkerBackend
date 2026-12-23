"""Deletes the conversations with the agent that had no messages in the last month (docs/AGENT_MEMORY.md)."""
from django.core.management.base import BaseCommand

from hiring_agent import store


class Command(BaseCommand):
    help = 'Deletes the conversations with the hiring agent that had no messages in the last month.'

    def handle(self, *args, **options):
        self.stdout.write(f'Old conversations deleted: {store.purge()}')
