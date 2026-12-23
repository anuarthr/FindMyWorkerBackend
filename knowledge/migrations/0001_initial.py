import django.contrib.postgres.search
import pgvector.django.vector
from django.db import migrations, models



def enable_pgvector(apps, schema_editor):
    """
    Enables pgvector where this project's databases expect it: Supabase keeps the
    extensions in the schema «extensions», which is in the search path of its roles; a
    plain PostgreSQL has no such schema. If this fails, nothing of this migration stays
    and the deploy stops with the previous version still serving.
    """
    with schema_editor.connection.cursor() as cursor:
        cursor.execute("SELECT to_regtype('vector') IS NOT NULL")
        if cursor.fetchone()[0]:
            return
        cursor.execute("SELECT 'extensions' = ANY (current_schemas(false))")
        schema = ' WITH SCHEMA extensions' if cursor.fetchone()[0] else ''
        cursor.execute(f'CREATE EXTENSION vector{schema}')


class Migration(migrations.Migration):

    initial = True

    dependencies = []

    operations = [
        # Going back leaves the extension: something else may use it.
        migrations.RunPython(enable_pgvector, migrations.RunPython.noop),
        migrations.CreateModel(
            name='Passage',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('key', models.CharField(max_length=200, unique=True)),
                ('kind', models.CharField(max_length=20)),
                ('title', models.CharField(max_length=300)),
                ('section', models.CharField(blank=True, max_length=300)),
                ('text', models.TextField()),
                ('url', models.URLField(max_length=500)),
                ('read_on', models.DateField()),
                ('content_hash', models.CharField(max_length=64)),
                ('search', django.contrib.postgres.search.SearchVectorField(null=True)),
                ('embedding', pgvector.django.vector.VectorField(blank=True, dimensions=1024, null=True)),
                ('embedding_model', models.CharField(blank=True, max_length=100)),
            ],
            options={
                'ordering': ['key'],
            },
        ),
    ]
