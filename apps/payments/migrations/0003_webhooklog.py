import uuid
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('payments', '0002_rename_payments_user_status_idx_payments_user_id_1b771c_idx_and_more'),
    ]

    operations = [
        migrations.CreateModel(
            name='WebhookLog',
            fields=[
                ('id',              models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('order_id',        models.CharField(blank=True, default='', max_length=64)),
                ('provider_pay_id', models.CharField(blank=True, default='', max_length=128)),
                ('np_status',       models.CharField(blank=True, default='', max_length=32)),
                ('signature_valid', models.BooleanField(default=False)),
                ('processed',       models.BooleanField(default=False)),
                ('error',           models.TextField(blank=True, default='')),
                ('payload',         models.JSONField(default=dict)),
                ('ip_address',      models.GenericIPAddressField(blank=True, null=True)),
                ('created_at',      models.DateTimeField(auto_now_add=True)),
            ],
            options={'db_table': 'payment_webhook_logs', 'ordering': ['-created_at']},
        ),
        migrations.AddIndex(
            model_name='webhooklog',
            index=models.Index(fields=['order_id'],       name='wh_log_order_idx'),
        ),
        migrations.AddIndex(
            model_name='webhooklog',
            index=models.Index(fields=['provider_pay_id'], name='wh_log_pay_idx'),
        ),
        migrations.AddIndex(
            model_name='webhooklog',
            index=models.Index(fields=['created_at'],     name='wh_log_created_idx'),
        ),
    ]
