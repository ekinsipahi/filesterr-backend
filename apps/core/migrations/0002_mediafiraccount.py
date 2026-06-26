import uuid
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0001_initial'),
    ]

    operations = [
        migrations.CreateModel(
            name='MediaFireAccount',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('email', models.EmailField(max_length=254, unique=True)),
                ('password', models.CharField(max_length=256)),
                ('app_id', models.CharField(default='', max_length=64)),
                ('api_key', models.CharField(default='', max_length=256)),
                ('session_token', models.CharField(blank=True, max_length=512, null=True)),
                ('session_token_expires_at', models.DateTimeField(blank=True, null=True)),
                ('used_bytes', models.PositiveBigIntegerField(default=0)),
                ('storage_limit_bytes', models.PositiveBigIntegerField(default=10737418240)),
                ('is_active', models.BooleanField(db_index=True, default=True)),
            ],
            options={
                'db_table': 'mediafire_accounts',
            },
        ),
    ]
