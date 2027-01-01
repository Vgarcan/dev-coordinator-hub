"""What agents change: who may, and how it reaches the project. See dch_runner/changes.py for what its server does.

An agent that works leaves its change in a branch of its own. It waits there, and the thread can go on with it, until the
owner accepts it with one tap or discards it. Nobody else can join anything. Giving an agent that permission asks for the phone code.
"""
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from .models import Agent, Job, Relay, Work

CORRECTIONS = 2  # After each message of the owner. Every one of them is also held by the maximum of the request.
PATIENCE = timedelta(minutes=10)
# What may run by itself in the computer of whoever opens the project, outside the closed zone.
DELICATE = ('.claude/', '.codex/', '.vscode/', '.idea/', '.husky/', '.github/workflows/', '.devcontainer/')
DELICATE_NAMES = ('claude.md', 'agents.md', '.mcp.json', '.envrc', '.gitattributes', '.gitmodules', '.pre-commit-config.yaml')


def possible(project):
    """Whether its server lets Office change it, and knows how."""
    return bool(project.changeable and project.runner.can_work)


def allowed(job):
    """Whether this agent may change its copy. It is looked up when it starts, so taking the permission away works at once."""
    return bool(job.kind in (Job.Kind.LEAD, Job.Kind.ASK) and job.relay_id and job.relay.managed and possible(job.project)
                and job.project.agents.filter(name=job.agent, level=Agent.Level.WORKS).exists())


def waiting(relay):
    """The change of a thread that the owner has not decided yet."""
    return relay.works.filter(state__in=Work.OPEN).first()


def offer(job):
    """What the server needs so that this agent goes on from the change of the thread, and may add to it."""
    if job.kind in (Job.Kind.CARD, Job.Kind.MANAGE) or not job.relay_id or not job.project.runner.can_work:
        return {}
    from . import keys  # It needs this file too.
    relay, work = job.relay, waiting(job.relay)
    data = {'change': {'branch': work.branch, 'commit': work.commit}} if work else {}
    if job.works:
        fixing = work and work.test and relay.steps[job.step - 1].get('fix')
        data['work'] = {'branch': f'agents/{relay.number}', 'number': relay.number, 'by': job.agent, 'test': job.project.test_command,
                        'broken': work.test['tail'] if fixing else '', 'given': keys.given(job.project), 'real': list(job.project.held)}
    return data


def keep(job, change):
    """An agent that works has finished, or could not. Its change joins the one of the thread, or becomes it."""
    work, now, complete = waiting(job.relay), timezone.now(), job.state == Job.State.DONE
    if change:
        values = {**change, 'job': job, 'complete': complete, 'problem': '', 'moved': now}
        if work:
            Work.objects.filter(pk=work.pk).update(**values)
        else:
            Work.objects.create(relay=job.relay, **values)
    elif work and complete:
        Work.objects.filter(pk=work.pk).update(complete=True)


def corrects(job, relay):
    """Whether the agent should go on by itself: its tests fail because of what it has just done, and it has not tried enough."""
    work = waiting(relay) if job.works else None
    return bool(work and work.job_id == job.pk and work.broken and not work.test['before']
                and sum(bool(step.get('fix')) for step in relay.steps[relay.round:]) < CORRECTIONS)


def settle():
    """What no server answered goes back to the owner."""
    for state, words in ((Work.State.AGREED, 'The server did not answer, so nothing was changed. Try again.'),
                         (Work.State.JOINING, 'The server did not say how it went. Try again: nothing is added twice.')):
        for work in Work.objects.filter(state=state, moved__lt=timezone.now() - PATIENCE).select_related('relay'):
            move(work, state, Work.State.READY, problem=words)


def move(work, before, after, **values):
    """Only one of two taps at the same time can move it, and only the version that was read. Its thread waits for the owner only while it is ready."""
    with transaction.atomic():
        moved = bool(Work.objects.filter(pk=work.pk, state=before, commit=work.commit).update(state=after, moved=timezone.now(), **values))
        if moved:
            ready = after == Work.State.READY
            Relay.objects.filter(pk=work.relay_id, hold='' if ready else Relay.Hold.CHANGE).exclude(jobs__state__in=Job.OPEN).update(
                hold=Relay.Hold.CHANGE if ready else '', moved=timezone.now())
    return moved


def wanted(runner):
    """Hand over one accepted change, once."""
    if not Work.objects.filter(relay__project__runner=runner, state=Work.State.AGREED).exists():
        return None
    settle()
    work = Work.objects.filter(relay__project__runner=runner, state=Work.State.AGREED).select_related('relay__project__runner').order_by('moved').first()
    if not work:
        return None
    project = work.relay.project
    if not (project.enabled and project.available and possible(project)):
        move(work, Work.State.AGREED, Work.State.READY, problem='This project cannot be changed from here now.')
        return None
    if not move(work, Work.State.AGREED, Work.State.JOINING):
        return None
    return {'id': work.pk, 'project': project.key, 'branch': work.branch, 'commit': work.commit, 'title': work.title}


def delicate(path):
    """Whether programs of the owner's computer use this file by themselves."""
    lowered = path.lower()
    return lowered.startswith(DELICATE) or any(f'/{name}' in lowered for name in DELICATE) or lowered.rpartition('/')[2] in DELICATE_NAMES
