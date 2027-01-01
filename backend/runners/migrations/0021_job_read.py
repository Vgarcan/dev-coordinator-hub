from django.db import migrations, models


def already_read(apps, schema_editor):
    """What was there before this existed is not news."""
    apps.get_model('runners', 'Job').objects.filter(finished__isnull=False).update(read=models.F('finished'))


class Migration(migrations.Migration):

    dependencies = [
        ('runners', '0020_undo'),
    ]

    operations = [
        migrations.AddField(
            model_name='job',
            name='read',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.RunPython(already_read, migrations.RunPython.noop),
    ]
