from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('ads', '0001_initial'),
    ]

    operations = [
        # Segment field: extend max_length to fit hour_bucket suffix
        migrations.AlterField(
            model_name='adnetworkstats',
            name='segment',
            field=models.CharField(default='global', max_length=96),
        ),
        migrations.AlterField(
            model_name='adimpression',
            name='segment',
            field=models.CharField(max_length=96),
        ),
        # New: track which sub-bandit strategy produced the impression
        migrations.AddField(
            model_name='adimpression',
            name='strategy',
            field=models.CharField(default='thompson', max_length=32),
        ),
    ]
