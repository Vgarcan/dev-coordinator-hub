from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [('runners', '0004_keep_working')]
    operations = [migrations.RemoveField('runner', 'old_accounts')]
