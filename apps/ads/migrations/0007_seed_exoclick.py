"""Add ExoClick as an active ad network."""
from django.db import migrations


def seed_exoclick(apps, schema_editor):
    AdNetwork = apps.get_model('ads', 'AdNetwork')
    AdNetwork.objects.get_or_create(
        name='exoclick',
        defaults={
            'display_name': 'ExoClick',
            'priority':     2,
            'status':       'active',
            'config':       {},
        },
    )


class Migration(migrations.Migration):

    dependencies = [
        ('ads', '0006_seed_hilltopads'),
    ]

    operations = [
        migrations.RunPython(seed_exoclick, migrations.RunPython.noop),
    ]
