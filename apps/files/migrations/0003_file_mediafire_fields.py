import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('files', '0002_folder_and_premium_fields'),
        ('core', '0002_mediafiraccount'),
    ]

    operations = [
        # Make storage_key nullable (MediaFire files have no R2 key)
        migrations.AlterField(
            model_name='file',
            name='storage_key',
            field=models.CharField(blank=True, max_length=1024, null=True, unique=True),
        ),
        migrations.AddField(
            model_name='file',
            name='storage_backend',
            field=models.CharField(
                choices=[('r2', 'Cloudflare R2'), ('mediafire', 'MediaFire')],
                db_index=True,
                default='r2',
                max_length=16,
            ),
        ),
        migrations.AddField(
            model_name='file',
            name='mediafire_quickkey',
            field=models.CharField(blank=True, max_length=64, null=True),
        ),
        migrations.AddField(
            model_name='file',
            name='mediafire_account',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='files',
                to='core.mediafireaccount',
            ),
        ),
    ]
