from django.db import migrations


def fill(apps, schema_editor):
    """Number the threads, say when each one moved last and make a thread of every question that had none."""
    Relay, Job = apps.get_model('runners', 'Relay'), apps.get_model('runners', 'Job')
    for job in Job.objects.filter(kind='ask', relay=None).select_related('project').order_by('created'):
        step = {name: getattr(job, name) for name in ('agent', 'account', 'model', 'effort', 'instructions')}
        relay = Relay.objects.create(project=job.project, prompt=job.prompt, requested_by=job.requested_by, managed=True,
                                     max_tokens=job.project.budget, steps=[{**step, 'part': 'direct'}])
        Relay.objects.filter(pk=relay.pk).update(created=job.created)
        Job.objects.filter(pk=job.pk).update(relay=relay, step=1)
    Relay.objects.update(number=0)
    Relay.objects.filter(hold='queue').update(hold='budget')  # It waited for its turn. Now the owner says go on.
    numbers = {}
    for relay in Relay.objects.order_by('created'):
        numbers[relay.project_id] = numbers.get(relay.project_id, 0) + 1
        last = relay.jobs.order_by('-created').first()
        Relay.objects.filter(pk=relay.pk).update(number=numbers[relay.project_id], moved=last and (last.finished or last.created) or relay.created)


class Migration(migrations.Migration):

    dependencies = [('runners', '0022_threads')]

    operations = [migrations.RunPython(fill, migrations.RunPython.noop)]
