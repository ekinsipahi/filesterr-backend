from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('users', '0001_initial'),
    ]

    operations = [
        migrations.AlterField(
            model_name='user',
            name='plan',
            field=models.CharField(
                choices=[
                    ('anonymous', 'Anonymous'),
                    ('free', 'Free'),
                    ('premium', 'Premium'),
                    ('pro', 'Pro'),
                    ('promax', 'Pro Max'),
                ],
                default='free',
                max_length=16,
            ),
        ),
    ]
