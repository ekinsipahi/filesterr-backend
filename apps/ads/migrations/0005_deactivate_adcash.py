"""Mark all networks except adsterra as inactive until ready."""
from django.db import migrations


def deactivate_inactive_networks(apps, schema_editor):
    AdNetwork = apps.get_model('ads', 'AdNetwork')
    AdNetwork.objects.filter(name__in=['adcash', 'admaven', 'monetag']).update(status='inactive')


class Migration(migrations.Migration):

    dependencies = [
        ('ads', '0004_seed_networks'),
    ]

    operations = [
        migrations.RunPython(deactivate_inactive_networks, migrations.RunPython.noop),
    ]
