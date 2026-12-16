"""
Creates the database table used by Django's cache (settings.CACHES).

The cache stores rate-limiting counters (login and OTP throttling). Doing this in a
migration means `python manage.py migrate` is the only setup command needed.
"""

from django.core.management import call_command
from django.db import migrations


def create_cache_table(apps, schema_editor):
    call_command("createcachetable", verbosity=0)


class Migration(migrations.Migration):
    dependencies = []
    operations = [migrations.RunPython(create_cache_table, migrations.RunPython.noop)]
