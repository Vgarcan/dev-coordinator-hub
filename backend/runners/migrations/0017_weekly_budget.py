from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('runners', '0016_price')]
    operations = [
        migrations.AddField('project', 'weekly', models.PositiveIntegerField(blank=True, null=True)),
        migrations.AddField('project', 'extra', models.PositiveIntegerField(default=0)),
        migrations.AddField('project', 'extra_week', models.DateField(blank=True, null=True)),
    ]
