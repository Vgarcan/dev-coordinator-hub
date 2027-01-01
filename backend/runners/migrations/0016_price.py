from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('runners', '0015_costs')]
    operations = [migrations.AddField('account', 'price', models.PositiveIntegerField(blank=True, null=True))]
