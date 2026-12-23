"""Tests de cómo activa pgvector la migración, en una base como la de Supabase y en una normal."""
from importlib import import_module
from types import SimpleNamespace

from django.db import connection
from django.test import TestCase

migration = import_module('knowledge.migrations.0001_initial')


class EnablePgvectorTests(TestCase):
    """Cada prueba quita la extensión dentro de su transacción, que se deshace al final."""

    def setUp(self):
        self.execute('DROP EXTENSION vector CASCADE')

    def execute(self, sql):
        with connection.cursor() as cursor:
            cursor.execute(sql)
            return cursor.fetchone()[0] if cursor.description else None

    def enable(self):
        """Corre el paso de la migración y dice en qué esquema quedó la extensión."""
        migration.enable_pgvector(None, SimpleNamespace(connection=connection))
        self.assertTrue(self.execute("SELECT to_regtype('vector') IS NOT NULL"))
        return self.execute(
            "SELECT nspname FROM pg_extension JOIN pg_namespace n ON n.oid = extnamespace WHERE extname = 'vector'"
        )

    def test_on_a_plain_postgresql(self):
        """Sin el esquema «extensions», en el de siempre"""
        self.assertEqual(self.enable(), 'public')

    def test_like_supabase(self):
        """Con «extensions» en la ruta de búsqueda, allí, y una segunda vez no hace nada"""
        self.execute('CREATE SCHEMA extensions')
        self.execute('SET LOCAL search_path TO "$user", public, extensions')

        self.assertEqual((self.enable(), self.enable()), ('extensions', 'extensions'))

    def test_already_enabled_by_hand(self):
        """Si alguien la activó antes en «extensions», la migración sigue"""
        self.execute('CREATE SCHEMA extensions')
        self.execute('CREATE EXTENSION vector WITH SCHEMA extensions')
        self.execute('SET LOCAL search_path TO "$user", public, extensions')

        self.assertEqual(self.enable(), 'extensions')
