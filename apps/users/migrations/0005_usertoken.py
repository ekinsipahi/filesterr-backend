import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('users', '0004_user_api_key'),
    ]

    operations = [
        migrations.CreateModel(
            name='UserToken',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('token', models.CharField(max_length=128, unique=True)),
                ('token_type', models.CharField(
                    choices=[('email_verify', 'Email Verify'), ('password_reset', 'Password Reset')],
                    max_length=20,
                )),
                ('expires_at', models.DateTimeField()),
                ('used', models.BooleanField(default=False)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('user', models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='tokens',
                    to=settings.AUTH_USER_MODEL,
                )),
            ],
            options={'db_table': 'user_tokens'},
        ),
        migrations.AddIndex(
            model_name='usertoken',
            index=models.Index(fields=['token', 'token_type'], name='user_tokens_token_type_idx'),
        ),
    ]
