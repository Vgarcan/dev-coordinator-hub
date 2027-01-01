from django.db import migrations


def keep_working(apps, schema_editor):
    """Carry over what was already in use: its accounts, an agent for each and its projects."""
    Runner, Account, Agent, Project = (apps.get_model('runners', name)
                                       for name in ('Runner', 'Account', 'Agent', 'Project'))
    for runner in Runner.objects.all():
        for row in runner.old_accounts:
            account = Account.objects.create(
                runner=runner, name=row['name'], provider=row['provider'], ready=row['ready'], in_file=True)
            name = f'Lector {row["name"]}'[:40]
            if not Agent.objects.filter(name=name).exists():
                Agent.objects.create(name=name, account=account)
    Project.objects.update(enabled=True)


class Migration(migrations.Migration):
    dependencies = [('runners', '0003_settings')]
    operations = [migrations.RunPython(keep_working, migrations.RunPython.noop)]
