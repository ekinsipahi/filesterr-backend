"""Seed the 4 ad networks into AdNetwork table."""
from django.db import migrations


def seed_networks(apps, schema_editor):
    AdNetwork = apps.get_model('ads', 'AdNetwork')
    networks = [
        {'name': 'adsterra', 'display_name': 'Adsterra',  'priority': 0},
        {'name': 'adcash',   'display_name': 'Adcash',    'priority': 1},
        {'name': 'monetag',  'display_name': 'Monetag',   'priority': 2},
        {'name': 'admaven',  'display_name': 'AdMaven',   'priority': 3,
         'status': 'inactive'},  # enable after verification
    ]
    for n in networks:
        AdNetwork.objects.get_or_create(
            name=n['name'],
            defaults={
                'display_name': n['display_name'],
                'priority':     n['priority'],
                'status':       n.get('status', 'active'),
                'config':       {},
            },
        )


class Migration(migrations.Migration):

    dependencies = [
        ('ads', '0003_impression_slot'),
    ]

    operations = [
        migrations.RunPython(seed_networks, migrations.RunPython.noop),
    ]
