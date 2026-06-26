import uuid
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='Payment',
            fields=[
                ('id',                models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, serialize=False)),
                ('plan',              models.CharField(max_length=16)),
                ('billing_period',    models.CharField(choices=[('monthly', 'Monthly'), ('annual', 'Annual')], default='monthly', max_length=8)),
                ('amount_usd',        models.DecimalField(decimal_places=2, max_digits=8)),
                ('provider',          models.CharField(default='nowpayments', max_length=32)),
                ('provider_pay_id',   models.CharField(blank=True, max_length=128, null=True)),
                ('provider_order_id', models.CharField(blank=True, max_length=64, null=True)),
                ('status',            models.CharField(choices=[('pending', 'Pending'), ('waiting', 'Waiting for payment'), ('confirming', 'Confirming'), ('confirmed', 'Confirmed'), ('finished', 'Finished'), ('failed', 'Failed'), ('expired', 'Expired'), ('refunded', 'Refunded')], default='pending', max_length=16)),
                ('created_at',        models.DateTimeField(auto_now_add=True)),
                ('activated_at',      models.DateTimeField(blank=True, null=True)),
                ('expires_at',        models.DateTimeField(blank=True, null=True)),
                ('user',              models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='payments', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'db_table': 'payments',
                'ordering': ['-created_at'],
            },
        ),
        migrations.AddIndex(
            model_name='payment',
            index=models.Index(fields=['user', 'status'], name='payments_user_status_idx'),
        ),
        migrations.AddIndex(
            model_name='payment',
            index=models.Index(fields=['provider_pay_id'], name='payments_provider_pay_id_idx'),
        ),
        migrations.AddIndex(
            model_name='payment',
            index=models.Index(fields=['provider_order_id'], name='payments_provider_order_id_idx'),
        ),
    ]
