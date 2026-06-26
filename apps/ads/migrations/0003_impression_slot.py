from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('ads', '0002_bandit_v2'),
    ]

    operations = [
        migrations.AddField(
            model_name='adimpression',
            name='slot',
            field=models.CharField(default='', max_length=32),
        ),
        migrations.AddIndex(
            model_name='adimpression',
            index=models.Index(fields=['created_at'], name='ad_impression_created_idx'),
        ),
    ]
