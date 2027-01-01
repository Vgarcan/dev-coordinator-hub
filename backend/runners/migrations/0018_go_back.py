from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('runners', '0017_weekly_budget')]
    operations = [migrations.AddField('runner', 'back', models.JSONField(blank=True, null=True))]
