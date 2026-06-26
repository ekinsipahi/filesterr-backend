"""Reactivate adcash network and set priority to 3."""
from django.db import migrations


def reactivate_adcash(apps, schema_editor):
    AdNetwork = apps.get_model('ads', 'AdNetwork')
    AdNetwork.objects.filter(name='adcash').update(
        status='active',
        priority=3,
    )


class Migration(migrations.Migration):

    dependencies = [
        ('ads', '0008_merge_20260626_0819'),
    ]

    operations = [
        migrations.RunPython(reactivate_adcash, migrations.RunPython.noop),
    ]
