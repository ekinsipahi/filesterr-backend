"""Add HillTopAds as an active ad network."""
from django.db import migrations


def seed_hilltopads(apps, schema_editor):
    AdNetwork = apps.get_model('ads', 'AdNetwork')
    AdNetwork.objects.get_or_create(
        name='hilltopads',
        defaults={
            'display_name': 'HillTopAds',
            'priority':     1,
            'status':       'active',
            'config':       {},
        },
    )


class Migration(migrations.Migration):

    dependencies = [
        ('ads', '0005_deactivate_adcash'),
    ]

    operations = [
        migrations.RunPython(seed_hilltopads, migrations.RunPython.noop),
    ]
